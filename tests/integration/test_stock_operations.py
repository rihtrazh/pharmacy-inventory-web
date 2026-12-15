import asyncio
from uuid import UUID
from xml.etree import ElementTree as ET

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.documents.models import Document
from app.stock.models import StockMovement
from simulators.mdlp import decide
from tests.integration.marked_examples import (
    NOTIFICATION,
    URL,
    XML,
    get_draft,
    post,
    save,
)
from tests.integration.receipt_examples import (
    API,
    INVOICES,
    check_payload,
    login,
    upload,
)


@pytest.fixture
async def test_session_factory(schema_engine, upgrade):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "head")
    return async_sessionmaker(schema_engine, expire_on_commit=False)


async def cash(client, evotor, key, quantity=1, codes=None, sale=None, lines=None):
    data = dict(
        id=key,
        type="PAYBACK" if sale else "SELL",
        occurred_at="2026-12-07T12:00:00+03:00",
        lines=lines
        or [dict(product_code="cash", quantity=quantity, sgtins=codes or [])],
    )
    if sale:
        data["sale_id"] = sale
    response = await client.post(
        API + "/integrations/evotor/checks", headers=evotor, json=data
    )
    assert response.status_code == 200, response.text
    return response.json()


async def manual(client, kind, lot, quantity=1, codes=None, **extra):
    data = (
        dict(
            from_zone="main",
            reason="Проверка",
            lines=[dict(lot_id=lot, quantity=quantity, sgtins=codes or [])],
        )
        | extra
    )
    response = await client.post(API + "/stock/" + kind, json=data)
    assert response.status_code == 200, response.text
    doc = response.json()
    result = await client.post(
        f"{API}/stock/documents/{doc['id']}/post", json={"revision": doc["revision"]}
    )
    return doc, result


async def plain_receipt(client, catalog_ids):
    await login(client, "pharm", "pharm-pass")
    await client.post(API + "/product-codes", json=catalog_ids)
    await client.post(
        API + "/product-codes",
        json={
            "source": "cash",
            "code": "cash",
            "product_id": catalog_ids["product_id"],
        },
    )
    imported = (await upload(client)).json()
    draft = (await client.get(f"{API}/documents/{imported['id']}")).json()
    checked = (
        await client.put(
            f"{API}/receipts/{draft['id']}/checks", json=check_payload(draft)
        )
    ).json()
    result = await post(client, checked)
    assert result.status_code == 200, result.text
    return (await client.get(f"{API}/documents/{draft['id']}")).json()


async def balance(client):
    rows = (await client.get(API + "/stock/balances")).json()
    return sum(r["on_hand"] for r in rows), sum(r["available"] for r in rows)


async def test_short_second_line_keeps_event_without_sale(
    client, catalog_ids, evotor, test_session_factory
):
    await plain_receipt(client, catalog_ids)
    event = await cash(
        client,
        evotor,
        "short",
        lines=[
            dict(product_code="cash", quantity=2),
            dict(product_code="cash", quantity=2),
        ],
    )
    assert (
        event["status"] == "review"
        and event["problem_line"] == 2
        and event["document_id"] is None
    )
    assert await balance(client) == (3, 3)
    async with test_session_factory() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(Document)
                .where(Document.kind == "sale")
            )
            == 0
        )
    sale = await cash(client, evotor, "good", 3)
    assert sale["status"] == "posted"
    assert await cash(client, evotor, "good", 3) == sale
    assert await balance(client) == (0, 0)


async def test_two_checks_compete_for_last_pack(client, catalog_ids, evotor):
    await plain_receipt(client, catalog_ids)
    await cash(client, evotor, "first", 2)
    a, b = await asyncio.gather(cash(client, evotor, "a"), cash(client, evotor, "b"))
    assert sorted([a["status"], b["status"]]) == ["posted", "review"]
    assert await balance(client) == (0, 0)


async def test_early_return_partial_and_manual_disposals(client, catalog_ids, evotor):
    receipt = await plain_receipt(client, catalog_ids)
    lot = receipt["lines"][0]["lots"][0]["id"]
    early = await cash(client, evotor, "early", sale="sale")
    assert early["status"] == "review"
    sale = await cash(client, evotor, "sale", 2)
    assert sale["status"] == "posted"
    returned = (await client.post(f"{API}/cash-events/{early['id']}/retry")).json()
    assert returned["status"] == "posted"
    assert await balance(client) == (2, 1)
    assert (await cash(client, evotor, "early", sale="sale")) == returned
    assert (await cash(client, evotor, "excess", 2, sale="sale"))["status"] == "review"
    _, result = await manual(
        client, "transfers", lot, from_zone="quarantine", to_zone="main"
    )
    assert result.status_code == 409
    draft, result = await manual(
        client,
        "supplier-returns",
        lot,
        from_zone="quarantine",
        receipt_id=receipt["id"],
    )
    assert result.status_code == 200
    assert await balance(client) == (1, 1)
    assert (
        await client.post(
            f"{API}/stock/documents/{draft['id']}/post",
            json={"revision": draft["revision"]},
        )
    ).json() == result.json()
    printed = (await client.get(f"{API}/documents/{draft['id']}/print")).json()
    assert printed["lines"][0]["unit_price"] == "1.2349"
    _, result = await manual(client, "write-offs", lot)
    assert result.status_code == 200 and await balance(client) == (0, 0)


async def test_transfer_atomicity_revision_and_roles(
    client, catalog_ids, monkeypatch, test_session_factory
):
    receipt = await plain_receipt(client, catalog_ids)
    lot = receipt["lines"][0]["lots"][0]["id"]
    from app.stock.repository import StockRepository

    original = StockRepository.record_movements

    async def broken(self, entries):
        await original(self, entries[:1])
        raise RuntimeError("half transfer")

    with monkeypatch.context() as m:
        m.setattr(StockRepository, "record_movements", broken)
        with pytest.raises(RuntimeError, match="half transfer"):
            await manual(client, "transfers", lot, 2, to_zone="quarantine")
    assert await balance(client) == (3, 3)
    draft, result = await manual(client, "transfers", lot, 2, to_zone="quarantine")
    assert result.status_code == 200 and await balance(client) == (3, 1)
    _, result = await manual(
        client, "transfers", lot, 2, from_zone="quarantine", to_zone="main"
    )
    assert result.status_code == 200 and await balance(client) == (3, 3)
    await login(client, "manager", "test-key")
    assert (
        await client.post(
            f"{API}/stock/documents/{draft['id']}/post", json={"revision": 1}
        )
    ).status_code == 403
    await login(client, "pharm", "pharm-pass")
    assert (
        await client.post(
            f"{API}/stock/documents/{receipt['id']}/post", json={"revision": 1}
        )
    ).status_code == 409
    assert (
        await client.post(
            API + "/stock/transfers",
            json=dict(
                from_zone="main",
                to_zone="main",
                reason="x",
                lines=[dict(lot_id=lot, quantity=1)],
            ),
        )
    ).status_code == 422


async def marked_receipt(
    client, headers, number, count, prefix, confirm, *, invoice_date="2026-12-06"
):
    tree = ET.fromstring(XML)
    tree.find(".//НомерДок").text = number
    from datetime import date

    tree.find(".//ДатаДок").text = date.fromisoformat(invoice_date).strftime("%d.%m.%Y")
    position = tree.find(".//ТоварнаяПозиция")
    position.find("Количество").text = str(count)
    codes = [f"04601234567893{prefix}{i:012d}" for i in range(1, count + 1)]
    container = position.find("СписокКиз")
    container[:] = []
    for code in codes:
        ET.SubElement(container, "ЗначениеКиз").text = code
    draft = await get_draft(client, ET.tostring(tree, encoding="utf-8"))
    await client.post(
        URL,
        headers=headers,
        json=NOTIFICATION
        | dict(
            external_id=number,
            invoice_number=number,
            invoice_date=invoice_date,
            sgtins=codes,
        ),
    )
    checked = (
        await save(
            client,
            draft,
            dict(
                line_id=draft["lines"][0]["id"],
                presented=count,
                accepted=count,
                lots=[dict(number="Д08-А", expiry="2030-12-31", accepted=count)],
                scans=[dict(raw=c, result="accepted") for c in codes],
            ),
        )
    ).json()
    result = await post(client, checked)
    assert result.status_code == 200, result.text
    doc = (await client.get(f"{API}/documents/{draft['id']}")).json()
    if confirm:
        sent = (await client.post(f"{API}/receipts/{doc['id']}/send-701")).json()
        answer = decide(UUID(sent["attempt_key"]), "confirmed", None).model_dump(
            mode="json"
        )
        assert (
            await client.post(
                API + "/integrations/mdlp/receipts", headers=headers, json=answer
            )
        ).status_code == 200
    return doc, codes


async def test_fefo_and_ambiguous_return_resolution(
    client, catalog_ids, evotor, test_session_factory
):
    receipt = await plain_receipt(client, catalog_ids)
    original_lot = receipt["lines"][0]["lots"][0]["id"]
    # A second receipt of the same plain product creates a separate arrival lot.
    raw = (INVOICES / "plain.xml").read_bytes().replace(b">00017<", b">00118<")
    draft_id = (await upload(client, raw)).json()["id"]
    draft = (await client.get(f"{API}/documents/{draft_id}")).json()
    checked = (
        await client.put(f"{API}/receipts/{draft_id}/checks", json=check_payload(draft))
    ).json()
    assert (await post(client, checked)).status_code == 200
    sale = await cash(client, evotor, "two-lots", 5)
    assert sale["status"] == "posted"
    async with test_session_factory() as session:
        from app.documents.models import DocumentLine

        movements = (
            (
                await session.execute(
                    select(StockMovement)
                    .join(DocumentLine, DocumentLine.id == StockMovement.line_id)
                    .where(DocumentLine.document_id == sale["document_id"])
                    .order_by(StockMovement.id)
                )
            )
            .scalars()
            .all()
        )
        assert [(m.lot_id, m.delta) for m in movements] == [
            (original_lot, -3),
            (movements[1].lot_id, -2),
        ]
        source_line = movements[0].line_id
    back = await cash(client, evotor, "ambiguous", sale="two-lots")
    assert back["status"] == "review" and "партию" in back["reason"]
    fixed = (
        await client.post(
            f"{API}/cash-events/{back['id']}/retry",
            json={
                "choices": [
                    dict(
                        line=1,
                        sale_line_id=source_line,
                        lot_id=original_lot,
                        reason="Проверена исходная партия",
                    )
                ]
            },
        )
    ).json()
    assert fixed["status"] == "posted", fixed
    assert await balance(client) == (2, 1)


async def test_cash_failure_after_movements_is_retryable(
    client, catalog_ids, evotor, monkeypatch, test_session_factory
):
    await plain_receipt(client, catalog_ids)
    from app.documents.repository import DocumentRepository

    original = DocumentRepository.finish

    async def broken(self, doc, *args):
        await original(self, doc, *args)
        if doc.kind == "sale":
            raise RuntimeError("after sale write")

    with monkeypatch.context() as m:
        m.setattr(DocumentRepository, "finish", broken)
        with pytest.raises(RuntimeError, match="after sale"):
            await cash(client, evotor, "retry-crash")
    assert await balance(client) == (3, 3)
    assert (await cash(client, evotor, "retry-crash"))["status"] == "posted"
    assert await balance(client) == (2, 2)


async def test_manual_update_and_insufficient_disposal(client, catalog_ids):
    receipt = await plain_receipt(client, catalog_ids)
    lot = receipt["lines"][0]["lots"][0]["id"]
    draft, result = await manual(client, "write-offs", lot, 4)
    assert result.status_code == 409 and await balance(client) == (3, 3)
    url = f"{API}/stock/documents/{draft['id']}"
    data = draft["operation"]
    data["lines"][0]["quantity"] = 2
    changed = await client.put(
        url, json=dict(revision=draft["revision"], operation=data)
    )
    assert changed.status_code == 200, changed.text
    assert (
        await client.put(url, json=dict(revision=draft["revision"], operation=data))
    ).status_code == 409
    assert (
        await client.post(url + "/post", json=dict(revision=changed.json()["revision"]))
    ).status_code == 200
    assert await balance(client) == (1, 1)
    _, result = await manual(
        client, "supplier-returns", lot, 2, receipt_id=receipt["id"]
    )
    assert result.status_code == 409


async def test_upgrade_preserves_posted_document(schema_engine, upgrade):
    from sqlalchemy import text

    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "950339a0da99")
        for sql in (
            "INSERT INTO users(id,name,login,role,is_active,password_hash) VALUES(10,'А','a','pharmacist',true,'x')",
            "INSERT INTO suppliers(id,name,inn,archived) VALUES(10,'П','0000000017',false)",
            "INSERT INTO documents(id,kind,status,revision,supplier_id,invoice_number,invoice_date,created_by) VALUES(10,'receipt','posted',3,10,'old','2026-01-01',10)",
            "INSERT INTO document_lines(id,document_id,number,source_name,manufacturer,declared,unit_price) VALUES(10,10,1,'Т','М',2,100)",
            "INSERT INTO receipt_lots(id,receipt_line_id,accepted) VALUES(10,10,2)",
            "INSERT INTO stock_movements(line_id,lot_id,zone,delta) VALUES(10,10,'main',2)",
        ):
            await conn.execute(text(sql))
        await conn.run_sync(upgrade, "head")
        assert (
            await conn.execute(
                text(
                    "SELECT supplier_id,created_by,revision,operation FROM documents WHERE id=10"
                )
            )
        ).one() == (10, 10, 3, None)
        assert (
            await conn.execute(
                text("SELECT delta,base_movement_id FROM stock_movements")
            )
        ).one() == (2, None)


async def test_fefo_expiry_and_write_off(client, catalog_ids, evotor, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.core import dates
    from tests.integration.receipt_examples import PRODUCT

    product = (
        await client.post(API + "/products", json=PRODUCT | {"tracking": "expiry"})
    ).json()
    await login(client, "pharm", "pharm-pass")
    await client.post(
        API + "/product-codes", json=catalog_ids | {"product_id": product["id"]}
    )
    await client.post(
        API + "/product-codes",
        json=dict(source="cash", code="cash", product_id=product["id"]),
    )
    lots = []
    for number, expiry, count in (
        ("later-expiry", "2031-12-01", 4),
        ("earlier-expiry", "2030-12-01", 3),
    ):
        tree = ET.fromstring((INVOICES / "plain.xml").read_bytes())
        tree.find(".//НомерДок").text = number
        tree.find(".//Количество").text = str(count)
        draft = await get_draft(client, ET.tostring(tree, encoding="utf-8"))
        checked = (
            await save(
                client,
                draft,
                dict(
                    line_id=draft["lines"][0]["id"],
                    presented=count,
                    accepted=count,
                    lots=[dict(expiry=expiry, accepted=count)],
                ),
            )
        ).json()
        assert (await post(client, checked)).status_code == 200
        lots.append(checked["lines"][0]["lots"][0]["id"])
    sale = await cash(client, evotor, "fefo", 5)
    assert sale["status"] == "posted", sale
    printed = (await client.get(f"{API}/documents/{sale['document_id']}/print")).json()
    assert [(r["lot_id"], r["quantity"]) for r in printed["lines"]] == [
        (lots[1], -3),
        (lots[0], -2),
    ]
    monkeypatch.setattr(
        dates,
        "warehouse_now",
        lambda: datetime(2032, 1, 1, tzinfo=ZoneInfo("Europe/Moscow")),
    )
    assert await balance(client) == (2, 0)
    assert (await cash(client, evotor, "expired"))["status"] == "review"
    _, result = await manual(client, "write-offs", lots[0], 2)
    assert result.status_code == 200 and await balance(client) == (0, 0)


async def test_marked_sale_restrictions_and_repeat_arrival(
    client, marked_catalog, headers, simulator, evotor
):
    await client.post(
        API + "/product-codes",
        json=dict(source="cash", code="cash", product_id=marked_catalog),
    )
    doc, codes = await marked_receipt(client, headers, "first-pack", 1, "r", False)
    assert (await cash(client, evotor, "unconfirmed", codes=codes))[
        "status"
    ] == "review"
    sent = (await client.post(f"{API}/receipts/{doc['id']}/send-701")).json()
    answer = decide(UUID(sent["attempt_key"]), "confirmed", None).model_dump(
        mode="json"
    )
    await client.post(API + "/integrations/mdlp/receipts", headers=headers, json=answer)
    duplicate = await cash(
        client,
        evotor,
        "duplicate",
        lines=[dict(product_code="cash", quantity=1, sgtins=codes)] * 2,
    )
    assert duplicate["status"] == "review" and await balance(client) == (1, 1)
    lot = doc["lines"][0]["lots"][0]["id"]
    await manual(client, "transfers", lot, codes=codes, to_zone="quarantine")
    assert (await cash(client, evotor, "quarantined", codes=codes))[
        "status"
    ] == "review"
    await manual(
        client, "transfers", lot, codes=codes, from_zone="quarantine", to_zone="main"
    )
    sale = await cash(client, evotor, "sold", codes=codes)
    assert sale["status"] == "posted"
    second, _ = await marked_receipt(client, headers, "new-arrival", 1, "r", False)
    await client.post(API + "/integrations/mdlp/receipts", headers=headers, json=answer)
    assert await balance(client) == (1, 0)
    assert (await cash(client, evotor, "old-return", codes=codes, sale="sold"))[
        "status"
    ] == "review"
    sent = (await client.post(f"{API}/receipts/{second['id']}/send-701")).json()
    answer = decide(UUID(sent["attempt_key"]), "confirmed", None).model_dump(
        mode="json"
    )
    await client.post(API + "/integrations/mdlp/receipts", headers=headers, json=answer)
    assert await balance(client) == (1, 1)

    assert (await cash(client, evotor, "resold", codes=codes))["status"] == "posted"
    assert (await cash(client, evotor, "stale-sale-return", codes=codes, sale="sold"))[
        "status"
    ] == "review"
    assert (
        await cash(client, evotor, "current-sale-return", codes=codes, sale="resold")
    )["status"] == "posted"


async def test_same_check_returns_same_document(client, catalog_ids, evotor):
    await plain_receipt(client, catalog_ids)
    a, b = await asyncio.gather(
        cash(client, evotor, "same", 2), cash(client, evotor, "same", 2)
    )
    assert a == b and a["status"] == "posted"
    a, b = await asyncio.gather(
        cash(client, evotor, "back-a", 2, sale="same"),
        cash(client, evotor, "back-b", 2, sale="same"),
    )
    assert sorted([a["status"], b["status"]]) == ["posted", "review"]
    assert await balance(client) == (3, 1)
