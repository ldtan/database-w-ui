"""A lookup that *finds* a row by one column and *shows* it by another.

The motivating case is attendance: an Attendance table has a `student` lookup at
Students, every student has a badge whose barcode is in Students' `badge` column, and
the person at the door scans badges. The cell should show the student's name — the
display column — while the scan names them by badge. `match_column_uuid` is that
second column: any write that names a row by something other than its uuid tries it
as a code first and falls back to the label, and the options endpoint takes a `code`
for the form's picker.
"""
from contextlib import asynccontextmanager

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from main import create_app
from src.auth.dependencies import get_current_user
from src.auth.users.schemas import UserCreate
from src.auth.users.services import UserService
from src.infrastructure import database as db_module


async def _students(client, workspace_uuid, add_column, badge_config=None):
    """Students, labelled by name, with a badge barcode per row."""
    target = (
        await client.post(
            "/api/tables/",
            json={
                "name": "students",
                "display_name": "Students",
                "workspace_uuid": workspace_uuid,
            },
        )
    ).json()["uuid"]
    name = await add_column(target, name="name", display_name="Name", type="text")
    badge = await add_column(
        target,
        name="badge",
        display_name="Badge",
        type="barcode",
        config=badge_config or {"unique": True},
    )
    await client.patch(f"/api/tables/{target}", json={"primary_column_uuid": name})
    return target, name, badge


async def _row(client, table, data):
    resp = await client.post(f"/api/tables/{table}/records/", json={"data": data})
    assert resp.status_code == 201, resp.text
    return resp.json()["uuid"]


async def _attendance_lookup(client, table_uuid, add_column, target, badge):
    return await add_column(
        table_uuid,
        name="student",
        display_name="Student",
        type="lookup",
        config={"target_table_uuid": target, "match_column_uuid": badge},
    )


async def _write(client, table_uuid, lookup, value):
    return await client.post(
        f"/api/tables/{table_uuid}/records/", json={"data": {lookup: value}}
    )


# -- resolving on write ------------------------------------------------------


async def test_a_code_finds_the_row_and_the_label_is_unchanged(
    client, workspace_uuid, table_uuid, add_column
):
    target, name, badge = await _students(client, workspace_uuid, add_column)
    ana = await _row(client, target, {name: "Ana Cruz", badge: "STU-0001"})
    lookup = await _attendance_lookup(client, table_uuid, add_column, target, badge)

    resp = await _write(client, table_uuid, lookup, "STU-0001")
    assert resp.status_code == 201, resp.text
    assert resp.json()["data"][lookup] == ana

    # Shown by the display column, not by the code it was found with.
    labels = await client.get(
        f"/api/tables/{table_uuid}/columns/{lookup}/options?uuid={ana}"
    )
    assert [o["label"] for o in labels.json()] == ["Ana Cruz"]


async def test_a_label_still_works(client, workspace_uuid, table_uuid, add_column):
    """The match column is tried first, never instead: every write that named a row by
    its label before keeps working."""
    target, name, badge = await _students(client, workspace_uuid, add_column)
    ben = await _row(client, target, {name: "Ben Dizon", badge: "STU-0002"})
    lookup = await _attendance_lookup(client, table_uuid, add_column, target, badge)

    resp = await _write(client, table_uuid, lookup, "Ben Dizon")
    assert resp.status_code == 201, resp.text
    assert resp.json()["data"][lookup] == ben


async def test_the_scan_is_normalised_the_way_the_match_column_stores_codes(
    client, workspace_uuid, table_uuid, add_column
):
    target, name, badge = await _students(
        client, workspace_uuid, add_column, {"barcode_format": "ean13"}
    )
    row = await _row(client, target, {name: "Pencil box", badge: "4006381333931"})
    lookup = await _attendance_lookup(client, table_uuid, add_column, target, badge)

    resp = await _write(client, table_uuid, lookup, "4006-3813-3393-1")
    assert resp.status_code == 201, resp.text
    assert resp.json()["data"][lookup] == row


async def test_a_code_on_two_rows_is_refused_not_guessed(
    client, workspace_uuid, table_uuid, add_column
):
    target, name, badge = await _students(
        client, workspace_uuid, add_column, {"unique": False}
    )
    await _row(client, target, {name: "Ana Cruz", badge: "SHARED"})
    await _row(client, target, {name: "Ben Dizon", badge: "SHARED"})
    lookup = await _attendance_lookup(client, table_uuid, add_column, target, badge)

    resp = await _write(client, table_uuid, lookup, "SHARED")
    assert resp.status_code == 400, resp.text
    assert "more than one" in resp.json()["detail"]


async def test_archived_and_binned_rows_are_not_found_by_code(
    client, workspace_uuid, table_uuid, add_column
):
    target, name, badge = await _students(client, workspace_uuid, add_column)
    archived = await _row(client, target, {name: "Ana Cruz", badge: "STU-0001"})
    binned = await _row(client, target, {name: "Ben Dizon", badge: "STU-0002"})
    await client.post(f"/api/tables/{target}/records/{archived}/archive")
    await client.delete(f"/api/tables/{target}/records/{binned}")
    lookup = await _attendance_lookup(client, table_uuid, add_column, target, badge)

    for code in ("STU-0001", "STU-0002"):
        resp = await _write(client, table_uuid, lookup, code)
        assert resp.status_code == 400, f"{code} linked a row on its way out"


async def test_a_binned_match_column_is_dormant_not_dangling(
    client, workspace_uuid, table_uuid, add_column
):
    """Bin the match column and codes stop matching (labels still do); restore it and
    they match again — read-time checking, like the display column."""
    target, name, badge = await _students(client, workspace_uuid, add_column)
    ana = await _row(client, target, {name: "Ana Cruz", badge: "STU-0001"})
    lookup = await _attendance_lookup(client, table_uuid, add_column, target, badge)

    assert (await client.delete(f"/api/tables/{target}/columns/{badge}")).status_code in (
        200,
        204,
    )
    assert (await _write(client, table_uuid, lookup, "STU-0001")).status_code == 400
    assert (await _write(client, table_uuid, lookup, "Ana Cruz")).status_code == 201

    restored = await client.post(f"/api/tables/{target}/columns/{badge}/restore")
    assert restored.status_code == 200, restored.text
    again = await _write(client, table_uuid, lookup, "STU-0001")
    assert again.status_code == 201, again.text
    assert again.json()["data"][lookup] == ana


async def test_an_import_of_codes_links_the_rows(
    client, workspace_uuid, table_uuid, add_column
):
    target, name, badge = await _students(client, workspace_uuid, add_column)
    ana = await _row(client, target, {name: "Ana Cruz", badge: "STU-0001"})
    ben = await _row(client, target, {name: "Ben Dizon", badge: "STU-0002"})
    lookup = await _attendance_lookup(client, table_uuid, add_column, target, badge)

    resp = await client.post(
        f"/api/tables/{table_uuid}/import",
        files={"file": ("rows.csv", "student\nSTU-0002\nSTU-0001\n", "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["created"] == 2, resp.json()
    rows = (await client.get(f"/api/tables/{table_uuid}/records/")).json()
    assert sorted(r["data"][lookup] for r in rows) == sorted([ana, ben])


# -- configuration -----------------------------------------------------------


async def test_the_match_column_must_belong_to_the_target(
    client, workspace_uuid, table_uuid, add_column
):
    target, _, _ = await _students(client, workspace_uuid, add_column)
    elsewhere = await add_column(
        table_uuid, name="code", display_name="Code", type="barcode"
    )
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "student",
            "display_name": "Student",
            "type": "lookup",
            "config": {"target_table_uuid": target, "match_column_uuid": elsewhere},
        },
    )
    assert resp.status_code in (400, 404), resp.text
    assert "match_column_uuid" in resp.json()["detail"]


async def test_the_match_column_must_hold_codes(
    client, workspace_uuid, table_uuid, add_column
):
    target, _, _ = await _students(client, workspace_uuid, add_column)
    age = await add_column(target, name="age", display_name="Age", type="number")
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "student",
            "display_name": "Student",
            "type": "lookup",
            "config": {"target_table_uuid": target, "match_column_uuid": age},
        },
    )
    assert resp.status_code == 400, resp.text
    assert "barcode or text" in resp.json()["detail"]


async def test_deleting_the_target_table_clears_the_match_column(
    client, workspace_uuid, table_uuid, add_column
):
    target, _, badge = await _students(client, workspace_uuid, add_column)
    lookup = await _attendance_lookup(client, table_uuid, add_column, target, badge)
    assert (await client.delete(f"/api/tables/{target}")).status_code in (200, 204)

    cols = (await client.get(f"/api/tables/{table_uuid}/columns/")).json()
    config = next(c for c in cols if c["uuid"] == lookup)["config"]
    assert config.get("match_column_uuid") is None


# -- the options endpoint's `code` -------------------------------------------


async def test_options_find_a_row_by_code_and_show_its_label(
    client, workspace_uuid, table_uuid, add_column
):
    target, name, badge = await _students(client, workspace_uuid, add_column)
    ana = await _row(client, target, {name: "Ana Cruz", badge: "STU-0001"})
    await _row(client, target, {name: "Ben Dizon", badge: "STU-0002"})
    lookup = await _attendance_lookup(client, table_uuid, add_column, target, badge)

    found = await client.get(
        f"/api/tables/{table_uuid}/columns/{lookup}/options", params={"code": "STU-0001"}
    )
    assert found.status_code == 200, found.text
    assert [(o["uuid"], o["label"]) for o in found.json()] == [(ana, "Ana Cruz")]

    # Exact, not a search: a prefix of a code finds nothing.
    partial = await client.get(
        f"/api/tables/{table_uuid}/columns/{lookup}/options", params={"code": "STU-000"}
    )
    assert partial.json() == []


async def test_options_by_code_on_a_lookup_with_no_match_column_is_empty(
    client, workspace_uuid, table_uuid, add_column
):
    target, name, badge = await _students(client, workspace_uuid, add_column)
    await _row(client, target, {name: "Ana Cruz", badge: "STU-0001"})
    plain = await add_column(
        table_uuid,
        name="student",
        display_name="Student",
        type="lookup",
        config={"target_table_uuid": target},
    )
    resp = await client.get(
        f"/api/tables/{table_uuid}/columns/{plain}/options", params={"code": "STU-0001"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == []


@pytest_asyncio.fixture
def make_client(engine, session_factory):
    @asynccontextmanager
    async def _make(user):
        orig_engine, orig_factory = db_module.engine, db_module.SessionLocal
        db_module.engine, db_module.SessionLocal = engine, session_factory
        app = create_app()
        app.dependency_overrides[get_current_user] = lambda: user
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
                headers={"Authorization": "Bearer test"},
            ) as c:
                yield c
        finally:
            db_module.engine, db_module.SessionLocal = orig_engine, orig_factory

    return _make


async def test_a_code_cannot_reach_a_row_the_caller_may_not_see(
    client, make_client, session_factory, workspace_uuid, table_uuid, add_column
):
    """A scan picks a row exactly as a search does, so it passes through the same
    gates: `lookup` on the target, then the per-record filter."""
    target, name, badge = await _students(client, workspace_uuid, add_column)
    await _row(client, target, {name: "Ana Cruz", badge: "STU-0001"})
    secret = await _row(client, target, {name: "Ben Dizon", badge: "STU-0002"})
    await client.patch(
        f"/api/tables/{target}/records/{secret}", json={"permissions_inherit": False}
    )
    lookup = await _attendance_lookup(client, table_uuid, add_column, target, badge)

    async with session_factory() as db:
        user = await UserService.create(
            db, UserCreate(username="door", email="door@example.com", password="pw")
        )
        user_uuid = str(user.uuid)
    resp = await client.post(
        "/api/permissions/grants",
        json={
            "resource_type": "table",
            "resource_uuid": table_uuid,
            "user_uuid": user_uuid,
            "actions": ["view"],
        },
    )
    assert resp.status_code == 201, resp.text

    async with make_client(user) as door:
        # No `lookup` on Students at all: refused outright.
        refused = await door.get(
            f"/api/tables/{table_uuid}/columns/{lookup}/options",
            params={"code": "STU-0001"},
        )
        assert refused.status_code in (403, 404), refused.text

    resp = await client.post(
        "/api/permissions/grants",
        json={
            "resource_type": "table",
            "resource_uuid": target,
            "user_uuid": user_uuid,
            "actions": ["lookup"],
        },
    )
    assert resp.status_code == 201, resp.text

    async with make_client(user) as door:
        visible = await door.get(
            f"/api/tables/{table_uuid}/columns/{lookup}/options",
            params={"code": "STU-0001"},
        )
        assert [o["label"] for o in visible.json()] == ["Ana Cruz"]
        # The record taken out of the table's umbrella stays out, by code too.
        hidden = await door.get(
            f"/api/tables/{table_uuid}/columns/{lookup}/options",
            params={"code": "STU-0002"},
        )
        assert hidden.json() == []
