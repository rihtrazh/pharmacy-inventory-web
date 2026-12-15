import asyncio
import json
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.documents.models import Document, DocumentLine, LineCode
from app.marking import transport
from app.marking.models import MdlpMessage
from app.marking.repository import MarkingRepository
from app.stock.models import MarkedPack, StockMovement
from simulators.mdlp import decide
from tests.integration.marked_examples import (
    CODES,
    NOTIFICATION,
    URL,
    XML,
    get_draft,
    physical_line,
    post,
    save,
)
from tests.integration.receipt_examples import API, INVOICES, login

CALLBACK = f"{API}/integrations/mdlp/receipts"


@pytest.fixture
async def test_session_factory(schema_engine, upgrade):
    # Independent connections and real commits so callbacks can race with the sending HTTP request.
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "head")
    return async_sessionmaker(schema_engine, expire_on_commit=False)


async def receive_goods(client, headers, number="Д-08", *, fresh_codes=False):
    content = XML.replace("Д-08".encode(), number.encode())
    notice = NOTIFICATION | {"external_id": "601-" + number, "invoice_number": number}
    if fresh_codes:
        content = content.replace(b"a0000000000", b"b0000000000")
        notice = notice | {"sgtins": [s.replace("a", "b") for s in notice["sgtins"]]}
    draft = await get_draft(client, content)
    response = await client.post(URL, headers=headers, json=notice)
    assert response.status_code == 200
    data = physical_line(draft["lines"][0])
    if fresh_codes:
        data = json.loads(json.dumps(data).replace("a0000000000", "b0000000000"))
    checked = await save(client, draft, data)
    result = await post(client, checked.json())
    assert result.status_code == 200, result.text
    return draft["id"]


async def balance(client, product):
    [row] = (await client.get(f"{API}/stock/balances?product_id={product}")).json()
    return row["on_hand"], row["available"]


async def send(client, doc_id):
    return await client.post(f"{API}/receipts/{doc_id}/send-701")


async def test_duplicate_701_unlocks_only_accepted_packs(
    client, marked_catalog, headers, simulator, test_session_factory
):
    doc_id = await receive_goods(client, headers)
    other = await receive_goods(client, headers, "Д-09", fresh_codes=True)
    await send(client, other)
    assert await balance(client, marked_catalog) == (18, 0)
    assert (await client.get(f"{API}/documents/{doc_id}")).json()["exchange"][
        "status"
    ] == "ready"
    a, b = await asyncio.gather(send(client, doc_id), send(client, doc_id))
    assert a.json() == b.json() and a.json()["status"] == "waiting"
    key = a.json()["attempt_key"]
    remote = (await simulator.get("/701/" + key)).json()
    assert remote["sgtins"] == CODES[:9] and remote["receipt_id"] == doc_id
    receipt = decide(UUID(key), "confirmed", None).model_dump(mode="json")
    assert (await client.post(CALLBACK, json=receipt)).status_code == 401
    answers = await asyncio.gather(
        *(client.post(CALLBACK, headers=headers, json=receipt) for _ in range(2))
    )
    assert (
        answers[0].json() == answers[1].json()
        and answers[0].json()["status"] == "confirmed"
    )
    assert (await send(client, doc_id)).json() == answers[0].json()
    assert await balance(client, marked_catalog) == (18, 9)
    assert (await client.get(f"{API}/documents/{other}")).json()["exchange"][
        "status"
    ] == "waiting"
    async with test_session_factory() as session:
        assert (
            await session.scalar(select(func.count()).select_from(StockMovement)) == 18
        )
        assert (
            await session.scalar(
                select(func.count())
                .select_from(MdlpMessage)
                .where(MdlpMessage.kind == 701)
            )
            == 2
        )
        assert (
            sorted(
                await session.scalars(
                    select(LineCode.sgtin).where(LineCode.confirmation_id.is_not(None))
                )
            )
            == CODES[:9]
        )


async def test_timeout_checks_same_key_and_final_state_wins(
    client, marked_catalog, headers, simulator, monkeypatch
):
    doc_id = await receive_goods(client, headers)
    original = transport.deliver

    async def lost(payload, *, retry):
        await original(payload, retry=retry)
        raise httpx.ReadTimeout("simulated lost response")

    monkeypatch.setattr(transport, "deliver", lost)
    first = (await send(client, doc_id)).json()
    assert first["status"] == "ready" and first["diagnostic"]
    key = UUID(first["attempt_key"])

    async def delayed(payload, *, retry):
        assert retry and payload.attempt_key == key
        await original(payload, retry=retry)
        response = await client.post(
            CALLBACK,
            headers=headers,
            json=decide(key, "confirmed", None).model_dump(mode="json"),
        )
        assert response.status_code == 200

    monkeypatch.setattr(transport, "deliver", delayed)
    second = (await send(client, doc_id)).json()
    assert second["attempt_key"] == str(key) and second["status"] == "confirmed"
    assert await balance(client, marked_catalog) == (9, 9)


async def test_rejected_conflicting_stale_and_retried(
    client, marked_catalog, headers, simulator
):
    doc_id = await receive_goods(client, headers)
    await login(client, "manager", "test-key")
    assert (await send(client, doc_id)).status_code == 403
    await login(client, "pharm", "pharm-pass")
    key = UUID((await send(client, doc_id)).json()["attempt_key"])
    bad = decide(key, "rejected", "Сбой проверки").model_dump(mode="json")
    for invalid in ({"reason": None}, {"answered_at": "2026-12-07T10:00:00"}):
        assert (
            await client.post(CALLBACK, headers=headers, json=bad | invalid)
        ).status_code == 422
    for patch in (
        {"attempt_key": str(uuid4())},
        {"sgtins": CODES},
        {"items": [{"sgtin": CODES[0], "result": "confirmed"}]},
    ):
        assert (
            await client.post(CALLBACK, headers=headers, json=bad | patch)
        ).status_code == 409
    assert (await client.get(f"{API}/documents/{doc_id}")).json()["exchange"][
        "diagnostic"
    ]
    rejected = (await client.post(CALLBACK, headers=headers, json=bad)).json()
    assert rejected["status"] == "rejected"
    assert await balance(client, marked_catalog) == (9, 0)
    retry = (await send(client, doc_id)).json()
    assert retry["attempt_key"] != str(key)
    assert (await client.post(CALLBACK, headers=headers, json=bad)).json()[
        "status"
    ] == "rejected"
    assert (
        await client.post(
            CALLBACK,
            headers=headers,
            json=bad | {"result": "confirmed", "reason": None},
        )
    ).status_code == 409
    assert (await client.post(CALLBACK, headers=headers, json=bad)).json() == rejected
    assert await balance(client, marked_catalog) == (9, 0)
    positive = decide(UUID(retry["attempt_key"]), "confirmed", None).model_dump(
        mode="json"
    )
    assert (await client.post(CALLBACK, headers=headers, json=positive)).json()[
        "status"
    ] == "confirmed"
    assert await balance(client, marked_catalog) == (9, 9)


async def test_mixed_stock_through_701(client, marked_catalog, headers, simulator):
    from xml.etree import ElementTree as ET

    tree = ET.fromstring(XML)
    tree.find(".//ДокументМДЛП").text = "2"
    position = tree.find(".//ТоварнаяПозиция")
    position.find("Количество").text = "1"
    codes = position.find("СписокКиз")
    codes[:] = [codes[0]]
    plain = ET.fromstring((INVOICES / "plain.xml").read_bytes()).find(
        ".//ТоварнаяПозиция"
    )
    plain.find("Количество").text = "1"
    tree.find("ТоварныеПозиции").append(plain)
    doc = await get_draft(client, ET.tostring(tree, encoding="utf-8"))
    marked, other = doc["lines"]
    decision = physical_line(marked)
    decision.update(
        presented=1,
        accepted=1,
        reason=None,
        scans=decision["scans"][:1],
        lots=[decision["lots"][0] | {"accepted": 1}],
    )
    checked = (
        await save(
            client,
            doc,
            decision,
            {"line_id": other["id"], "presented": 1, "accepted": 1},
        )
    ).json()
    assert (await post(client, checked)).status_code == 409
    await client.post(URL, headers=headers, json=NOTIFICATION | {"sgtins": CODES[:1]})
    assert (await post(client, checked)).status_code == 200
    balances = (await client.get(f"{API}/stock/balances")).json()
    assert (
        sum(p["on_hand"] for p in balances),
        sum(p["available"] for p in balances),
    ) == (2, 1)
    assert (
        await client.get(f"{API}/documents?base_document_id={doc['id']}")
    ).json() == []
    sent = (await send(client, doc["id"])).json()
    answer = decide(UUID(sent["attempt_key"]), "confirmed", None)
    assert (
        await client.post(
            CALLBACK, headers=headers, json=answer.model_dump(mode="json")
        )
    ).status_code == 200
    balances = (await client.get(f"{API}/stock/balances")).json()
    assert (
        sum(p["on_hand"] for p in balances)
        == sum(p["available"] for p in balances)
        == 2
    )


async def test_new_receipt_of_depleted_codes_requires_own_confirmation(
    client, marked_catalog, headers, simulator, test_session_factory, monkeypatch
):
    original_id = await receive_goods(client, headers)
    key = UUID((await send(client, original_id)).json()["attempt_key"])
    first_answer = decide(key, "confirmed", None).model_dump(mode="json")
    assert (
        await client.post(CALLBACK, headers=headers, json=first_answer)
    ).status_code == 200
    assert await balance(client, marked_catalog) == (9, 9)

    # Fixture for an earlier disposition until the outgoing document API is available.
    async with test_session_factory.begin() as session:
        receipt = await session.get(Document, original_id)
        outgoing = Document(
            kind="sale",
            status="posted",
            supplier_id=receipt.supplier_id,
            invoice_number="SALE-1",
            invoice_date=receipt.invoice_date,
            created_by=receipt.created_by,
            posted_by=receipt.posted_by,
            posted_at=receipt.posted_at,
        )
        line = DocumentLine(
            number=1,
            source_name="Д-08",
            manufacturer="Завод",
            product_id=marked_catalog,
            declared=9,
            unit_price=100,
        )
        outgoing.lines = [line]
        session.add(outgoing)
        await session.flush()
        incoming = list(await session.scalars(select(StockMovement)))
        session.add_all(
            [
                StockMovement(
                    line_id=line.id,
                    lot_id=m.lot_id,
                    pack_id=m.pack_id,
                    zone=m.zone,
                    delta=-1,
                )
                for m in incoming
            ]
        )
    assert await balance(client, marked_catalog) == (0, 0)
    second_id = await receive_goods(client, headers, "Д-09")
    assert (
        await client.post(CALLBACK, headers=headers, json=first_answer)
    ).status_code == 200
    assert await balance(client, marked_catalog) == (9, 0)
    second_key = UUID((await send(client, second_id)).json()["attempt_key"])
    second_answer = decide(second_key, "confirmed", None).model_dump(mode="json")

    record_answer = MarkingRepository.record_answer

    async def fail_after_links(*args):
        await record_answer(*args)
        raise RuntimeError("controlled failure after confirmation")

    with monkeypatch.context() as m:
        m.setattr(MarkingRepository, "record_answer", fail_after_links)
        with pytest.raises(RuntimeError, match="controlled failure"):
            await client.post(CALLBACK, headers=headers, json=second_answer)
    assert (await client.get(f"{API}/documents/{second_id}")).json()["exchange"][
        "status"
    ] == "waiting"
    assert await balance(client, marked_catalog) == (9, 0)
    assert (
        await client.post(CALLBACK, headers=headers, json=second_answer)
    ).status_code == 200
    assert await balance(client, marked_catalog) == (9, 9)
    async with test_session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(MarkedPack)) == 9


async def test_upgrade_preserves_existing_601_and_received_pack(schema_engine, upgrade):
    from sqlalchemy.exc import IntegrityError

    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "71c3ef4fc8e9")
        for statement in (
            "INSERT INTO users (id,name,login,role,is_active,password_hash) VALUES (10,'Анна','test','pharmacist',true,'test')",
            "INSERT INTO suppliers (id,name,inn,archived) VALUES (1,'Поставщик','0000000017',false)",
            """INSERT INTO documents (id,kind,status,revision,supplier_id,invoice_number,invoice_date,created_by)
                VALUES (3,'receipt','posted',2,1,'Д-08','2026-12-06',10)""",
            """INSERT INTO document_lines (id,document_id,number,source_name,manufacturer,declared,presented,unit_price)
                VALUES (4,3,1,'Пример','Завод',1,1,100)""",
            "INSERT INTO receipt_lots (id,receipt_line_id,accepted) VALUES (5,4,1)",
            """INSERT INTO line_codes (id,line_id,raw,sgtin,result,lot_id)
                VALUES (6,4,'scan','04601234567893a000000000001','accepted',5)""",
            """INSERT INTO mdlp_messages (id,external_id,receipt_id,sender_place,recipient_place,invoice_number,invoice_date,sgtins)
                VALUES (7,'original',3,'sender','point','Д-08','2026-12-06','["04601234567893a000000000001"]')""",
            """INSERT INTO marked_packs (id,sgtin,first_lot_id) SELECT 8,sgtin,lot_id FROM line_codes WHERE id=6""",
            "INSERT INTO stock_movements (line_id,lot_id,zone,pack_id,delta) VALUES (4,5,'main',8,1)",
        ):
            await conn.exec_driver_sql(statement)
        await conn.run_sync(upgrade, "head")
        row = (
            await conn.exec_driver_sql(
                "SELECT kind, receipt_id, sgtins, status FROM mdlp_messages WHERE external_id='original'"
            )
        ).one()
        assert row == (601, 3, CODES[:1], None)
        assert (
            await conn.exec_driver_sql(
                "SELECT lot_id, confirmation_id FROM line_codes WHERE id=6"
            )
        ).one() == (5, None)
        assert (
            await conn.exec_driver_sql(
                "SELECT lot_id, pack_id, delta FROM stock_movements"
            )
        ).one() == (5, 8, 1)
        attempt_sql = """INSERT INTO mdlp_messages (kind,external_id,notification_id,status,receipt_id,sender_place,recipient_place,invoice_number,invoice_date,sgtins)
                       SELECT 701,$1,id,'ready',receipt_id,recipient_place,sender_place,invoice_number,invoice_date,sgtins FROM mdlp_messages WHERE id=7"""
        await conn.exec_driver_sql(attempt_sql, ("original",))
        with pytest.raises(IntegrityError, match="uq_mdlp_active_attempt"):
            async with conn.begin_nested():
                await conn.exec_driver_sql(attempt_sql, ("second",))
