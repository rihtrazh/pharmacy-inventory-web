import asyncio

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.stock.repository import StockRepository
from tests.integration.receipt_examples import API
from tests.integration.report_examples import additional_receipt, at
from tests.integration.test_stock_operations import (
    manual,
    marked_receipt,
    plain_receipt,
)


@pytest.fixture
async def test_session_factory(schema_engine, upgrade):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "head")
    return async_sessionmaker(schema_engine, expire_on_commit=False)


async def test_history_opening_pages_and_historical_quantity(
    client, catalog_ids, monkeypatch
):
    at(monkeypatch, "2026-10-31T23:59:59+03:00")
    receipt = await plain_receipt(client, catalog_ids)
    product = catalog_ids["product_id"]
    lot = receipt["lines"][0]["lots"][0]["id"]
    at(monkeypatch, "2026-11-01T00:00:00+03:00")
    await manual(client, "transfers", lot, 2, to_zone="quarantine")
    await manual(client, "write-offs", lot, 1, from_zone="quarantine")
    url = f"{API}/stock/lots/{lot}/movements"
    params = {"date_from": "2026-11-01", "date_to": "2026-11-30", "limit": 1}
    pages = [
        (await client.get(url, params=params | {"offset": n})).json() for n in range(3)
    ]
    assert all((p["opening"], p["change"], p["closing"]) == (3, -1, 2) for p in pages)
    assert [p["movements"][0]["delta"] for p in pages] == [-2, 2, -1]
    assert len({p["movements"][0]["id"] for p in pages}) == 3
    historical = await client.get(
        API + "/stock/balances", params={"at": "2026-10-31T23:59:59+03:00"}
    )
    assert historical.status_code == 200, historical.text
    assert (
        historical.json()[0]["on_hand"] == 3
        and historical.json()[0]["available"] is None
    )
    assert (
        await client.get(API + "/stock/balances", params={"at": "2026-10-31T23:59:59"})
    ).status_code == 422
    row = (
        await client.get(
            API + "/stock/balances",
            params={"zone": "quarantine", "q": "00042", "in_stock": True},
        )
    ).json()[0]
    assert (row["scope_zone"], row["on_hand"], row["available"]) == ("quarantine", 1, 0)
    detail = await client.get(f"{API}/stock/balances/{product}")
    assert detail.status_code == 200, detail.text
    assert (detail.json()["on_hand"], detail.json()["available"]) == (2, 1)
    assert {r["receipt_id"] for r in detail.json()["positions"]} == {receipt["id"]}
    assert (
        await client.get(API + "/stock/balances", params={"in_stock": False})
    ).json() == []
    assert (
        await client.get(API + "/stock/balances", params={"q": "missing"})
    ).json() == []


async def test_two_receipts_same_series_and_all_unavailable_reasons(
    client, marked_catalog, headers
):
    first, codes = await marked_receipt(client, headers, "a", 1, "a", False)
    second, _ = await marked_receipt(client, headers, "b", 1, "b", False)
    lot = first["lines"][0]["lots"][0]["id"]
    await manual(client, "transfers", lot, 1, codes, to_zone="quarantine")
    detail = (await client.get(f"{API}/stock/balances/{marked_catalog}")).json()
    assert (detail["on_hand"], detail["available"]) == (2, 0)
    assert {r["receipt_id"] for r in detail["positions"]} == {first["id"], second["id"]}
    assert {r["series_number"] for r in detail["positions"]} == {"Д08-А"}
    assert detail["positions"][0]["unavailable_reasons"] == [
        "unconfirmed",
        "quarantine",
    ]
    one = (
        await client.get(
            f"{API}/stock/balances/{marked_catalog}", params={"offset": 1, "limit": 1}
        )
    ).json()
    assert len(one["positions"]) == 1 and one["on_hand"] == 2
    assert (await client.get(API + "/stock/balances", params={"q": codes[0]})).json()[
        0
    ]["product_id"] == marked_catalog


async def test_detail_keeps_one_snapshot_during_transfer(
    client, catalog_ids, monkeypatch
):
    receipt = await plain_receipt(client, catalog_ids)
    lot = receipt["lines"][0]["lots"][0]["id"]
    read, moved = asyncio.Event(), asyncio.Event()
    original = StockRepository.balance_details

    async def delayed(self, *args):
        read.set()
        await moved.wait()
        return await original(self, *args)

    monkeypatch.setattr(StockRepository, "balance_details", delayed)
    task = asyncio.create_task(
        client.get(f"{API}/stock/balances/{catalog_ids['product_id']}")
    )
    try:
        async with asyncio.timeout(10):
            await read.wait()
            _, result = await manual(client, "transfers", lot, 2, to_zone="quarantine")
            assert result.status_code == 200
            moved.set()
            response = await task
        assert response.status_code == 200, response.text
        data = response.json()
        assert (data["on_hand"], data["available"]) == (3, 3)
        assert [(r["zone"], r["quantity"]) for r in data["positions"]] == [("main", 3)]
    finally:
        moved.set()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    assert (
        await client.get(f"{API}/stock/balances/{catalog_ids['product_id']}")
    ).json()["available"] == 1


async def test_filters_and_zero_balance_card(client, catalog_ids):
    product_id = catalog_ids["product_id"]
    zero = (await client.get(f"{API}/stock/balances/{product_id}")).json()
    assert (zero["on_hand"], zero["available"], zero["positions"]) == (0, 0, [])
    assert (
        len(
            (
                await client.get(API + "/stock/balances", params={"in_stock": False})
            ).json()
        )
        == 1
    )
    await plain_receipt(client, catalog_ids)
    await additional_receipt(client, "second")
    assert (await client.get(f"{API}/stock/balances/{product_id}")).json()[
        "on_hand"
    ] == 6
    assert (
        await client.get(
            API + "/stock/balances",
            params={"expiry_from": "2030-01-02", "expiry_to": "2030-01-01"},
        )
    ).status_code == 422
    assert (
        await client.get(f"{API}/stock/balances/{product_id}", params={"limit": 101})
    ).status_code == 422
