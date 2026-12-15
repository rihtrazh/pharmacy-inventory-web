import asyncio
from copy import deepcopy
from datetime import date, datetime, time, timedelta
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core import dates
from app.documents.models import Document
from app.stock.models import StockMovement
from tests.integration.marked_examples import get_draft, post, save
from tests.integration.receipt_examples import API, POINT, PRODUCT, XML, login

EXPIRING = API + "/stock/expiring"
CHECKS = API + "/expiry-checks"
DAY = date(2027, 8, 31)


def set_day(monkeypatch, day):
    monkeypatch.setattr(
        dates,
        "warehouse_now",
        lambda: datetime.combine(day, time(0, 5), ZoneInfo("Europe/Moscow")),
    )


@pytest.fixture
async def test_session_factory(schema_engine, upgrade):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "head")
    return async_sessionmaker(schema_engine, expire_on_commit=False)


@pytest.fixture
async def expiry_stock(client, catalog_ids, monkeypatch):
    set_day(monkeypatch, DAY - timedelta(days=2))
    products = {"plain": catalog_ids["product_id"]}
    for tracking in ("medicine", "expiry"):
        response = await client.post(
            API + "/products", json=PRODUCT | {"tracking": tracking}
        )
        assert response.status_code == 201
        products[tracking] = response.json()["id"]
    await login(client, "pharm", "pharm-pass")
    for tracking, product_id in products.items():
        assert (
            await client.post(
                API + "/product-codes",
                json={
                    "supplier_id": catalog_ids["supplier_id"],
                    "product_id": product_id,
                    "code": tracking,
                },
            )
        ).status_code == 200
    # More than one pack per lot verifies grouping by lot and physical zone.
    samples = [
        ("yesterday", "medicine", DAY - timedelta(days=1)),
        ("today", "medicine", DAY),
        ("tomorrow", "medicine", DAY + timedelta(days=1)),
        ("horizon", "medicine", DAY + timedelta(days=2)),
        ("after_horizon", "medicine", DAY + timedelta(days=3)),
        ("before_six", "medicine", date(2028, 2, 28)),
        ("at_six", "medicine", date(2028, 2, 29)),
        ("after_six", "medicine", date(2028, 3, 1)),
        ("other_goods", "expiry", DAY),
        ("no_expiry", "plain", None),
    ]
    tree = ET.fromstring(XML)
    positions = tree.find("ТоварныеПозиции")
    template = deepcopy(positions[0])
    positions[:] = []
    for _, tracking, _ in samples:
        position = deepcopy(template)
        position.find("Код1").text = tracking
        position.find("Количество").text = "2"
        positions.append(position)
    draft = await get_draft(client, ET.tostring(tree, encoding="utf-8"))
    decisions = []
    for line, (label, tracking, expiry) in zip(draft["lines"], samples, strict=True):
        decision = dict(line_id=line["id"], presented=2, accepted=2)
        if expiry:
            lot = dict(expiry=expiry.isoformat(), accepted=2)
            if tracking == "medicine":
                lot["number"] = label
            decision["lots"] = [lot]
        decisions.append(decision)
    response = await save(client, draft, *decisions)
    assert response.status_code == 200, response.text
    checked = response.json()
    assert (await post(client, checked)).status_code == 200
    set_day(monkeypatch, DAY)
    return {
        label: line["lots"][0]["id"]
        for line, (label, _, _) in zip(checked["lines"], samples, strict=True)
    }


async def operation(client, kind, lot_id, quantity=2, from_zone="main", to_zone=None):
    data = dict(
        from_zone=from_zone,
        reason="Контроль срока",
        lines=[dict(lot_id=lot_id, quantity=quantity)],
    )
    if to_zone is not None:
        data["to_zone"] = to_zone
    response = await client.post(API + "/stock/" + kind, json=data)
    assert response.status_code == 200, response.text
    doc = response.json()
    result = await client.post(
        f"{API}/stock/documents/{doc['id']}/post", json={"revision": doc["revision"]}
    )
    assert result.status_code == 200, result.text
    return doc["id"]


async def test_expiry_filters_calendar_boundaries_and_midnight(
    client,
    expiry_stock,
    monkeypatch,
    test_session_factory,
):
    lots = expiry_stock
    await login(client, "manager", "test-key")
    assert (
        await client.put(API + "/settings", json=POINT | {"expiry_warning_days": 2})
    ).status_code == 200
    warning = (await client.get(EXPIRING)).json()
    assert {r["lot_id"] for r in warning} == {
        lots[k] for k in ("today", "tomorrow", "horizon", "other_goods")
    }
    assert all(r["on_hand"] == 2 and r["as_of"] == str(DAY) for r in warning)
    zero = (await client.get(EXPIRING, params={"horizon_days": 0})).json()
    assert {r["lot_id"] for r in zero} == {lots["today"], lots["other_goods"]}
    medicine = (
        await client.get(EXPIRING, params={"mode": "medicine_six_months"})
    ).json()
    assert {r["lot_id"] for r in medicine} == {
        lots[k] for k in ("today", "tomorrow", "horizon", "after_horizon", "before_six")
    }
    assert (
        await client.put(
            API + "/settings", json=POINT | {"expiry_warning_days": 2147483647}
        )
    ).status_code == 200
    assert (
        await client.get(EXPIRING, params={"mode": "medicine_six_months"})
    ).json() == medicine
    assert len((await client.get(EXPIRING)).json()) == 8
    for invalid in (
        {"mode": "x"},
        {"horizon_days": -1},
        {"limit": 101},
        {"offset": -1},
    ):
        assert (await client.get(EXPIRING, params=invalid)).status_code == 422
    expired = (await client.get(EXPIRING, params={"mode": "expired"})).json()
    assert (
        len(expired) == 1
        and expired[0]["lot_id"] == lots["yesterday"]
        and expired[0]["needs_transfer"]
    )
    for index, row in enumerate(medicine):
        assert (
            await client.get(
                EXPIRING,
                params={"mode": "medicine_six_months", "limit": 1, "offset": index},
            )
        ).json() == [row]
    balances = (await client.get(API + "/stock/balances")).json()
    assert (
        sum(r["on_hand"] for r in balances) == 20
        and sum(r["available"] for r in balances) == 18
    )
    set_day(monkeypatch, DAY + timedelta(days=1))
    balances = (await client.get(API + "/stock/balances")).json()
    assert (
        sum(r["on_hand"] for r in balances) == 20
        and sum(r["available"] for r in balances) == 14
    )
    assert len((await client.get(EXPIRING, params={"mode": "expired"})).json()) == 3
    assert (await client.get(CHECKS)).json() == []
    async with test_session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(Document)) == 1
        assert (
            await session.scalar(select(func.count()).select_from(StockMovement)) == 10
        )


async def test_checks_survive_disposal_and_validate_actions(
    client, expiry_stock, monkeypatch
):
    lot = expiry_stock["yesterday"]
    created = await client.post(
        CHECKS,
        json=dict(lot_id=lot, zone="main", result="Просрочено. Переместить в карантин"),
    )
    assert created.status_code == 201, created.text
    check = created.json()
    assert check["checked_by"] == (await client.get(API + "/auth/me")).json()["id"]
    assert check["checked_at"] == "2027-08-30T21:05:00Z"
    assert (
        await client.post(
            CHECKS, json=dict(lot_id=expiry_stock["no_expiry"], zone="main", result="x")
        )
    ).status_code == 409
    assert (
        await client.post(CHECKS, json=dict(lot_id=lot, zone="quarantine", result="x"))
    ).status_code == 409
    assert (
        await client.post(CHECKS, json=dict(lot_id=lot, zone="main", result=" "))
    ).status_code == 422
    assert (
        await client.post(
            CHECKS, json=dict(lot_id=lot, zone="main", result="x", checked_by=100)
        )
    ).status_code == 422
    draft = (
        await client.post(
            API + "/stock/write-offs",
            json=dict(
                from_zone="main",
                reason="Срок истек",
                lines=[dict(lot_id=lot, quantity=1)],
            ),
        )
    ).json()
    assert (
        await client.put(
            f"{CHECKS}/{check['id']}/action",
            json={"action_document_id": draft["id"]},
        )
    ).status_code == 409
    assert (
        await client.put(
            f"{CHECKS}/{check['id']}/action",
            json={"action_document_id": 999999},
        )
    ).status_code == 404
    assert (
        await client.put(
            f"{CHECKS}/999999/action",
            json={"action_document_id": draft["id"]},
        )
    ).status_code == 404
    assert (await client.get(CHECKS)).json() == [check]
    transfer = await operation(client, "transfers", lot, 1, to_zone="quarantine")
    expired = (await client.get(EXPIRING, params={"mode": "expired"})).json()
    assert {(r["zone"], r["on_hand"], r["needs_transfer"]) for r in expired} == {
        ("main", 1, True),
        ("quarantine", 1, False),
    }
    monkeypatch.setattr(
        dates,
        "warehouse_now",
        lambda: datetime.combine(DAY, time(18), ZoneInfo("Europe/Moscow")),
    )
    link_url = f"{CHECKS}/{check['id']}/action"
    attached = await client.put(link_url, json={"action_document_id": transfer})
    assert attached.status_code == 200
    expected = check | {"action_document_id": transfer}
    assert attached.json() == expected
    assert (
        await client.put(link_url, json={"action_document_id": transfer})
    ).json() == expected
    # A transfer cannot serve as action for a check in its destination zone.
    assert (
        await client.post(
            CHECKS,
            json=dict(
                lot_id=lot, zone="quarantine", result="x", action_document_id=transfer
            ),
        )
    ).status_code == 409
    wrong = await operation(client, "write-offs", expiry_stock["tomorrow"])
    assert (
        await client.post(
            CHECKS,
            json=dict(lot_id=lot, zone="main", result="x", action_document_id=wrong),
        )
    ).status_code == 409
    assert (
        await client.put(link_url, json={"action_document_id": wrong})
    ).status_code == 409
    write_off = await operation(client, "write-offs", lot, 1, from_zone="quarantine")
    await operation(client, "write-offs", lot, 1)
    assert (await client.get(EXPIRING, params={"mode": "expired"})).json() == []
    assert (
        await client.get(CHECKS, params={"lot_id": lot, "zone": "main"})
    ).json() == [expected]
    # The check may be recorded with the action after the last unit has left stock.
    after = await client.post(
        CHECKS,
        json=dict(
            lot_id=lot,
            zone="quarantine",
            result="Проверено и списано",
            action_document_id=write_off,
        ),
    )
    assert after.status_code == 201
    assert (await client.get(CHECKS, params={"limit": 1})).json() == [after.json()]
    assert (await client.get(CHECKS, params={"limit": 1, "offset": 1})).json() == [
        expected
    ]
    await login(client, "manager", "test-key")
    assert len((await client.get(CHECKS, params={"lot_id": lot})).json()) == 2
    assert (
        await client.post(CHECKS, json=dict(lot_id=lot, zone="main", result="x"))
    ).status_code == 403
    assert (
        await client.put(link_url, json={"action_document_id": transfer})
    ).status_code == 403
    await client.post(API + "/auth/logout")
    assert (await client.get(CHECKS)).status_code == 401
    assert (await client.get(EXPIRING)).status_code == 401


async def test_action_attachment_concurrency_and_rollback(
    client, expiry_stock, monkeypatch
):
    lot = expiry_stock["today"]
    check = (
        await client.post(
            CHECKS, json=dict(lot_id=lot, zone="main", result="Проверено")
        )
    ).json()
    first = await operation(client, "transfers", lot, 1, to_zone="quarantine")
    second = await operation(client, "write-offs", lot, 1)
    from app.stock.repository import StockRepository

    original = StockRepository.link_expiry_action

    async def fail(self, *args):
        await original(self, *args)
        raise RuntimeError("after action link")

    url = f"{CHECKS}/{check['id']}/action"
    with monkeypatch.context() as m:
        m.setattr(StockRepository, "link_expiry_action", fail)
        with pytest.raises(RuntimeError, match="after action link"):
            await client.put(url, json={"action_document_id": first})
    assert (await client.get(CHECKS)).json() == [check]
    async with asyncio.timeout(10):
        responses = await asyncio.gather(
            client.put(url, json={"action_document_id": first}),
            client.put(url, json={"action_document_id": second}),
        )
    assert sorted(r.status_code for r in responses) == [200, 409]
    saved = next(r.json() for r in responses if r.status_code == 200)
    assert saved | {"action_document_id": None} == check
    assert (await client.get(CHECKS)).json() == [saved]
    async with asyncio.timeout(10):
        repeated = await asyncio.gather(
            *(
                client.put(
                    url, json={"action_document_id": saved["action_document_id"]}
                )
                for _ in range(2)
            )
        )
    assert all(r.json() == saved for r in repeated)


async def test_expiry_migration_preserves_stock_and_enforces_links(
    schema_engine, upgrade
):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "73a2f0779faa")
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
            await conn.execute(text("SELECT lot_id,zone,delta FROM stock_movements"))
        ).one() == (10, "main", 2)
        assert await conn.scalar(text("SELECT count(*) FROM expiry_checks")) == 0
        await conn.execute(
            text(
                "INSERT INTO expiry_checks(id,lot_id,zone,checked_at,checked_by,result) VALUES(10,10,'main',now(),10,'Проверено')"
            )
        )
        for sql, constraint in (
            ("UPDATE expiry_checks SET result='  '", "nonempty_result"),
            ("UPDATE expiry_checks SET zone='shelf'", "ck_expiry_checks_zone"),
            ("UPDATE expiry_checks SET lot_id=999", "fk_expiry_checks_lot_id"),
            ("UPDATE expiry_checks SET checked_by=999", "fk_expiry_checks_checked_by"),
            (
                "UPDATE expiry_checks SET action_document_id=999",
                "fk_expiry_checks_action_document_id",
            ),
        ):
            with pytest.raises(IntegrityError, match=constraint):
                async with conn.begin_nested():
                    await conn.execute(text(sql))
