from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from app.catalog.models import ProductSeries
from app.core import dates
from app.documents.repository import DocumentRepository
from app.stock.models import ReceiptLot, StockMovement
from tests.integration.receipt_examples import (
    API,
    INVOICES,
    PRODUCT,
    XML,
    login,
    upload,
)

DAY = date(2030, 3, 10)
A = {"number": "00А", "expiry": "2030-03-10"}
B = {"number": "00Б", "expiry": "2030-12-01"}


def set_day(monkeypatch, day):
    monkeypatch.setattr(
        dates,
        "warehouse_now",
        lambda: datetime.combine(day, time(0, 5), ZoneInfo("Europe/Moscow")),
    )


@pytest.fixture
async def series_point(client, catalog_ids, monkeypatch):
    set_day(monkeypatch, DAY)

    async def prepare(tracking):
        product = await client.post(
            f"{API}/products", json=PRODUCT | {"tracking": tracking}
        )
        assert product.status_code == 201
        product_id = product.json()["id"]
        await login(client, "pharm", "pharm-pass")
        assert (
            await client.post(
                f"{API}/product-codes", json=catalog_ids | {"product_id": product_id}
            )
        ).status_code == 200
        return product_id

    return prepare


async def draft(client, xml=XML):
    response = await upload(client, xml)
    assert response.status_code == 200
    return (await client.get(f"{API}/documents/{response.json()['id']}")).json()


async def checks(client, doc, **fields):
    line = doc["lines"][0]
    return await client.put(
        f"{API}/receipts/{doc['id']}/checks",
        json={
            "revision": doc["revision"],
            "lines": [
                {
                    "line_id": line["id"],
                    "presented": line["declared"],
                    "accepted": line["declared"],
                    **fields,
                }
            ],
        },
    )


async def post(client, doc):
    return await client.post(
        f"{API}/receipts/{doc['id']}/post", json={"revision": doc["revision"]}
    )


async def test_two_invoices_share_series_not_lots(
    client, series_point, test_session_factory, monkeypatch
):
    product = await series_point("series_expiry")
    xml = (INVOICES / "series.xml").read_bytes()
    assert (
        await client.post(
            f"{API}/product-codes",
            json={
                "supplier_id": (await client.get(f"{API}/suppliers")).json()[0]["id"],
                "product_id": product,
                "code": "00043",
            },
        )
    ).status_code == 200
    doc = await draft(client, xml)
    assert doc["lines"][0]["invoice_series"] == [A, B]
    assert doc["lines"][0]["accepted"] is None
    wrong_series = await checks(
        client, doc, lots=[A | {"number": "00В", "accepted": 10}]
    )
    assert wrong_series.status_code == 422
    checked = await checks(client, doc, lots=[A | {"accepted": 6}, B | {"accepted": 4}])
    assert checked.status_code == 200
    assert (await post(client, checked.json())).status_code == 200
    assert (await post(client, checked.json())).status_code == 200
    printed = (await client.get(f"{API}/documents/{doc['id']}/print")).json()
    assert [row["series"] for row in printed["lines"]] == [A, B]
    assert printed["total"] == "1000.00"
    assert printed["posted_at"] == "2030-03-09T21:05:00Z"
    second = await draft(
        client,
        XML.replace(b"00017</", b"00118</", 1)
        .replace(b"3.000000", b"8.000000")
        .replace(b"1.2349", b"110"),
    )
    conflict = await checks(
        client, second, lots=[A | {"expiry": "2030-03-11", "accepted": 8}]
    )
    assert conflict.status_code == 409
    checked = await checks(client, second, lots=[A | {"accepted": 8}])
    assert (await post(client, checked.json())).status_code == 200
    assert (await client.get(f"{API}/documents/{second['id']}/print")).json()[
        "total"
    ] == "880.00"
    async with test_session_factory() as session:
        assert (
            await session.scalar(select(func.count()).select_from(ProductSeries)) == 2
        )
        assert await session.scalar(select(func.count()).select_from(ReceiptLot)) == 3
        assert (
            await session.scalar(
                select(func.sum(StockMovement.delta))
                .join(ReceiptLot, StockMovement.lot_id == ReceiptLot.id)
                .join(ProductSeries)
                .where(ProductSeries.number == A["number"])
            )
            == 14
        )
    url = f"{API}/stock/balances?product_id={product}"
    assert (await client.get(url)).json()[0]["available"] == 18
    set_day(monkeypatch, DAY + timedelta(days=1))
    row = (await client.get(url)).json()[0]
    assert (row["on_hand"], row["available"]) == (18, 4)
    assert (await client.get(f"{API}/documents?kind=discrepancy")).json() == []


@pytest.mark.parametrize(
    ("presented", "accepted", "reason"),
    [
        (2, 2, "Недостача"),
        (3, 2, "Повреждена упаковка"),
        (4, 3, "Лишняя упаковка"),
        (0, 0, "Товар не доставлен"),
        (3, 0, "Неизвестный артикул"),
    ],
)
async def test_discrepancy_report(
    client, catalog_ids, presented, accepted, reason, test_session_factory
):
    await login(client, "pharm", "pharm-pass")
    if accepted:
        await client.post(f"{API}/product-codes", json=catalog_ids)
    doc = await draft(client)
    assert (
        await checks(client, doc, presented=presented, accepted=accepted)
    ).status_code == 422
    checked = await checks(
        client, doc, presented=presented, accepted=accepted, reason=reason
    )
    assert checked.status_code == 200
    assert (await post(client, checked.json())).status_code == 200
    assert (await post(client, checked.json())).status_code == 200
    [act] = (
        await client.get(
            f"{API}/documents?kind=discrepancy&base_document_id={doc['id']}"
        )
    ).json()
    assert act["status"] == "posted"
    path = f"{API}/documents/{act['id']}"
    detail = (await client.get(path)).json()
    assert detail["lines"][0]["id"] == doc["lines"][0]["id"]
    printed = (await client.get(path + "/print")).json()
    assert printed["base_document_id"] == doc["id"]
    [row] = printed["lines"]
    assert (row["declared"], row["presented"], row["accepted"], row["reason"]) == (
        3,
        presented,
        accepted,
        reason,
    )
    assert (await post(client, act)).status_code == 409
    balances = (await client.get(f"{API}/stock/balances")).json()
    assert balances[0]["on_hand"] == balances[0]["available"] == accepted
    async with test_session_factory() as session:
        assert (await session.scalars(select(StockMovement.delta))).all() == (
            [accepted] if accepted else []
        )


async def test_recheck_expiry_and_rollback_act(client, series_point, monkeypatch):
    await series_point("expiry")
    doc = await draft(client)
    line = {
        "accepted": 2,
        "reason": "Повреждение",
        "lots": [{"expiry": DAY.isoformat(), "accepted": 2}],
    }
    for bad in (
        [A | {"accepted": 2}],
        [{"accepted": 2}],
        [{"expiry": "2030-03", "accepted": 2}],
        [{"expiry": "1988150400", "accepted": 2}],
        [{"expiry": "2030-03-09", "accepted": 2}],
        [{"expiry": DAY.isoformat(), "accepted": 3}],
    ):
        assert (await checks(client, doc, **(line | {"lots": bad}))).status_code == 422
    checked = (await checks(client, doc, **line)).json()
    set_day(monkeypatch, DAY + timedelta(days=1))
    assert (await post(client, checked)).status_code == 422
    set_day(monkeypatch, DAY)
    original = DocumentRepository.create_discrepancy

    async def fail_after_act(self, receipt):
        await original(self, receipt)
        raise RuntimeError("controlled act failure")

    with monkeypatch.context() as m:
        m.setattr(DocumentRepository, "create_discrepancy", fail_after_act)
        with pytest.raises(RuntimeError, match="controlled act failure"):
            await post(client, checked)
    assert (await client.get(f"{API}/documents/{doc['id']}")).json() == checked
    assert (await client.get(f"{API}/documents?kind=discrepancy")).json() == []
    assert all(
        r["on_hand"] == 0 for r in (await client.get(f"{API}/stock/balances")).json()
    )
    assert (await post(client, checked)).status_code == 200


async def test_series_checks_rollback_and_correction(client, series_point):
    await series_point("series_expiry")
    doc = await draft(client)
    checked = (await checks(client, doc, lots=[A | {"accepted": 3}])).json()
    duplicate = await checks(
        client, checked, lots=[A | {"accepted": 2}, A | {"accepted": 1}]
    )
    assert duplicate.status_code == 422
    assert (await client.get(f"{API}/documents/{doc['id']}")).json() == checked
    corrected = await checks(
        client, checked, lots=[A | {"expiry": "2030-07-01", "accepted": 3}]
    )
    assert corrected.status_code == 200
    assert (await post(client, corrected.json())).status_code == 200


async def test_upgrade_with_posted_plain_receipt(schema_engine, upgrade):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.documents.service import print_receipt
    from app.stock.service import balances

    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "c7f262cae502")
        # Populate exactly the columns supported by the previous deployed revision.
        for statement in (
            "INSERT INTO users (id,name,login,role,is_active,password_hash) VALUES (10,'Анна','test','pharmacist',true,'test')",
            "INSERT INTO suppliers (id,name,inn,archived) VALUES (1,'Поставщик','0000000017',false)",
            "INSERT INTO products (id,name,packaging,manufacturer,tracking,marked,archived) VALUES (2,'Футляр','1 шт.','Завод','plain',false,false)",
            """INSERT INTO documents (id,kind,status,revision,supplier_id,invoice_number,invoice_date,created_by,posted_by,posted_at,print_data)
               VALUES (3,'receipt','posted',3,1,'00017','2026-12-06',10,10,now(),
               '{"author":"Анна","supplier":"Поставщик","products":{"2":{"name":"Футляр","packaging":"1 шт."}}}')""",
            "INSERT INTO document_lines (id,document_id,number,source_name,manufacturer,product_id,declared,presented,unit_price) VALUES (4,3,1,'Футляр','Завод',2,3,3,1.2349)",
            "INSERT INTO receipt_lots (id,receipt_line_id,accepted) VALUES (5,4,3)",
            "INSERT INTO stock_movements (id,line_id,lot_id,zone,delta) VALUES (6,4,5,'main',3)",
        ):
            await conn.exec_driver_sql(statement)
        await conn.run_sync(upgrade, "f2c4e1f4a559")
        await conn.run_sync(upgrade, "head")
        assert await conn.scalar(text("SELECT count(*) FROM line_codes")) == 0
        assert (
            await conn.execute(text("SELECT id, invoice_marking FROM document_lines"))
        ).one() == (4, None)
        assert (
            await conn.execute(text("SELECT id,series_id,accepted FROM receipt_lots"))
        ).one() == (5, None, 3)
    sessions = async_sessionmaker(schema_engine, expire_on_commit=False)
    async with sessions() as session:
        printed = await print_receipt(session, 10, 3)
        assert str(printed.total) == "3.70" and printed.author == "Анна"
        [balance] = await balances(session, 10, 0, 10, 2)
        assert balance.on_hand == balance.available == 3
    with pytest.raises(
        IntegrityError, match="uq_receipt_lots_receipt_line_id_series_id"
    ):
        async with schema_engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO receipt_lots(receipt_line_id,accepted) VALUES (4,1)")
            )
