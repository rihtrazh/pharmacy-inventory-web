import pytest
from sqlalchemy import func, select

from app.documents.repository import DocumentRepository
from app.marking.models import MdlpMessage
from app.stock.models import MarkedPack, StockMovement
from tests.integration.marked_examples import (
    CODES,
    FOREIGN,
    NOTIFICATION,
    URL,
    XML,
    get_draft,
    physical_line,
    post,
    save,
)
from tests.integration.receipt_examples import API, INVOICES, upload


@pytest.mark.parametrize("early", [True, False])
async def test_d08_arrival_order_and_stock(
    client, marked_catalog, headers, early, test_session_factory
):
    if early:
        response = await client.post(URL, headers=headers, json=NOTIFICATION)
        assert response.json()["status"] == "waiting_xml"
    doc = await get_draft(client)
    if not early:
        assert doc["notification"] is None
        response = await client.post(URL, headers=headers, json=NOTIFICATION)
    msg_id = response.json()["id"]
    replay = (
        await client.post(
            URL, headers=headers, json=NOTIFICATION | {"sgtins": CODES[::-1]}
        )
    ).json()
    assert (
        replay["id"] == msg_id
        and replay["receipt_id"] == doc["id"]
        and replay["status"] == "matched"
    )
    checked = (await save(client, doc, physical_line(doc["lines"][0]))).json()
    assert checked["notification"]["missing_sgtins"] == CODES[9:]
    assert checked["notification"]["unexpected_sgtins"] == [FOREIGN]
    result = await post(client, checked)
    assert result.status_code == 200, result.text
    assert (await post(client, checked)).json() == result.json()
    balance = (
        await client.get(f"{API}/stock/balances?product_id={marked_catalog}")
    ).json()[0]
    assert (balance["on_hand"], balance["available"]) == (9, 0)
    [act] = (await client.get(f"{API}/documents?base_document_id={doc['id']}")).json()
    print_data = (await client.get(f"{API}/documents/{act['id']}/print")).json()
    assert print_data["notification"] == checked["notification"]
    assert (await client.get(f"{API}/documents/{doc['id']}/print")).json()[
        "total"
    ] == "900.00"
    async with test_session_factory() as session:
        entries = await session.execute(
            select(
                MarkedPack.sgtin,
                MarkedPack.first_lot_id,
                StockMovement.lot_id,
                StockMovement.delta,
            ).join(StockMovement, StockMovement.pack_id == MarkedPack.id)
        )
        assert sorted(
            (code, delta) for code, first, lot, delta in entries if first == lot
        ) == [(c, 1) for c in CODES[:9]]
        assert await session.scalar(select(func.count()).select_from(MdlpMessage)) == 1


async def test_notification_rights_conflicts_and_wrong_shipment(
    client, marked_catalog, headers
):
    assert (await client.post(URL, json=NOTIFICATION)).status_code == 401
    assert (
        await client.post(URL, headers={"X-MDLP-Key": "cash-source"}, json=NOTIFICATION)
    ).status_code == 403
    for changes in (
        {"sgtins": CODES + [CODES[0]]},
        {"sgtins": ["unreadable"]},
        {"receipt_id": 17},
    ):
        assert (
            await client.post(URL, headers=headers, json=NOTIFICATION | changes)
        ).status_code == 422
    doc = await get_draft(client)
    checked = (await save(client, doc, physical_line(doc["lines"][0]))).json()
    for field, state in (
        ("sender_place", "waiting_xml"),
        ("recipient_place", "wrong_recipient"),
        ("invoice_number", "waiting_xml"),
        ("invoice_date", "waiting_xml"),
    ):
        bad = NOTIFICATION | {
            "external_id": field,
            field: "2026-12-01" if field == "invoice_date" else "другой",
        }
        result = await client.post(URL, headers=headers, json=bad)
        assert result.json()["status"] == state and result.json()["receipt_id"] is None
    assert (await post(client, checked)).json()["code"] == "mdlp_notification_required"
    missing = NOTIFICATION | {"sgtins": CODES[1:]}
    assert (await client.post(URL, headers=headers, json=missing)).json()[
        "status"
    ] == "matched"
    assert (await post(client, checked)).json()["code"] == "mdlp_codes_mismatch"
    assert (
        await client.post(URL, headers=headers, json=NOTIFICATION)
    ).status_code == 409
    ambiguous = (
        await client.post(
            URL, headers=headers, json=NOTIFICATION | {"external_id": "second"}
        )
    ).json()
    assert ambiguous["status"] == "ambiguous" and ambiguous["receipt_id"] is None
    assert (await client.get(f"{API}/documents/{doc['id']}")).json()[
        "notification"
    ] is None
    assert (await post(client, checked)).json()["code"] == "mdlp_conflict"


async def test_atomic_post_and_occupied_pack(
    client, marked_catalog, headers, monkeypatch, test_session_factory
):
    doc = await get_draft(client)
    checked = (await save(client, doc, physical_line(doc["lines"][0]))).json()
    await client.post(URL, headers=headers, json=NOTIFICATION)
    original = DocumentRepository.finish

    async def fail(*args):
        await original(*args)
        raise RuntimeError("controlled failure after movements")

    with monkeypatch.context() as m:
        m.setattr(DocumentRepository, "finish", fail)
        with pytest.raises(RuntimeError, match="controlled failure"):
            await post(client, checked)
    async with test_session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(MarkedPack)) == 0
        assert (
            await session.scalar(select(func.count()).select_from(StockMovement)) == 0
        )
    assert (await post(client, checked)).status_code == 200
    second = await get_draft(
        client, XML.replace("Д-08</НомерДок>".encode(), "Д-09</НомерДок>".encode())
    )
    await client.post(
        URL,
        headers=headers,
        json=NOTIFICATION | {"external_id": "again", "invoice_number": "Д-09"},
    )
    second = (await save(client, second, physical_line(second["lines"][0]))).json()
    assert (await post(client, second)).json()["code"] == "pack_in_stock"
    # Late, conflicting candidate never changes a posted receipt's historical link.
    await client.post(URL, headers=headers, json=NOTIFICATION | {"external_id": "late"})
    doc = (await client.get(f"{API}/documents/{doc['id']}")).json()
    assert doc["notification"]["external_id"] == NOTIFICATION["external_id"]


async def test_unmarked_replacement_removes_notification(
    client, marked_catalog, headers
):
    doc = await get_draft(client)
    await client.post(URL, headers=headers, json=NOTIFICATION)
    from xml.etree import ElementTree as ET

    tree = ET.fromstring(XML)
    header = tree.find("ЗаголовокДокумента")
    header.remove(header.find("ДокументМДЛП"))
    items = tree.find("ТоварныеПозиции")
    items[:] = [
        ET.fromstring((INVOICES / "plain.xml").read_bytes()).find(".//ТоварнаяПозиция")
    ]
    replaced = await upload(
        client,
        ET.tostring(tree, encoding="utf-8"),
        f"/receipts/{doc['id']}/replace-file?revision=1",
    )
    assert replaced.status_code == 200
    assert (await client.get(f"{API}/documents/{doc['id']}")).json()[
        "notification"
    ] is None
    assert (await client.post(URL, headers=headers, json=NOTIFICATION)).json()[
        "status"
    ] == "waiting_xml"


async def test_upgrade_legacy_xml_and_concurrent_601(schema_engine, upgrade):
    import asyncio
    from hashlib import sha256

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.marking.schemas import Notification
    from app.marking.service import receive

    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "890fb12f648a")
        for statement in (
            "UPDATE warehouse_settings SET mdlp_recipient_id='demo-point'",
            "INSERT INTO users (id,name,login,role,is_active,password_hash) VALUES (10,'Анна','test','pharmacist',true,'test')",
            "INSERT INTO suppliers (id,name,inn,archived,mdlp_sender_id) VALUES (1,'Поставщик','0000000017',false,'demo-sender')",
            """INSERT INTO documents (id,kind,status,revision,supplier_id,invoice_number,invoice_date,created_by)
                VALUES (3,'receipt','draft',2,1,'Д-08','2026-12-06',10)""",
            """INSERT INTO document_lines (id,document_id,number,source_name,manufacturer,declared,unit_price,invoice_marking)
                VALUES (4,3,1,'Пример','Завод',10,100,'{"gtin":"04601234567893"}')""",
        ):
            await conn.exec_driver_sql(statement)
        cp1251 = XML.decode().replace("UTF-8", "windows-1251").encode("cp1251")
        for version, raw in enumerate(
            [XML.replace(b"demo-sender", b"old-sender"), cp1251], 1
        ):
            await conn.execute(
                text(
                    "INSERT INTO invoice_files(receipt_id,version,sha256,content,uploaded_by) VALUES(3,:v,:h,:c,10)"
                ),
                {"v": version, "h": sha256(raw).hexdigest(), "c": raw},
            )
        await conn.run_sync(upgrade, "head")
        assert (
            await conn.execute(
                text(
                    "SELECT sender_place,recipient_place,revision FROM documents WHERE id=3"
                )
            )
        ).one() == ("demo-sender", "demo-point", 2)
        assert (
            await conn.scalar(
                text(
                    "SELECT content FROM invoice_files WHERE receipt_id=3 AND version=2"
                )
            )
            == cp1251
        )
    sessions = async_sessionmaker(schema_engine, expire_on_commit=False)
    barrier = asyncio.Barrier(2)

    async def deliver():
        async with sessions() as session:
            await barrier.wait()
            return await receive(session, Notification(**NOTIFICATION))

    async with asyncio.timeout(10):
        first, second = await asyncio.gather(deliver(), deliver())
    assert first == second and first.receipt_id == 3
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(MdlpMessage)) == 1
