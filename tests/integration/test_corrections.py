import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from tests.integration.receipt_examples import API
from tests.integration.test_stock_operations import balance, manual, plain_receipt


@pytest.fixture
async def test_session_factory(schema_engine, upgrade):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "head")
    return async_sessionmaker(schema_engine, expire_on_commit=False)


async def correction(client, receipt, movement, delta, *, post=True, **extra):
    item = (
        dict(
            base_line_id=movement["line_id"],
            lot_id=movement["lot_id"],
            zone=movement["zone"],
            base_movement_id=movement["id"],
            delta=delta,
        )
        | extra
    )
    response = await client.post(
        API + "/stock/corrections",
        json=dict(
            base_document_id=receipt["id"],
            reason="Подтверждено фактическим пересчетом",
            lines=[item],
        ),
    )
    assert response.status_code == 200, response.text
    doc = response.json()
    if not post:
        return doc
    return await client.post(
        f"{API}/stock/documents/{doc['id']}/post", json={"revision": doc["revision"]}
    )


async def test_receipt_correction_preserves_original(client, catalog_ids):
    receipt = await plain_receipt(client, catalog_ids)
    original = (await client.get(f"{API}/documents/{receipt['id']}/print")).json()
    [movement] = (await client.get(API + "/stock/movements")).json()
    first = await correction(client, receipt, movement, -1)
    assert first.status_code == 200, first.text
    second = await correction(client, receipt, movement, -1)
    assert second.status_code == 200
    assert await balance(client) == (1, 1)
    assert (await correction(client, receipt, movement, -2)).status_code == 409
    assert await balance(client) == (1, 1)
    assert (
        await client.get(f"{API}/documents/{receipt['id']}/print")
    ).json() == original
    assert (await client.get(f"{API}/documents/{receipt['id']}")).json() == receipt
    repeated = await client.post(
        f"{API}/stock/documents/{first.json()['id']}/post", json={"revision": 1}
    )
    assert repeated.json() == first.json()
    history = (await client.get(API + "/stock/movements")).json()
    assert [r["delta"] for r in history] == [3, -1, -1]
    assert all(r["base_movement_id"] == movement["id"] for r in history[1:])
    assert (await correction(client, receipt, movement, 1)).status_code == 200
    assert await balance(client) == (2, 2)

    from tests.integration.receipt_examples import login

    assert first.json()["posted_by"] == receipt["posted_by"]
    assert first.json()["posted_at"] is not None
    assert first.json()["base_document_id"] == receipt["id"]
    await login(client, "manager", "test-key")
    assert (
        await client.post(
            f"{API}/stock/documents/{first.json()['id']}/post", json={"revision": 1}
        )
    ).status_code == 403
    assert (
        await client.post(API + "/stock/corrections", json=first.json()["operation"])
    ).status_code == 403


async def test_transfer_correction_and_concurrency(client, catalog_ids):
    receipt = await plain_receipt(client, catalog_ids)
    lot = receipt["lines"][0]["lots"][0]["id"]
    _, result = await manual(client, "transfers", lot, 2, to_zone="quarantine")
    transfer = result.json()
    history = (await client.get(API + "/stock/movements")).json()
    sides = [r for r in history if r["document_id"] == transfer["id"]]
    body = dict(
        base_document_id=transfer["id"],
        reason="Фактически перенесли одну упаковку",
        lines=[
            dict(
                base_line_id=r["line_id"],
                lot_id=lot,
                zone=r["zone"],
                base_movement_id=r["id"],
                delta=1 if r["delta"] < 0 else -1,
            )
            for r in sides
        ],
    )
    doc = (await client.post(API + "/stock/corrections", json=body)).json()
    url = f"{API}/stock/documents/{doc['id']}/post"
    async with asyncio.timeout(10):
        results = await asyncio.gather(
            *(client.post(url, json={"revision": doc["revision"]}) for _ in range(2))
        )
    assert results[0].json() == results[1].json() and results[0].status_code == 200, (
        results[0].text
    )
    assert await balance(client) == (3, 2)
    body["lines"] = body["lines"][:1]
    doc = (await client.post(API + "/stock/corrections", json=body)).json()
    assert (
        await client.post(
            f"{API}/stock/documents/{doc['id']}/post", json={"revision": 1}
        )
    ).status_code == 409


async def test_correction_migration_preserves_data(schema_engine, upgrade):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "0901b808d8a2")
        for sql in (
            "INSERT INTO users(id,name,login,role,is_active,password_hash) VALUES(10,'А','a','pharmacist',true,'x')",
            "INSERT INTO suppliers(id,name,inn,archived) VALUES(10,'П','0000000017',false)",
            "INSERT INTO documents(id,kind,status,revision,supplier_id,invoice_number,invoice_date,created_by) VALUES(10,'receipt','posted',3,10,'old','2026-01-01',10)",
            "INSERT INTO document_lines(id,document_id,number,source_name,manufacturer,declared,unit_price) VALUES(10,10,1,'Т','М',2,100)",
        ):
            await conn.execute(text(sql))
        await conn.run_sync(upgrade, "head")
        assert (
            await conn.execute(
                text("SELECT declared,lot_id,base_line_id FROM document_lines")
            )
        ).one() == (2, None, None)


async def test_cumulative_omitted_unit_and_outgoing_limit(client, catalog_ids):
    receipt = await plain_receipt(client, catalog_ids)
    [movement] = (await client.get(API + "/stock/movements")).json()
    added = await correction(client, receipt, movement, 2, base_movement_id=None)
    assert added.status_code == 200
    assert (await correction(client, receipt, movement, -4)).status_code == 200
    assert await balance(client) == (1, 1)
    assert (await correction(client, receipt, movement, -2)).status_code == 409
    lot = movement["lot_id"]
    _, disposal = await manual(client, "write-offs", lot, 1)
    outgoing = (await client.get(API + "/stock/movements")).json()[-1]
    assert (await correction(client, disposal.json(), outgoing, 2)).status_code == 409
    assert (await correction(client, disposal.json(), outgoing, 1)).status_code == 200
    assert await balance(client) == (1, 1)


async def test_correction_rejects_foreign_lot_zero_and_price_only(client, catalog_ids):
    from tests.integration.report_examples import additional_receipt

    receipt = await plain_receipt(client, catalog_ids)
    second = await additional_receipt(client, "other")
    movement = (await client.get(API + "/stock/movements")).json()[0]
    assert (
        await correction(
            client, receipt, movement, -1, lot_id=second["lines"][0]["lots"][0]["id"]
        )
    ).status_code == 409
    body = dict(
        base_document_id=receipt["id"],
        reason="Проверка",
        lines=[
            dict(
                base_line_id=movement["line_id"],
                lot_id=movement["lot_id"],
                zone="main",
                base_movement_id=movement["id"],
                delta=0,
            )
        ],
    )
    assert (await client.post(API + "/stock/corrections", json=body)).status_code == 422
    body["lines"][0].update(delta=1, unit_price="2.0000")
    assert (await client.post(API + "/stock/corrections", json=body)).status_code == 422
    assert await balance(client) == (6, 6)


async def test_missing_marked_unit_stays_unconfirmed_and_sold_cannot_be_removed(
    client, marked_catalog, headers, simulator, evotor
):
    from tests.integration.test_stock_operations import cash, marked_receipt

    receipt, codes = await marked_receipt(client, headers, "corrected", 2, "c", True)
    moves = (await client.get(API + "/stock/movements")).json()
    extra = codes[0][:-2] + "99"
    result = await correction(
        client, receipt, moves[0], 1, base_movement_id=None, sgtin=extra
    )
    assert result.status_code == 200, result.text
    assert await balance(client) == (3, 2)
    assert (
        await correction(
            client, receipt, moves[0], 1, base_movement_id=None, sgtin=extra
        )
    ).status_code == 409
    # Later corrections still refer to the original receipt, including an omitted code.
    assert (
        await correction(
            client, receipt, moves[0], -1, base_movement_id=None, sgtin=extra
        )
    ).status_code == 200
    assert (
        await correction(
            client, receipt, moves[0], -1, base_movement_id=None, sgtin=extra
        )
    ).status_code == 409
    assert (
        await correction(
            client, receipt, moves[0], 1, base_movement_id=None, sgtin=extra
        )
    ).status_code == 200
    await client.post(
        API + "/product-codes",
        json=dict(source="cash", code="cash", product_id=marked_catalog),
    )
    assert (await cash(client, evotor, "sold-before-correction", codes=[codes[0]]))[
        "status"
    ] == "posted"
    assert (
        await correction(client, receipt, moves[0], -1, sgtin=codes[0])
    ).status_code == 409
    assert await balance(client) == (2, 1)


async def test_different_corrections_compete_and_failure_rolls_back(
    client, catalog_ids, monkeypatch
):
    from app.stock.repository import StockRepository

    receipt = await plain_receipt(client, catalog_ids)
    [movement] = (await client.get(API + "/stock/movements")).json()
    docs = [
        await correction(client, receipt, movement, -2, post=False) for _ in range(2)
    ]

    async def perform(doc):
        return await client.post(
            f"{API}/stock/documents/{doc['id']}/post", json={"revision": 1}
        )

    original = StockRepository.record_movements

    async def fail(self, entries):
        await original(self, entries)
        raise RuntimeError("after correction")

    with monkeypatch.context() as m:
        m.setattr(StockRepository, "record_movements", fail)
        with pytest.raises(RuntimeError, match="after correction"):
            await perform(docs[0])
    assert await balance(client) == (3, 3)
    results = await asyncio.gather(*(perform(d) for d in docs))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert await balance(client) == (1, 1)
