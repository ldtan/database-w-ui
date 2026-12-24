"""Barcode columns that generate their own codes (`auto_generate`).

The rules these pin, in the order a person meets them: a record created with the cell
empty gets the next code in the column's pattern; a typed or scanned code always wins;
an edit never generates; a number already in use — typed by hand, or held by a record
in the bin — is stepped over, never reissued; and the records that predate generation
get theirs from an explicit fill, oldest first.
"""
import pytest

from src.tables.columns.validation import gtin_check_digit


async def _generating_column(client, table_uuid, name="code", **config):
    body = {"unique": True, "auto_generate": True, "generate_prefix": "STU-", **config}
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": name,
            "display_name": name.title(),
            "type": "barcode",
            "config": body,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["uuid"]


async def _create(client, table_uuid, data=None):
    resp = await client.post(
        f"/api/tables/{table_uuid}/records/", json={"data": data or {}}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# -- generating on create ----------------------------------------------------


async def test_records_created_without_a_code_get_the_next_one(client, table_uuid):
    col = await _generating_column(client, table_uuid)
    codes = [(await _create(client, table_uuid))["data"][col] for _ in range(3)]
    assert codes == ["STU-000001", "STU-000002", "STU-000003"]


async def test_a_typed_code_wins(client, table_uuid):
    col = await _generating_column(client, table_uuid)
    typed = await _create(client, table_uuid, {col: "VIP-1"})
    assert typed["data"][col] == "VIP-1"
    # And it did not use up a number.
    assert (await _create(client, table_uuid))["data"][col] == "STU-000001"


async def test_a_blank_string_counts_as_empty(client, table_uuid):
    col = await _generating_column(client, table_uuid)
    assert (await _create(client, table_uuid, {col: "  "}))["data"][col] == "STU-000001"


async def test_an_edit_never_generates(client, table_uuid, add_column):
    """A code is an identity: a record must not acquire one because somebody edited
    another field of it."""
    note = await add_column(table_uuid, name="note", display_name="Note", type="text")
    col = await _generating_column(client, table_uuid)
    record = await _create(client, table_uuid, {col: "VIP-1"})

    cleared = await client.patch(
        f"/api/tables/{table_uuid}/records/{record['uuid']}", json={"data": {col: None}}
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"].get(col) is None

    edited = await client.patch(
        f"/api/tables/{table_uuid}/records/{record['uuid']}",
        json={"data": {note: "hello"}},
    )
    assert edited.json()["data"].get(col) is None


async def test_required_is_satisfied_by_the_generated_code(client, table_uuid):
    col = await _generating_column(client, table_uuid, required=True)
    assert (await _create(client, table_uuid))["data"][col] == "STU-000001"


async def test_a_hand_typed_code_in_the_sequence_is_stepped_over(client, table_uuid):
    col = await _generating_column(client, table_uuid)
    assert (await _create(client, table_uuid))["data"][col] == "STU-000001"
    await _create(client, table_uuid, {col: "STU-000002"})  # typed ahead of the counter
    assert (await _create(client, table_uuid))["data"][col] == "STU-000003"


async def test_a_binned_records_code_is_never_reissued(client, table_uuid):
    """Restoring it would be refused as a duplicate otherwise."""
    col = await _generating_column(client, table_uuid)
    first = await _create(client, table_uuid)
    await client.delete(f"/api/tables/{table_uuid}/records/{first['uuid']}")
    assert (await _create(client, table_uuid))["data"][col] == "STU-000002"
    restored = await client.post(
        f"/api/tables/{table_uuid}/records/{first['uuid']}/restore"
    )
    assert restored.status_code == 200, restored.text


async def test_a_permanently_deleted_records_number_is_not_reused_either(
    client, table_uuid
):
    """The counter only goes up — a printed badge may outlive its record."""
    col = await _generating_column(client, table_uuid)
    first = await _create(client, table_uuid)
    await client.delete(f"/api/tables/{table_uuid}/records/{first['uuid']}")
    purged = await client.delete(
        f"/api/tables/{table_uuid}/records/{first['uuid']}/permanent"
    )
    if purged.status_code == 404:
        pytest.skip("no per-record permanent delete route on this build")
    assert (await _create(client, table_uuid))["data"][col] == "STU-000002"


async def test_the_sequence_starts_after_codes_already_in_the_column(
    client, table_uuid
):
    """Generation turned on over a column people have been typing into."""
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "code",
            "display_name": "Code",
            "type": "barcode",
            "config": {"unique": True},
        },
    )
    col = resp.json()["uuid"]
    for code in ("STU-000041", "STU-7", "OTHER-000900"):
        await _create(client, table_uuid, {col: code})

    on = await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}",
        json={"config": {"auto_generate": True, "generate_prefix": "STU-"}},
    )
    assert on.status_code == 200, on.text
    # Only codes in the pattern count: STU-7 is too short, OTHER- another prefix.
    assert (await _create(client, table_uuid))["data"][col] == "STU-000042"


async def test_a_new_prefix_starts_its_own_sequence(client, table_uuid):
    col = await _generating_column(client, table_uuid)
    await _create(client, table_uuid)
    await _create(client, table_uuid)
    resp = await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}",
        json={"config": {"generate_prefix": "EMP-"}},
    )
    assert resp.status_code == 200, resp.text
    assert (await _create(client, table_uuid))["data"][col] == "EMP-000001"


async def test_switching_back_on_jumps_past_codes_typed_meanwhile(client, table_uuid):
    col = await _generating_column(client, table_uuid)
    await _create(client, table_uuid)  # STU-000001
    await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}", json={"config": {"auto_generate": False}}
    )
    await _create(client, table_uuid, {col: "STU-000500"})
    await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}", json={"config": {"auto_generate": True}}
    )
    assert (await _create(client, table_uuid))["data"][col] == "STU-000501"


async def test_running_out_of_codes_is_refused_with_a_way_forward(client, table_uuid):
    col = await _generating_column(client, table_uuid, generate_digits=1)
    for expected in range(1, 10):
        assert (await _create(client, table_uuid))["data"][col] == f"STU-{expected}"
    resp = await client.post(f"/api/tables/{table_uuid}/records/", json={"data": {}})
    assert resp.status_code == 400, resp.text
    assert "another digit" in resp.json()["detail"]


async def test_an_ean_13_sequence_carries_valid_check_digits(client, table_uuid):
    col = await _generating_column(
        client, table_uuid, barcode_format="ean13", generate_prefix="20"
    )
    code = (await _create(client, table_uuid))["data"][col]
    assert len(code) == 13 and code.startswith("20")
    assert code[-1] == gtin_check_digit(code[:-1])
    assert code == "200000000001" + gtin_check_digit("200000000001")


async def test_an_import_generates_for_the_rows_without_a_code(
    client, table_uuid, add_column
):
    """And a row the import rejects gives its number back — its savepoint rolls the
    counter back with everything else it did."""
    name = await add_column(table_uuid, name="name", display_name="Name", type="text")
    col = await _generating_column(client, table_uuid, required=True)
    await add_column(
        table_uuid,
        name="age",
        display_name="Age",
        type="number",
        config={"min": 0},
    )
    csv = "name,code,age\nAna,,10\nBen,,-1\nCai,VIP-9,3\nDee,,4\n"
    resp = await client.post(
        f"/api/tables/{table_uuid}/import",
        files={"file": ("rows.csv", csv, "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["created"] == 3
    rows = (await client.get(f"/api/tables/{table_uuid}/records/")).json()
    got = {r["data"][name]: r["data"][col] for r in rows}
    assert got == {"Ana": "STU-000001", "Cai": "VIP-9", "Dee": "STU-000002"}


# -- configuration -----------------------------------------------------------


async def test_generation_requires_unique(client, table_uuid):
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "code",
            "display_name": "Code",
            "type": "barcode",
            "config": {"auto_generate": True},
        },
    )
    assert resp.status_code == 400, resp.text
    assert "unique" in resp.json()["detail"]

    col = await _generating_column(client, table_uuid, name="code2")
    off = await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}", json={"config": {"unique": False}}
    )
    assert off.status_code == 400, off.text


async def test_only_a_barcode_column_generates(client, table_uuid):
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "code",
            "display_name": "Code",
            "type": "text",
            "config": {"auto_generate": True, "unique": True},
        },
    )
    assert resp.status_code == 400, resp.text


@pytest.mark.parametrize(
    "config",
    [
        {"barcode_format": "ean13", "generate_prefix": "AB"},  # not digits
        {"barcode_format": "ean13", "generate_prefix": "123456789012"},  # no room left
        {"generate_prefix": "Café-"},  # not drawable in Code 128
        {"generate_prefix": "X" * 21},
        {"generate_digits": 0},
        {"generate_digits": 19},
    ],
)
async def test_a_pattern_that_cannot_make_codes_is_refused(client, table_uuid, config):
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "code",
            "display_name": "Code",
            "type": "barcode",
            "config": {"unique": True, "auto_generate": True, **config},
        },
    )
    assert resp.status_code == 400, f"{config} was accepted: {resp.text}"


# -- filling the records that predate it -------------------------------------


async def test_fill_gives_every_record_without_a_code_one_oldest_first(
    client, table_uuid, add_column
):
    name = await add_column(table_uuid, name="name", display_name="Name", type="text")
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "code",
            "display_name": "Code",
            "type": "barcode",
            "config": {"unique": True},
        },
    )
    col = resp.json()["uuid"]
    for who, code in (("Ana", None), ("Ben", "STU-000001"), ("Cai", None), ("Dee", None)):
        await _create(client, table_uuid, {name: who, **({col: code} if code else {})})
    binned = await _create(client, table_uuid, {name: "Eve"})
    await client.delete(f"/api/tables/{table_uuid}/records/{binned['uuid']}")

    refused = await client.post(f"/api/tables/{table_uuid}/columns/{col}/fill-codes")
    assert refused.status_code == 400, "fill ran on a column that does not generate"

    await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}",
        json={"config": {"auto_generate": True, "generate_prefix": "STU-"}},
    )
    filled = await client.post(f"/api/tables/{table_uuid}/columns/{col}/fill-codes")
    assert filled.status_code == 200, filled.text
    assert filled.json() == {"filled": 3}

    rows = (await client.get(f"/api/tables/{table_uuid}/records/")).json()
    got = {r["data"][name]: r["data"].get(col) for r in rows}
    # Oldest first, stepping over Ben's existing STU-000001; the binned Eve untouched.
    assert got == {
        "Ana": "STU-000002",
        "Ben": "STU-000001",
        "Cai": "STU-000003",
        "Dee": "STU-000004",
    }
    # And the counter carries on from there.
    assert (await _create(client, table_uuid))["data"][col] == "STU-000005"

    again = await client.post(f"/api/tables/{table_uuid}/columns/{col}/fill-codes")
    assert again.json() == {"filled": 0}


async def test_fill_refreshes_a_formula_that_reads_the_code(client, table_uuid):
    """Otherwise the stored index a filter reads would still say the code was empty."""
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "code",
            "display_name": "Code",
            "type": "barcode",
            "config": {"unique": True},
        },
    )
    col = resp.json()["uuid"]
    calc = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "label",
            "display_name": "Label",
            "type": "calculated",
            "config": {"formula": 'CONCAT("#", code)'},
        },
    )
    calc_uuid = calc.json()["uuid"]
    await _create(client, table_uuid)
    await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}",
        json={"config": {"auto_generate": True, "generate_prefix": "STU-"}},
    )
    await client.post(f"/api/tables/{table_uuid}/columns/{col}/fill-codes")

    views = (await client.get(f"/api/tables/{table_uuid}/views/")).json()
    await client.patch(
        f"/api/tables/{table_uuid}/views/{views[0]['uuid']}",
        json={
            "config": {
                "filters": {
                    "conjunction": "and",
                    "conditions": [
                        {"column_uuid": calc_uuid, "operator": "=", "value": "#STU-000001"}
                    ],
                }
            }
        },
    )
    rows = (
        await client.get(
            f"/api/tables/{table_uuid}/records/?view_uuid={views[0]['uuid']}"
        )
    ).json()
    assert len(rows) == 1


async def test_a_cloned_table_carries_on_from_its_copied_records(client, table_uuid):
    col = await _generating_column(client, table_uuid)
    await _create(client, table_uuid)
    await _create(client, table_uuid)

    clone = await client.post(
        f"/api/tables/{table_uuid}/clone", json={"with_records": True}
    )
    assert clone.status_code == 201, clone.text
    clone_uuid = clone.json()["uuid"]
    clone_cols = (await client.get(f"/api/tables/{clone_uuid}/columns/")).json()
    clone_col = next(c["uuid"] for c in clone_cols if c["name"] == "code")
    made = await client.post(f"/api/tables/{clone_uuid}/records/", json={"data": {}})
    assert made.status_code == 201, made.text
    assert made.json()["data"][clone_col] == "STU-000003"
    # The original's sequence is its own.
    assert (await _create(client, table_uuid))["data"][col] == "STU-000003"
