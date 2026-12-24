"""The `barcode` column type, over the HTTP API.

A barcode's *format* is part of what a valid value is. Code 128 takes any printable
ASCII and stores it as typed; EAN-13 and UPC-A are digits with a GS1 check digit,
which the column adds when it is left off and verifies when it is not. Every
spelling of one code — `4006-3813-3393-1`, `4006381333931`, the twelve digits
without the check digit — is stored as one string, which is what `unique` and a
filter depend on.

Reference codes used throughout: `4006381333931` (EAN-13) and `036000291452`
(UPC-A) are both valid, with check digits 1 and 2.
"""
import pytest

EAN = "4006381333931"
UPC = "036000291452"


async def _add_barcode_column(
    client, table_uuid: str, name="code", **config
) -> str:
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": name,
            "display_name": name.title(),
            "type": "barcode",
            "config": config,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["uuid"]


async def _write(client, table_uuid, col, value):
    return await client.post(
        f"/api/tables/{table_uuid}/records/", json={"data": {col: value}}
    )


# -- Code 128, the default ---------------------------------------------------


async def test_code_128_is_the_default_and_stores_the_code_as_typed(
    client, table_uuid
):
    col = await _add_barcode_column(client, table_uuid)
    resp = await _write(client, table_uuid, col, "  STU-0042 ")
    assert resp.status_code == 201, resp.text
    # Trimmed, and nothing else: case and inner punctuation are part of the code.
    assert resp.json()["data"][col] == "STU-0042"


async def test_code_128_keeps_case(client, table_uuid):
    """`ab-1` and `AB-1` are different codes to a scanner, so they are two values."""
    col = await _add_barcode_column(client, table_uuid, unique=True)
    assert (await _write(client, table_uuid, col, "ab-1")).status_code == 201
    assert (await _write(client, table_uuid, col, "AB-1")).status_code == 201


@pytest.mark.parametrize(
    "value",
    [
        "Café",  # not ASCII: the symbology cannot draw it
        "tab\there",  # a control character
        "x" * 81,  # past the length cap
        {"code": "A"},  # not a scalar
        True,
    ],
)
async def test_code_128_refuses_what_it_cannot_draw(client, table_uuid, value):
    col = await _add_barcode_column(client, table_uuid)
    resp = await _write(client, table_uuid, col, value)
    assert resp.status_code == 400, f"{value!r} was accepted: {resp.text}"


async def test_blank_is_an_empty_cell_not_an_error(client, table_uuid):
    col = await _add_barcode_column(client, table_uuid)
    resp = await _write(client, table_uuid, col, "   ")
    assert resp.status_code == 201, resp.text
    assert resp.json()["data"].get(col) is None


# -- EAN-13 and UPC-A --------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        EAN,
        "4006-3813-3393-1",  # separators as printed on a box
        "4 006381 333931",
        "400638133393",  # check digit left off: added
        4006381333931,  # a JSON number from an API client
    ],
)
async def test_an_ean_13_is_stored_canonically(client, table_uuid, raw):
    col = await _add_barcode_column(client, table_uuid, barcode_format="ean13")
    resp = await _write(client, table_uuid, col, raw)
    assert resp.status_code == 201, resp.text
    assert resp.json()["data"][col] == EAN


@pytest.mark.parametrize(
    "raw",
    [
        UPC,
        "03600029145",  # eleven digits: check digit added
        "0" + UPC,  # how scanners often report a UPC-A: as the EAN-13 it is
    ],
)
async def test_a_upc_a_is_stored_canonically(client, table_uuid, raw):
    col = await _add_barcode_column(client, table_uuid, barcode_format="upca")
    resp = await _write(client, table_uuid, col, raw)
    assert resp.status_code == 201, resp.text
    assert resp.json()["data"][col] == UPC


async def test_leading_zeros_survive(client, table_uuid):
    """The reason the type stores a string even when every character is a digit."""
    col = await _add_barcode_column(client, table_uuid, barcode_format="upca")
    resp = await _write(client, table_uuid, col, UPC)
    assert resp.json()["data"][col].startswith("0")


@pytest.mark.parametrize(
    "fmt,value",
    [
        ("ean13", "4006381333932"),  # wrong check digit: refused, never "corrected"
        ("ean13", "40063813339"),  # too short
        ("ean13", "40063813339311"),  # too long
        ("ean13", "40063813339A1"),  # not digits
        ("ean13", "４００６３８１３３３９３１"),  # full-width digits are not ASCII digits
        ("upca", "036000291453"),
        ("upca", "1036000291452"),  # 13 digits not starting with 0 is no UPC-A
    ],
)
async def test_a_gtin_refuses_a_bad_code(client, table_uuid, fmt, value):
    col = await _add_barcode_column(client, table_uuid, barcode_format=fmt)
    resp = await _write(client, table_uuid, col, value)
    assert resp.status_code == 400, f"{value!r} was accepted: {resp.text}"


async def test_a_wrong_check_digit_says_which_one_was_expected(client, table_uuid):
    col = await _add_barcode_column(client, table_uuid, barcode_format="ean13")
    resp = await _write(client, table_uuid, col, "4006381333932")
    assert "expected 1" in resp.json()["detail"]


async def test_unique_sees_every_spelling_as_one_code(client, table_uuid):
    col = await _add_barcode_column(
        client, table_uuid, barcode_format="ean13", unique=True
    )
    assert (await _write(client, table_uuid, col, "400638133393")).status_code == 201
    second = await _write(client, table_uuid, col, "4006-3813-3393-1")
    assert second.status_code == 409, second.text


# -- configuration -----------------------------------------------------------


async def test_an_unknown_format_is_refused(client, table_uuid):
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "code",
            "display_name": "Code",
            "type": "barcode",
            "config": {"barcode_format": "qr"},
        },
    )
    assert resp.status_code == 400, resp.text
    assert "barcode_format" in resp.json()["detail"]


async def test_a_default_is_refused(client, table_uuid):
    """One code stamped on every new record is a duplicate, not a default."""
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "code",
            "display_name": "Code",
            "type": "barcode",
            "config": {"default": "STU-0001"},
        },
    )
    assert resp.status_code == 400, resp.text
    assert "default" in resp.json()["detail"]


async def test_multiple_is_refused(client, table_uuid):
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "code",
            "display_name": "Code",
            "type": "barcode",
            "config": {"multiple": True},
        },
    )
    assert resp.status_code == 400, resp.text


async def test_the_format_can_change_on_an_empty_column(client, table_uuid):
    col = await _add_barcode_column(client, table_uuid)
    resp = await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}",
        json={"config": {"barcode_format": "ean13"}},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["config"]["barcode_format"] == "ean13"


async def test_the_format_can_change_when_every_value_already_fits(
    client, table_uuid
):
    col = await _add_barcode_column(client, table_uuid)
    assert (await _write(client, table_uuid, col, EAN)).status_code == 201
    resp = await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}",
        json={"config": {"barcode_format": "ean13"}},
    )
    assert resp.status_code == 200, resp.text


async def test_a_format_change_that_would_strand_values_is_refused(
    client, table_uuid
):
    col = await _add_barcode_column(client, table_uuid)
    assert (await _write(client, table_uuid, col, "STU-0042")).status_code == 201
    assert (await _write(client, table_uuid, col, EAN)).status_code == 201

    resp = await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}",
        json={"config": {"barcode_format": "ean13"}},
    )
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert "1 stored value" in detail
    assert "STU-0042" in detail

    # And nothing changed: the column is still Code 128.
    cols = (await client.get(f"/api/tables/{table_uuid}/columns/")).json()
    stored = next(c for c in cols if c["uuid"] == col)
    assert stored["config"].get("barcode_format") in (None, "code128")


async def test_a_value_that_would_need_rewriting_also_blocks_the_change(
    client, table_uuid
):
    """Twelve digits are a fine Code 128 and a fixable EAN-13 — but fixing them is a
    rewrite of stored data, which a config save does not do behind anybody's back."""
    col = await _add_barcode_column(client, table_uuid)
    assert (await _write(client, table_uuid, col, "400638133393")).status_code == 201
    resp = await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}",
        json={"config": {"barcode_format": "ean13"}},
    )
    assert resp.status_code == 400, resp.text


async def test_a_binned_value_also_blocks_the_change(client, table_uuid):
    """A restore brings a value back without re-validating it."""
    col = await _add_barcode_column(client, table_uuid)
    record = (await _write(client, table_uuid, col, "STU-0042")).json()["uuid"]
    await client.delete(f"/api/tables/{table_uuid}/records/{record}")
    resp = await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}",
        json={"config": {"barcode_format": "ean13"}},
    )
    assert resp.status_code == 400, resp.text


async def test_unrelated_config_edits_do_not_rescan_the_values(client, table_uuid):
    """Only a *format* change is checked against the stored values."""
    col = await _add_barcode_column(client, table_uuid)
    assert (await _write(client, table_uuid, col, "STU-0042")).status_code == 201
    resp = await client.patch(
        f"/api/tables/{table_uuid}/columns/{col}",
        json={"config": {"help_text": "Printed on the badge"}},
    )
    assert resp.status_code == 200, resp.text


async def test_a_barcode_can_be_named_in_a_formula(client, table_uuid):
    col = await _add_barcode_column(client, table_uuid)
    resp = await client.post(
        f"/api/tables/{table_uuid}/columns/",
        json={
            "name": "label",
            "display_name": "Label",
            "type": "calculated",
            "config": {"formula": 'CONCAT("#", code)'},
        },
    )
    assert resp.status_code == 201, resp.text
    record = await _write(client, table_uuid, col, "STU-0042")
    assert record.json()["data"][resp.json()["uuid"]] == "#STU-0042"


# -- import, export, conversion ----------------------------------------------


async def test_import_normalizes_and_rejects_row_by_row(client, table_uuid):
    col = await _add_barcode_column(client, table_uuid, barcode_format="ean13")
    csv = "code\n4006-3813-3393-1\nnot a code\n"
    resp = await client.post(
        f"/api/tables/{table_uuid}/import",
        files={"file": ("rows.csv", csv, "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["created"] == 1
    assert len(body["errors"]) == 1

    records = (await client.get(f"/api/tables/{table_uuid}/records/")).json()
    assert [r["data"][col] for r in records] == [EAN]


async def test_an_export_keeps_leading_zeros_and_reimports_unchanged(
    client, table_uuid
):
    col = await _add_barcode_column(client, table_uuid, barcode_format="upca")
    await _write(client, table_uuid, col, UPC)

    exported = await client.post(
        f"/api/tables/{table_uuid}/export", json={"format": "csv"}
    )
    assert exported.status_code == 200, exported.text
    assert UPC in exported.text

    again = await client.post(
        f"/api/tables/{table_uuid}/import",
        files={"file": ("rows.csv", exported.text, "text/csv")},
    )
    assert again.status_code == 200, again.text
    records = (await client.get(f"/api/tables/{table_uuid}/records/")).json()
    assert [r["data"][col] for r in records] == [UPC, UPC]


async def test_converting_a_text_column_tidies_it_into_codes(
    client, table_uuid, add_column
):
    text = await add_column(table_uuid, name="code", display_name="Code", type="text")
    for typed in ("4006-3813-3393-1", "400638133393", "not a code"):
        resp = await client.post(
            f"/api/tables/{table_uuid}/records/", json={"data": {text: typed}}
        )
        assert resp.status_code == 201, resp.text

    report = await client.post(
        f"/api/tables/{table_uuid}/columns/{text}/convert",
        json={"type": "barcode", "config": {"barcode_format": "ean13"}},
    )
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["new_type"] == "barcode"
    assert body["converted"] == 2
    assert body["failed"] == 1

    applied = await client.post(
        f"/api/tables/{table_uuid}/columns/{text}/convert/apply",
        json={"type": "barcode", "config": body["config"]},
    )
    assert applied.status_code == 200, applied.text

    records = (await client.get(f"/api/tables/{table_uuid}/records/")).json()
    assert sorted(
        v for v in (r["data"].get(text) for r in records) if v is not None
    ) == [EAN, EAN]


async def test_a_view_filter_matches_the_stored_code(client, table_uuid):
    """Text semantics: a filter compares the canonical string the cell holds, so a
    code typed without its check digit is found by the full one."""
    col = await _add_barcode_column(client, table_uuid, barcode_format="ean13")
    await _write(client, table_uuid, col, "400638133393")
    await _write(client, table_uuid, col, "036000291452")  # a UPC, read as EAN-13

    views = (await client.get(f"/api/tables/{table_uuid}/views/")).json()
    view = views[0]["uuid"]
    await client.patch(
        f"/api/tables/{table_uuid}/views/{view}",
        json={
            "config": {
                "filters": {
                    "conjunction": "and",
                    "conditions": [{"column_uuid": col, "operator": "=", "value": EAN}],
                }
            }
        },
    )
    rows = (
        await client.get(f"/api/tables/{table_uuid}/records/?view_uuid={view}")
    ).json()
    assert [r["data"][col] for r in rows] == [EAN]
