import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from tests.integration.receipt_examples import API, PRODUCT, SUPPLIER, login
from tests.integration.report_examples import additional_receipt, at, csv_rows
from tests.integration.test_corrections import correction
from tests.integration.test_inventory import close, counted, inventory
from tests.integration.test_stock_operations import manual, plain_receipt


@pytest.fixture
async def test_session_factory(schema_engine, upgrade):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "head")
    return async_sessionmaker(schema_engine, expire_on_commit=False)


async def report(client, start="2026-10-01", end="2026-10-31"):
    return await client.get(
        API + "/reports/accounting.csv", params={"date_from": start, "date_to": end}
    )


async def test_accounting_export_by_role(client, catalog_ids, monkeypatch):
    at(monkeypatch, "2026-10-31T23:59:59+03:00")
    receipt = await plain_receipt(client, catalog_ids)
    lot = receipt["lines"][0]["lots"][0]["id"]
    [movement] = (await client.get(API + "/stock/movements")).json()
    assert (await report(client)).status_code == 403
    at(monkeypatch, "2026-11-01T00:00:00+03:00")
    assert (await correction(client, receipt, movement, -1)).status_code == 200
    await manual(client, "transfers", lot, 1, to_zone="quarantine")
    await manual(
        client,
        "supplier-returns",
        lot,
        1,
        from_zone="quarantine",
        receipt_id=receipt["id"],
    )
    doc = await inventory(client)
    doc = await counted(client, doc, doc["lines"][0]["id"], 2, "Неучтенная упаковка")
    assert (await close(client, doc)).status_code == 200
    await login(client, "manager", "test-key")
    assert (
        await client.put(
            f"{API}/products/{catalog_ids['product_id']}",
            json=PRODUCT | {"name": "Новое имя"},
        )
    ).status_code == 200
    assert (
        await client.put(
            f"{API}/suppliers/{catalog_ids['supplier_id']}",
            json=SUPPLIER | {"name": "Другой поставщик"},
        )
    ).status_code == 200
    october = csv_rows(await report(client))
    assert len(october) == 2
    assert october[1][2:4] == ["2026-10-31", str(receipt["id"])]
    assert october[1][4] == "00017"
    assert october[1][6:8] == [SUPPLIER["name"], PRODUCT["name"]]
    assert october[1][-3:] == ["3", "1,2349", "3,70"]
    november = csv_rows(await report(client, "2026-11-01", "2026-11-30"))
    assert len(november) == 2
    assert november[1][0] == "Корректировка"
    assert november[1][-3:] == ["-1", "1,2349", "-1,23"]
    assert len(csv_rows(await report(client, "2026-09-01", "2026-09-30"))) == 1
    assert (await report(client, "2026-11-02", "2026-11-01")).status_code == 422
    assert (await client.get(API + "/reports/accounting.csv")).status_code == 422
    journal = await client.get(
        API + "/documents",
        params={"date_from": "2026-10-31", "date_to": "2026-10-31", "status": "posted"},
    )
    assert [r["id"] for r in journal.json()] == [receipt["id"]]
    assert (
        await client.get(
            API + "/documents",
            params={"date_from": "2026-11-02", "date_to": "2026-11-01"},
        )
    ).status_code == 422


async def test_signed_rounding_matches_correction_print(
    client, catalog_ids, monkeypatch
):
    at(monkeypatch, "2026-10-05T12:00:00+03:00")
    await plain_receipt(client, catalog_ids)
    receipt = await additional_receipt(client, "00018", price="1.0050")
    movement = (
        await client.get(
            API + "/stock/movements",
            params={"lot_id": receipt["lines"][0]["lots"][0]["id"]},
        )
    ).json()[0]
    for delta, amount in [(-1, "-1,01"), (1, "1,01")]:
        result = await correction(client, receipt, movement, delta)
        assert result.status_code == 200, result.text
        printed = (
            await client.get(f"{API}/documents/{result.json()['id']}/print")
        ).json()
        assert printed["total"].replace(".", ",") == amount
    await login(client, "manager", "test-key")
    rows = csv_rows(await report(client))
    assert [row[-1] for row in rows[1:]] == ["3,70", "3,02", "-1,01", "1,01"]


async def test_two_series_are_separate_rows_without_duplication(
    client, catalog_ids, monkeypatch
):
    from tests.integration.receipt_examples import INVOICES
    from tests.integration.test_receipt_series import A, B, checks, draft, post

    at(monkeypatch, "2030-03-10T00:05:00+03:00")
    assert (
        await client.put(
            f"{API}/products/{catalog_ids['product_id']}",
            json=PRODUCT | {"tracking": "medicine"},
        )
    ).status_code == 200
    await login(client, "pharm", "pharm-pass")
    assert (
        await client.post(API + "/product-codes", json=catalog_ids | {"code": "00043"})
    ).status_code == 200
    doc = await draft(client, (INVOICES / "series.xml").read_bytes())
    checked = await checks(client, doc, lots=[A | {"accepted": 6}, B | {"accepted": 4}])
    assert (await post(client, checked.json())).status_code == 200
    printed = (await client.get(f"{API}/documents/{doc['id']}/print")).json()
    await login(client, "manager", "test-key")
    rows = csv_rows(await report(client, "2030-03-10", "2030-03-10"))
    assert len(rows) == 3
    assert [r[-4:] for r in rows[1:]] == [
        ["00А", "6", "100,0000", "600,00"],
        ["00Б", "4", "100,0000", "400,00"],
    ]
    assert printed["total"] == "1000.00"
