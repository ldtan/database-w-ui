"""Barcode columns that generate their own codes (`config.auto_generate`).

A record created with the barcode cell empty gets the next code in the column's
sequence: `generate_prefix` plus a zero-padded number (plus the check digit for
EAN-13/UPC-A) — see `validation.generated_code`. This module owns the *number*.

**Create only, empty cells only.** `_validate_data` calls `next_code` when `existing` is
None — the form, an import, the JSON bulk create and a scanning session all arrive that
way — and never on an edit. That is a deliberate difference from `default`, which the
record service fills back in on update too: a code is an identity, and a record quietly
acquiring one because somebody edited its phone number would surprise everybody. The
records that predate generation get theirs from `fill_empty`, which is something a
person asks for.

**The counter only goes up** (`models.ColumnCounter`). It is advanced with a single
`UPDATE … RETURNING`, which takes the counter's row lock until the transaction ends, so
two concurrent creates on one column are handed different numbers without an advisory
lock of their own. Unlike a Postgres sequence it is an ordinary row, so a create that
fails — refused as `required`, an import row whose savepoint is rolled back — gives its
number back with everything else it did. Gaps only come from records being deleted, and
those numbers are never reissued.

**A number already in use is skipped**, not trusted: codes can be typed or imported by
hand, and a hand-typed `STU-000042` must not be met by a generated one. The check covers
binned records too, because restoring one runs `unique` again and would be refused over
a code the generator handed out while it was away.

**Lock order is counter, then records, then the table's unique lock** — the order the
create path takes them in (`_validate_data` here, then `_enforce_unique`). `fill_empty`
keeps to it, which is what stops it deadlocking against an ordinary record edit, which
holds its record and then asks for the unique lock.
"""
import json

import sqlalchemy as sa
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.exceptions import ValidationError

from ..events.broker import broker
from ..records.models import TableRecord
from .enums import ColumnType
from .models import Column, ColumnCounter
from .validation import (
    BARCODE_LABELS,
    barcode_format,
    generated_code,
    generated_number,
    generation_capacity,
    generation_pattern,
)

# How many in-use numbers one create will step over before giving up. Hand-typed codes
# in the sequence are occasional; a run longer than this means somebody imported a block
# of codes in the pattern after generation started, and `reseed` (turning generation off
# and on, or `fill_empty`) jumps past the whole block at once.
_MAX_SKIPS = 100

_FILL_WRITE = sa.text(
    "UPDATE table_records SET data = data || CAST(:patch AS jsonb) WHERE id = :row_id"
)


def generates(column: Column) -> bool:
    return column.type == ColumnType.barcode and bool(
        (column.config or {}).get("auto_generate")
    )


async def _highest_in_use(db: AsyncSession, column: Column) -> int:
    """The highest sequence number any record of the column already carries, binned
    records included — 0 when none does."""
    config = column.config or {}
    _, prefix, _ = generation_pattern(config)
    cell = TableRecord.data[str(column.uuid)].astext
    stmt = select(cell).where(TableRecord.table_id == column.table_id, cell.is_not(None))
    if prefix:
        stmt = stmt.where(cell.startswith(prefix, autoescape=True))
    highest = 0
    for (code,) in await db.execute(stmt):
        number = generated_number(config, code)
        if number is not None and number > highest:
            highest = number
    return highest


def _advance(column: Column, by: int = 1):
    return (
        update(ColumnCounter)
        .where(ColumnCounter.column_id == column.id)
        .values(next_value=ColumnCounter.next_value + by)
        .returning(ColumnCounter.next_value - by)
        .execution_options(synchronize_session=False)
    )


async def _take(db: AsyncSession, column: Column) -> int:
    """The column's next number, advancing the counter past it."""
    number = await db.scalar(_advance(column))
    if number is None:
        # First use: start after whatever the column already holds. ON CONFLICT DO
        # NOTHING because a concurrent first create may have seeded it a moment ago —
        # the UPDATE that follows then simply queues behind that one's row lock.
        seed = await _highest_in_use(db, column) + 1
        await db.execute(
            pg_insert(ColumnCounter)
            .values(column_id=column.id, next_value=seed)
            .on_conflict_do_nothing(index_elements=[ColumnCounter.column_id])
        )
        number = await db.scalar(_advance(column))
    return number


def _out_of_codes(column: Column) -> ValidationError:
    config = column.config or {}
    _, prefix, digits = generation_pattern(config)
    label = BARCODE_LABELS[barcode_format(config)]
    return ValidationError(
        f"Column '{column.name}' has used every code its pattern can make "
        f"({prefix}{'9' * digits}). "
        + (
            "Give it another digit or a new prefix."
            if label == "Code 128"
            else "Give it a shorter prefix or a new one."
        )
    )


async def next_code(db: AsyncSession, column: Column) -> str:
    """The code a new record of this column gets. Called from `_validate_data`."""
    config = column.config or {}
    key = str(column.uuid)
    for _ in range(_MAX_SKIPS):
        number = await _take(db, column)
        if number > generation_capacity(config):
            raise _out_of_codes(column)
        code = generated_code(config, number)
        in_use = await db.scalar(
            select(TableRecord.id)
            .where(
                TableRecord.table_id == column.table_id,
                TableRecord.data.contains({key: code}),
            )
            .limit(1)
        )
        if in_use is None:
            return code
    raise ValidationError(
        f"Column '{column.name}': the next {_MAX_SKIPS} generated codes are all in use "
        f"already. Use 'Fill empty codes' on the column, which jumps past them, or type "
        f"this one by hand."
    )


async def forget_counter(db: AsyncSession, column: Column) -> None:
    """Drop the counter, so the next code starts a fresh sequence. Used when the
    *pattern* changes: numbers from one prefix mean nothing under another."""
    await db.execute(sa.delete(ColumnCounter).where(ColumnCounter.column_id == column.id))


async def reseed(db: AsyncSession, column: Column) -> None:
    """Move the counter past every code already in the column, never backwards.

    Run when generation is switched back on: codes typed or imported while it was off
    may have run ahead of the counter, and stepping over them one create at a time
    would be slow — or, past `_MAX_SKIPS`, a refusal.
    """
    floor = await _highest_in_use(db, column) + 1
    await db.execute(
        pg_insert(ColumnCounter)
        .values(column_id=column.id, next_value=floor)
        .on_conflict_do_update(
            index_elements=[ColumnCounter.column_id],
            set_={"next_value": func.greatest(ColumnCounter.next_value, floor)},
        )
    )


async def fill_empty(db: AsyncSession, column: Column) -> int:
    """Give every record of the column that has no code one, oldest record first.

    The records that predate generation being turned on, or that were created by a
    path that left the cell empty before it was. One transaction, because the codes
    have to be consistent with the counter and with each other; returns how many
    records were filled.

    Live and archived records are filled, binned ones are not — a record on its way out
    does not need a badge, and it keeps the cell it had if it is restored.

    The write is `data || patch`, the re-index's pattern, and the patch carries the
    record's calculated cells too: a formula that reads this column would otherwise be
    left indexed under the empty value it had before. `onupdate` stamps are not touched —
    this is the system finishing a column, not somebody editing the record.
    """
    # Deferred: the record service imports this module.
    from ..records.services import _UNIQUE_LOCK_NS, shape_values
    from .backfill import list_columns
    from .chain import build_chain

    if not generates(column):
        raise ValidationError(
            f"Column '{column.name}' does not generate codes; turn that on first"
        )
    config = column.config or {}
    key = str(column.uuid)

    # 1. The counter, as `_take` would — created if this is its first use.
    await _take_lock(db, column)

    # 2. The records to fill, locked, oldest first. Locked *before* the unique lock so
    # an edit holding one of them can finish rather than deadlock (see the module note).
    cell = TableRecord.data[key].astext
    rows = (
        await db.execute(
            select(TableRecord.id, TableRecord.data)
            .where(
                TableRecord.table_id == column.table_id,
                TableRecord.deleted_at.is_(None),
                sa.or_(cell.is_(None), cell == ""),
            )
            .order_by(TableRecord.id)
            .with_for_update()
        )
    ).all()
    if not rows:
        await db.rollback()
        return 0

    # 3. The table's unique lock, held until commit: nothing can claim one of these
    # codes between reading what is in use and writing them.
    await db.execute(select(func.pg_advisory_xact_lock(_UNIQUE_LOCK_NS, column.table_id)))
    in_use = {
        code
        for (code,) in await db.execute(
            select(cell).where(TableRecord.table_id == column.table_id, cell.is_not(None))
        )
    }

    columns = await list_columns(db, column.table_id)
    plan, key_of_name = build_chain(columns)
    calc_keys = [k for k, _c, _f in plan]

    number = await db.scalar(
        select(ColumnCounter.next_value).where(ColumnCounter.column_id == column.id)
    )
    capacity = generation_capacity(config)
    writes = []
    for row in rows:
        code = generated_code(config, number)
        while code in in_use:
            number += 1
            if number > capacity:
                raise _out_of_codes(column)
            code = generated_code(config, number)
        if number > capacity:
            raise _out_of_codes(column)
        data = dict(row.data or {})
        data[key] = code
        patch = {key: code}
        if plan:
            values = shape_values(columns, plan, key_of_name, data)
            patch.update(
                {k: values[k] for k in calc_keys if values[k] != (row.data or {}).get(k)}
            )
        writes.append({"row_id": row.id, "patch": json.dumps(patch)})
        in_use.add(code)
        number += 1

    await db.execute(_FILL_WRITE, writes)
    await db.execute(
        update(ColumnCounter)
        .where(ColumnCounter.column_id == column.id)
        .values(next_value=number)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    broker.notify(column.table_id)
    return len(writes)


async def _take_lock(db: AsyncSession, column: Column) -> None:
    """Make sure the counter exists and hold its row lock, without advancing it."""
    exists = await db.scalar(
        select(ColumnCounter.next_value)
        .where(ColumnCounter.column_id == column.id)
        .with_for_update()
    )
    if exists is None:
        seed = await _highest_in_use(db, column) + 1
        await db.execute(
            pg_insert(ColumnCounter)
            .values(column_id=column.id, next_value=seed)
            .on_conflict_do_nothing(index_elements=[ColumnCounter.column_id])
        )
        await db.scalar(
            select(ColumnCounter.next_value)
            .where(ColumnCounter.column_id == column.id)
            .with_for_update()
        )

