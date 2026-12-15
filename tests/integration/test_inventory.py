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


async def inventory(client):
    response = await client.post(API + "/inventories", json={"zone": "main"})
    assert response.status_code == 200, response.text
    return response.json()


async def counted(client, doc, line_id, quantity, reason=None, codes=None):
    url = f"{API}/inventories/{doc['id']}/lines/{line_id}"
    started = await client.post(url + "/start", json={"revision": doc["revision"]})
    assert started.status_code == 200, started.text
    result = await client.put(
        url + "/count",
        json={
            "revision": started.json()["revision"],
            "quantity": quantity,
            "reason": reason,
            "codes": codes or [],
        },
    )
    assert result.status_code == 200, result.text
    return result.json()


async def close(client, doc):
    return await client.post(
        f"{API}/inventories/{doc['id']}/close", json={"revision": doc["revision"]}
    )


async def test_round_trip_requires_recount_of_one_line(client, catalog_ids):
    from tests.integration.report_examples import additional_receipt

    receipt = await plain_receipt(client, catalog_ids)
    await additional_receipt(client, "neighbor")
    lot = receipt["lines"][0]["lots"][0]["id"]
    doc = await inventory(client)
    doc = await counted(client, doc, doc["lines"][0]["id"], 3)
    doc = await counted(client, doc, doc["lines"][1]["id"], 3)
    neighbor = doc["lines"][1]
    await manual(client, "transfers", lot, 1, to_zone="quarantine")
    await manual(client, "transfers", lot, 1, from_zone="quarantine", to_zone="main")
    result = await close(client, doc)
    assert result.status_code == 409 and result.json()["field"] == str(
        doc["lines"][0]["id"]
    )
    assert (await client.get(f"{API}/documents/{doc['id']}")).json() == doc
    doc = await counted(client, doc, doc["lines"][0]["id"], 3)
    done = await close(client, doc)
    assert done.status_code == 200, done.text
    assert done.json()["operation"]["correction_id"] is None
    assert done.json()["lines"][1] == neighbor
    assert await balance(client) == (6, 6)


async def test_inventory_correction_and_two_simultaneous_closes(client, catalog_ids):
    await plain_receipt(client, catalog_ids)
    first, second = await inventory(client), await inventory(client)
    first = await counted(
        client, first, first["lines"][0]["id"], 2, "Одна упаковка ошибочно учтена"
    )
    second = await counted(client, second, second["lines"][0]["id"], 3)
    async with asyncio.timeout(10):
        a, b = await asyncio.gather(close(client, first), close(client, first))
    assert a.status_code == 200 and a.json() == b.json(), a.text
    assert a.json()["operation"]["correction_id"] is not None
    assert await balance(client) == (2, 2)
    assert (await close(client, second)).status_code == 409
    correction = (
        await client.get(f"{API}/documents/{a.json()['operation']['correction_id']}")
    ).json()
    assert correction["base_document_id"] == first["id"]
    assert correction["lines"][0]["base_line_id"] == first["lines"][0]["id"]


async def test_inventory_missing_fact_explicit_zero_and_failed_adjustment(
    client, catalog_ids, monkeypatch
):
    await plain_receipt(client, catalog_ids)
    doc = await inventory(client)
    assert (await close(client, doc)).status_code == 409
    line = doc["lines"][0]["id"]
    doc = await counted(client, doc, line, None)
    assert (await close(client, doc)).status_code == 409
    doc = await counted(client, doc, line, 0, "Все три упаковки отсутствуют")
    from app.stock.repository import StockRepository

    original = StockRepository.record_movements

    async def fail(self, entries):
        await original(self, entries)
        raise RuntimeError("after inventory adjustment")

    with monkeypatch.context() as m:
        m.setattr(StockRepository, "record_movements", fail)
        with pytest.raises(RuntimeError, match="after inventory"):
            await close(client, doc)
    assert await balance(client) == (3, 3)
    assert (await client.get(f"{API}/documents/{doc['id']}")).json() == doc
    assert (await close(client, doc)).status_code == 200
    assert await balance(client) == (0, 0)


async def test_inventory_migration_preserves_existing_lines(schema_engine, upgrade):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "f3aec3610f59")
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
                text(
                    "SELECT declared,expected_quantity,actual_quantity,count_started_at FROM document_lines"
                )
            )
        ).one() == (2, None, None, None)

        from sqlalchemy.exc import IntegrityError

        for assignment in ("actual_quantity=-1", "expected_quantity=1"):
            with pytest.raises(IntegrityError):
                async with conn.begin_nested():
                    await conn.execute(
                        text(f"UPDATE document_lines SET {assignment} WHERE id=10")
                    )


async def test_last_unit_new_lot_and_untouched_neighbor(client, catalog_ids):
    from tests.integration.report_examples import additional_receipt

    first = await plain_receipt(client, catalog_ids)
    second = await additional_receipt(client, "neighbor")
    lot = first["lines"][0]["lots"][0]["id"]
    doc = await inventory(client)
    first_line, second_line = doc["lines"]
    doc = await counted(client, doc, first_line["id"], 3)
    doc = await counted(client, doc, second_line["id"], 3)
    neighbor = doc["lines"][1]
    _, result = await manual(client, "write-offs", lot, 3)
    assert result.status_code == 200
    assert (await close(client, doc)).json()["field"] == str(first_line["id"])
    url = f"{API}/inventories/{doc['id']}/lines/{first_line['id']}"
    started = (
        await client.post(url + "/start", json={"revision": doc["revision"]})
    ).json()
    assert started["lines"][0]["actual_quantity"] is None
    assert started["lines"][0]["expected_quantity"] == 0
    assert started["lines"][1] == neighbor
    assert (
        await client.put(
            url + "/count", json={"revision": doc["revision"], "quantity": 0}
        )
    ).status_code == 409
    doc = (
        await client.put(
            url + "/count", json={"revision": started["revision"], "quantity": 0}
        )
    ).json()
    third = await additional_receipt(client, "new")
    new_lot = third["lines"][0]["lots"][0]["id"]
    failed = await close(client, doc)
    assert failed.status_code == 409 and str(new_lot) in failed.json()["message"]
    added = await client.post(
        f"{API}/inventories/{doc['id']}/lines",
        json={"revision": doc["revision"], "lot_id": new_lot},
    )
    assert added.status_code == 200
    doc = added.json()
    doc = await counted(client, doc, doc["lines"][-1]["id"], 3)
    assert (await close(client, doc)).status_code == 200
    assert doc["lines"][1] == neighbor
    assert second["id"] != third["id"]


async def test_unknown_lot_identification_and_permissions(client, catalog_ids):
    from tests.integration.receipt_examples import login

    await login(client, "pharm", "pharm-pass")
    doc = await inventory(client)
    added = await client.post(
        f"{API}/inventories/{doc['id']}/lines",
        json={
            "revision": doc["revision"],
            "product_id": catalog_ids["product_id"],
            "reason": "Найден товар без документа",
        },
    )
    doc = added.json()
    line = doc["lines"][0]["id"]
    url = f"{API}/inventories/{doc['id']}/lines/{line}"
    assert (
        await client.post(url + "/start", json={"revision": doc["revision"]})
    ).status_code == 409
    assert (await close(client, doc)).status_code == 409
    receipt = await plain_receipt(client, catalog_ids)
    identified = await client.put(
        url,
        json={
            "revision": doc["revision"],
            "lot_id": receipt["lines"][0]["lots"][0]["id"],
            "reason": "Проверено поступление",
        },
    )
    assert identified.status_code == 200, identified.text
    doc = await counted(client, identified.json(), line, 3)
    await login(client, "manager", "test-key")
    assert (await close(client, doc)).status_code == 403
    await login(client, "pharm", "pharm-pass")
    assert (await close(client, doc)).status_code == 200


async def test_marked_sets_duplicates_and_unknown_code_rollback(
    client, marked_catalog, headers, simulator
):
    from tests.integration.test_stock_operations import marked_receipt

    receipt, codes = await marked_receipt(
        client, headers, "inventory-marked", 3, "i", True
    )
    lot = receipt["lines"][0]["lots"][0]["id"]
    # C was previously written off by mistake; it has a documented origin in this lot.
    assert (await manual(client, "write-offs", lot, 1, [codes[2]]))[
        1
    ].status_code == 200
    doc = await inventory(client)
    line = doc["lines"][0]["id"]
    unknown = codes[0][:-2] + "99"
    doc = await counted(
        client, doc, line, 2, "Выявлена замена пачки", [codes[0], unknown]
    )
    assert doc["lines"][0]["count_missing_sgtins"] == [codes[1]]
    assert doc["lines"][0]["count_extra_sgtins"] == [unknown]
    assert (await close(client, doc)).status_code == 409
    assert (await client.get(f"{API}/documents/{doc['id']}")).json() == doc
    assert await balance(client) == (2, 2)
    url = f"{API}/inventories/{doc['id']}/lines/{line}/count"
    assert (
        await client.put(
            url,
            json={
                "revision": doc["revision"],
                "quantity": 2,
                "codes": [codes[0], codes[0]],
            },
        )
    ).status_code == 409
    corrected = await client.put(
        url,
        json={
            "revision": doc["revision"],
            "quantity": 2,
            "codes": [codes[0], codes[2]],
            "reason": "Проверена партия: Б отсутствует, В ошибочно списана",
        },
    )
    assert corrected.status_code == 200
    result = await close(client, corrected.json())
    assert result.status_code == 200, result.text
    assert await balance(client) == (2, 2)
    history = (await client.get(API + "/stock/movements")).json()
    adjustment = [
        r
        for r in history
        if r["document_id"] == result.json()["operation"]["correction_id"]
    ]
    assert [(r["sgtin"], r["delta"]) for r in adjustment] == [
        (codes[1], -1),
        (codes[2], 1),
    ]


async def test_old_lot_cannot_restore_pack_after_new_arrival(
    client, marked_catalog, headers, simulator
):
    from tests.integration.test_stock_operations import marked_receipt

    original, codes = await marked_receipt(
        client, headers, "original-lot", 1, "z", True
    )
    old_lot = original["lines"][0]["lots"][0]["id"]
    await manual(client, "write-offs", old_lot, 1, codes)
    new, _ = await marked_receipt(client, headers, "new-lot", 1, "z", False)
    await manual(client, "write-offs", new["lines"][0]["lots"][0]["id"], 1, codes)
    doc = await inventory(client)
    added = await client.post(
        f"{API}/inventories/{doc['id']}/lines",
        json={"revision": doc["revision"], "lot_id": old_lot},
    )
    doc = added.json()
    doc = await counted(client, doc, doc["lines"][0]["id"], 1, "Найдена пачка", codes)
    assert (await close(client, doc)).status_code == 409
    assert await balance(client) == (0, 0)
    assert (await client.get(f"{API}/documents/{doc['id']}")).json() == doc
