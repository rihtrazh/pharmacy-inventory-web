import asyncio
import json

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.cash import service
from app.cash.models import CashEvent, CashStatus
from app.cash.schemas import Check
from app.core.config import settings
from app.core.errors import AppError
from app.stock.models import StockMovement
from tests.integration.receipt_examples import API, INVOICES, login

CHECK = json.loads((INVOICES.parent / "checks/sell.json").read_text())
INBOX = API + "/integrations/evotor/checks"
JOURNAL = API + "/cash-events"


@pytest.fixture
def evotor(monkeypatch):
    key = "test-dedicated-key-for-evotor-integration"
    monkeypatch.setattr(settings, "evotor_api_key", SecretStr(key))
    return {"X-Evotor-Key": key}


async def test_auth_validation_and_payback(client, evotor):
    assert (await client.get(JOURNAL)).status_code == 401
    assert (await client.post(INBOX, json=CHECK)).status_code == 401
    assert (
        await client.post(INBOX, headers={"X-Evotor-Key": "wrong"}, json=CHECK)
    ).status_code == 403
    for changes in (
        {"type": "PAYBACK"},
        {"sale_id": "other"},
        {"lines": []},
        {"id": " "},
        {"occurred_at": "2026-10-15T11:20:00"},
        {"occurred_at": 100000},
        *(
            {"lines": [CHECK["lines"][0] | {"quantity": q}]}
            for q in (0, -1, 1.5, True, "1")
        ),
    ):
        assert (
            await client.post(INBOX, headers=evotor, json=CHECK | changes)
        ).status_code == 422
    valid = CHECK | {"id": "B-1", "type": "PAYBACK", "sale_id": CHECK["id"]}
    result = (await client.post(INBOX, headers=evotor, json=valid)).json()
    assert result["sale_id"] == CHECK["id"] and result["status"] == "review"


async def test_registration_review_and_manual_retry(
    client, catalog_ids, evotor, test_session_factory
):
    await login(client, "pharm", "pharm-pass")
    cash_code = {
        "source": "cash",
        "product_id": catalog_ids["product_id"],
        "code": "00017",
    }
    assert (
        await client.post(API + "/product-codes", json=cash_code)
    ).status_code == 200
    assert (
        await client.post(API + "/product-codes", json=catalog_ids)
    ).status_code == 200
    payload = CHECK | {
        "lines": [*CHECK["lines"], {"product_code": catalog_ids["code"], "quantity": 1}]
    }
    first = (await client.post(INBOX, headers=evotor, json=payload)).json()
    assert (
        first["status"] == "review"
        and first["problem_line"] == 2
        and catalog_ids["code"] in first["reason"]
    )
    url = f"{JOURNAL}/{first['id']}"
    retry = url + "/retry"
    assert (await client.get(url)).json()["payload"] == payload
    again = payload | {"occurred_at": "2026-10-15T08:20:00Z"}
    assert (await client.post(INBOX, headers=evotor, json=again)).json() == first
    assert (await client.post(INBOX, headers=evotor, json=CHECK)).status_code == 409
    failed = (await client.post(retry)).json()
    assert failed["retried_at"] and failed["retried_by"] and failed["problem_line"] == 2
    assert (
        await client.post(
            API + "/product-codes", json=cash_code | {"code": catalog_ids["code"]}
        )
    ).status_code == 200
    assert (await client.post(INBOX, headers=evotor, json=payload)).json() == failed
    await login(client, "manager", "test-key")
    assert (await client.get(JOURNAL)).json() == [failed]
    assert (await client.post(retry)).status_code == 403
    await login(client, "pharm", "pharm-pass")
    result = (await client.post(retry)).json()
    assert (
        result["status"] == "review"
        and result["problem_line"] == 1
        and result["reason"]
        and result["document_id"] is None
    )
    assert (await client.get(url)).json()["payload"] == payload
    assert (await client.get(JOURNAL + "/99999")).status_code == 404
    async with test_session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(CashEvent)) == 1
        assert (
            await session.scalar(select(func.count()).select_from(StockMovement)) == 0
        )


async def test_crash_and_concurrent_redelivery(schema_engine, upgrade, monkeypatch):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "head")
    sessions = async_sessionmaker(schema_engine, expire_on_commit=False)
    check = Check.model_validate(CHECK)

    async def crash(*args):
        raise RuntimeError("interrupted after registration")

    with monkeypatch.context() as m:
        m.setattr(service, "process", crash)
        async with sessions() as session:
            with pytest.raises(RuntimeError, match="interrupted"):
                await service.receive(session, check, CHECK)
    async with sessions() as session:
        event = (await session.scalars(select(CashEvent))).one()
        assert event.payload == CHECK and event.status == CashStatus.RECEIVED

    async def deliver(payload, barrier):
        async with sessions() as session:
            await barrier.wait()
            try:
                return await service.receive(
                    session, Check.model_validate(payload), payload
                )
            except AppError as exc:
                return exc.code

    for key, changed in ((CHECK["id"], False), ("new", False), ("conflict", True)):
        payload = CHECK | {"id": key}
        other = (
            payload | {"lines": [{"product_code": "00018", "quantity": 1}]}
            if changed
            else payload
        )
        barrier = asyncio.Barrier(2)
        async with asyncio.timeout(10):
            results = await asyncio.gather(
                deliver(payload, barrier), deliver(other, barrier)
            )
        if changed:
            assert results.count("cash_conflict") == 1
        else:
            assert results[0] == results[1] and results[0].status == "review"
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(CashEvent)) == 3


async def test_upgrade_preserves_supplier_code_and_enforces_cash_constraints(
    schema_engine, upgrade
):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "0ecb541dc9e5")
        for sql in (
            "INSERT INTO suppliers(id,name,inn,archived) VALUES (10,'П','0000000017',false)",
            "INSERT INTO products(id,name,packaging,manufacturer,tracking,marked,archived) VALUES(20,'Т','1','П','plain',false,false)",
            "INSERT INTO product_codes(id,supplier_id,product_id,code) VALUES(200,10,20,'00017')",
        ):
            await conn.execute(text(sql))
        await conn.run_sync(upgrade, "head")
        assert (
            await conn.execute(
                text(
                    "SELECT supplier_id,product_id,code FROM product_codes WHERE id=200"
                )
            )
        ).one() == (10, 20, "00017")
        insert_code = "INSERT INTO product_codes(supplier_id,product_id,code) VALUES(NULL,20,'00017')"
        await conn.execute(text(insert_code))
        for sql, constraint in (
            (insert_code, "uq_cash_product_code"),
            (
                """INSERT INTO cash_events(external_id,type,payload,status) VALUES('c','SELL','{}','posted')""",
                "posted_document",
            ),
        ):
            with pytest.raises(IntegrityError, match=constraint):
                async with conn.begin_nested():
                    await conn.execute(text(sql))
