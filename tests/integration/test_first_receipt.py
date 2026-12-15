import asyncio

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.catalog import service as catalog
from app.catalog.schemas import CodeData, ProductData, SupplierData
from app.core.errors import AppError
from app.documents.models import Document
from app.documents.repository import DocumentRepository
from app.documents.service import detail
from app.receipts import service as receipts
from app.receipts.models import InvoiceFile
from app.receipts.schemas import ReceiptChecks
from app.stock.models import StockMovement
from app.stock.schemas import PointSettings
from app.stock.service import update_settings
from app.users.schemas import CreateEmployee, Login
from app.users.service import bootstrap_manager, create_user
from tests.integration.receipt_examples import (
    API,
    PHARM,
    POINT,
    PRODUCT,
    SUPPLIER,
    XML,
    check_payload,
    login,
    upload,
)


async def test_first_receipt_through_http(client, catalog_ids, test_session_factory):
    assert (await upload(client)).status_code == 403
    assert (
        await client.post(f"{API}/product-codes", json=catalog_ids)
    ).status_code == 403
    await login(client, "pharm", "pharm-pass")
    assert (await client.post(f"{API}/products", json=PRODUCT)).status_code == 403
    imported = await upload(client)
    assert imported.status_code == 200
    doc_id = imported.json()["id"]
    path = f"{API}/receipts/{doc_id}"
    doc_url = f"{API}/documents/{doc_id}"
    document = (await client.get(doc_url)).json()
    assert document["lines"][0]["product_id"] is None
    payload = check_payload(document)
    assert (await client.put(path + "/checks", json=payload)).json()[
        "code"
    ] == "product_required"
    link = (await client.post(f"{API}/product-codes", json=catalog_ids)).json()
    assert (await client.post(f"{API}/product-codes", json=catalog_ids)).json() == link
    assert (await client.post(path + "/post", json={"revision": 1})).json()[
        "code"
    ] == "incomplete_checks"
    checked = await client.put(path + "/checks", json=payload)
    assert checked.status_code == 200
    assert checked.json()["revision"] == 2
    assert checked.json()["lines"][0]["lots"][0]["accepted"] == 3
    assert (await client.put(path + "/checks", json=payload)).status_code == 409
    balances = f"{API}/stock/balances?product_id={catalog_ids['product_id']}"
    assert (await client.get(balances)).json()[0]["on_hand"] == 0
    await login(client, "manager", "test-key")
    assert (await client.post(path + "/post", json={"revision": 2})).status_code == 403
    await login(client, "pharm", "pharm-pass")
    posted = await client.post(path + "/post", json={"revision": 2})
    assert posted.status_code == 200
    assert posted.json()["status"] == "posted"
    assert (
        await client.post(path + "/post", json={"revision": 1})
    ).json() == posted.json()
    assert (await upload(client)).json()["id"] == doc_id
    assert (await client.get(balances)).json() == [
        {
            "product_id": catalog_ids["product_id"],
            "name": "Футляр",
            "on_hand": 3,
            "available": 3,
            "scope_zone": None,
            "as_of": None,
        }
    ]
    assert (await client.get(f"{API}/documents?status=posted&number=0017")).json() == [
        posted.json()
    ]
    original = (await client.get(doc_url + "/print")).json()
    assert original["total"] == "3.70" and original["author"] == "Анна"
    assert original["lines"][0]["unit_price"] == "1.2349"
    await login(client, "manager", "test-key")
    renamed = await client.put(
        f"{API}/users/{posted.json()['posted_by']}",
        json={
            "login": "pharm",
            "name": "Новое имя",
            "role": "pharmacist",
            "is_active": False,
        },
    )
    assert renamed.status_code == 200
    assert (await client.get(doc_url + "/print")).json() == original
    async with test_session_factory() as session:
        assert (
            await session.scalar(select(func.count()).select_from(StockMovement)) == 1
        )
        assert await session.scalar(select(InvoiceFile.content)) == XML


async def test_replacement_and_rollback(client, catalog_ids, monkeypatch):
    await login(client, "pharm", "pharm-pass")
    await client.post(f"{API}/product-codes", json=catalog_ids)
    doc_id = (await upload(client)).json()["id"]
    url = f"/receipts/{doc_id}"
    detail_url = f"{API}/documents/{doc_id}"
    initial = (await client.get(detail_url)).json()
    checks = await client.put(API + url + "/checks", json=check_payload(initial))
    assert checks.status_code == 200
    new_file = XML.replace(b"3.000000", b"4.000000")
    assert (await upload(client, new_file)).status_code == 409
    replace = url + "/replace-file?revision=2"
    assert (
        await upload(client, new_file.replace(b"00017</", b"00018</", 1), replace)
    ).status_code == 409
    from app.receipts.repository import InvoiceRepository

    async def fail(*args):
        raise RuntimeError("controlled failure")

    with monkeypatch.context() as m:
        m.setattr(InvoiceRepository, "save", fail)
        with pytest.raises(RuntimeError, match="controlled"):
            await upload(client, new_file, replace)
    assert (await client.get(detail_url)).json() == checks.json()
    changed = (await upload(client, new_file, replace)).json()
    assert changed["file_version"] == 2 and changed["revision"] == 3
    assert (await upload(client)).json()["file_version"] == 1
    current = (await client.get(detail_url)).json()
    line = current["lines"][0]
    assert line["declared"] == 4 and line["presented"] is None and line["lots"] == []
    assert (
        await client.post(API + url + "/post", json={"revision": 3})
    ).status_code == 422
    await client.put(API + url + "/checks", json=check_payload(current))
    with monkeypatch.context() as m:
        m.setattr(DocumentRepository, "finish", fail)
        with pytest.raises(RuntimeError, match="controlled"):
            await client.post(API + url + "/post", json={"revision": 4})
    assert (await client.get(f"{API}/stock/balances")).json()[0]["on_hand"] == 0
    assert (await client.get(detail_url)).json()["status"] == "draft"
    assert (
        await client.post(API + url + "/post", json={"revision": 4})
    ).status_code == 200
    assert (await client.get(f"{API}/stock/balances")).json()[0]["on_hand"] == 4
    assert (
        await upload(client, XML, url + "/replace-file?revision=5")
    ).status_code == 409


async def test_invalid_upload_creates_no_document(client, catalog_ids, monkeypatch):
    from app.core.config import settings

    await login(client, "pharm", "pharm-pass")
    assert (await upload(client, XML.replace(b"demo-point", b"1234"))).json()[
        "code"
    ] == "wrong_recipient"
    assert (await upload(client, XML.replace(b"0000000017", b"0000000030"))).json()[
        "code"
    ] == "unknown_supplier"
    assert (await upload(client, XML[:64])).status_code == 422
    monkeypatch.setattr(settings, "invoice_max_bytes", len(XML) - 1)
    assert (await upload(client)).status_code == 413
    assert (await client.get(f"{API}/documents")).json() == []


async def test_concurrent_stock_writes(schema_engine, upgrade):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "ba022a32ea01")
        await conn.execute(text("UPDATE warehouse_settings SET expiry_warning_days=12"))
        await conn.run_sync(upgrade, "head")
        assert (
            await conn.scalar(
                text("SELECT expiry_warning_days FROM warehouse_settings")
            )
            == 12
        )
    sessions = async_sessionmaker(schema_engine, expire_on_commit=False)
    async with sessions() as session:
        boss = await bootstrap_manager(
            session, Login(login="m", password="test"), "Руководитель"
        )
        staff = await create_user(session, boss.id, CreateEmployee(**PHARM))
        await update_settings(session, boss.id, PointSettings(**POINT))
        supplier = await catalog.create_supplier(
            session, boss.id, SupplierData(**SUPPLIER)
        )
        product = await catalog.create_product(session, boss.id, ProductData(**PRODUCT))
        await catalog.map_code(
            session,
            staff.id,
            CodeData(supplier_id=supplier.id, product_id=product.id, code="00042"),
        )

    async def race(*operations):
        barrier = asyncio.Barrier(len(operations))

        async def run(operation):
            async with sessions() as session:
                await barrier.wait()
                try:
                    return await operation(session)
                except AppError as exc:
                    return exc.code

        async with asyncio.timeout(10):
            return await asyncio.gather(*(run(op) for op in operations))

    async def load(session):
        return await receipts.import_invoice(session, staff.id, XML)

    a, b = await race(load, load)
    assert a.id == b.id
    async with sessions() as session:
        doc = await detail(session, staff.id, a.id)
        await receipts.save_checks(
            session, staff.id, a.id, ReceiptChecks(**check_payload(doc.model_dump()))
        )

    async def post(session):
        return await receipts.post(session, staff.id, a.id, 2)

    a_post, b_post = await race(post, post)
    assert a_post == b_post
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Document)) == 1
        assert await session.scalar(select(func.count()).select_from(InvoiceFile)) == 1
        assert (await session.execute(select(StockMovement.delta))).scalars().all() == [
            3
        ]

    # Either the saved replacement or the posting wins. A losing writer leaves no partial state.
    another = XML.replace(b"00017</", b"00018</", 1)
    async with sessions() as session:
        new = await receipts.import_invoice(session, staff.id, another)
        current = await detail(session, staff.id, new.id)
        await receipts.save_checks(
            session,
            staff.id,
            new.id,
            ReceiptChecks(**check_payload(current.model_dump())),
        )

    async def replace(session):
        return await receipts.replace_file(
            session, staff.id, new.id, 2, another.replace(b"3.000000", b"6.000000")
        )

    async def post_another(session):
        return await receipts.post(session, staff.id, new.id, 2)

    replacement, posting = await race(replace, post_another)
    async with sessions() as session:
        current = await detail(session, staff.id, new.id)
        delta = await session.scalar(select(func.sum(StockMovement.delta)))
        if current.status == "posted":
            assert replacement == "document_state" and posting.id == new.id
            assert current.lines[0].declared == 3 and delta == 6
        else:
            assert replacement.file_version == 2 and posting == "stale_revision"
            assert (
                current.lines[0].declared == 6
                and current.lines[0].lots == []
                and delta == 3
            )

    async with sessions() as session:
        partial = await receipts.import_invoice(
            session, staff.id, XML.replace(b"00017</", b"00019</", 1)
        )
        doc = await detail(session, staff.id, partial.id)
        payload = check_payload(doc.model_dump())
        payload["lines"][0].update(accepted=2, reason="Повреждение")
        await receipts.save_checks(
            session, staff.id, partial.id, ReceiptChecks(**payload)
        )

    async def post_partial(session):
        return await receipts.post(session, staff.id, partial.id, 2)

    first, repeated = await race(post_partial, post_partial)
    assert first == repeated
    async with sessions() as session:
        acts = await session.scalars(
            select(Document).where(Document.base_document_id == partial.id)
        )
        assert acts.one().kind == "discrepancy"
        assert (
            await session.scalars(
                select(StockMovement.delta).where(
                    StockMovement.line_id == doc.lines[0].id
                )
            )
        ).all() == [2]


async def test_manual_choice_and_cancel(client, catalog_ids):
    await login(client, "pharm", "pharm-pass")
    no_code = XML.replace("<Код1>00042</Код1>".encode(), b"")
    result = await upload(client, no_code)
    doc_id = result.json()["id"]
    document_url = f"{API}/documents/{doc_id}"
    url = f"{API}/receipts/{doc_id}"
    doc = (await client.get(document_url)).json()
    payload = check_payload(doc)
    line = payload["lines"][0] | {"product_id": catalog_ids["product_id"]}
    for bad in (
        [line, line],
        [line | {"line_id": 999999}],
        [line | {"presented": 2}],
        [line | {"accepted": True}],
    ):
        assert (
            await client.put(url + "/checks", json=payload | {"lines": bad})
        ).status_code == 422
    assert (
        await client.put(url + "/checks", json=payload | {"lines": [line]})
    ).status_code == 200
    assert (
        await client.post(
            document_url + "/cancel", json={"revision": 1, "reason": "Отзыв"}
        )
    ).status_code == 409
    cancelled = await client.post(
        document_url + "/cancel", json={"revision": 2, "reason": "Отзыв"}
    )
    assert cancelled.json()["status"] == "cancelled"
    assert (await upload(client, no_code)).json()["status"] == "cancelled"
    assert (await client.post(url + "/post", json={"revision": 3})).status_code == 409
    assert (await client.get(f"{API}/stock/balances")).json()[0]["on_hand"] == 0


async def test_duplicate_gtin_and_product_code_scope(client, catalog_ids):
    gtin = "00000000000042"
    second = await client.post(
        f"{API}/products", json=PRODUCT | {"packaging": "2 шт.", "gtin": gtin}
    )
    assert second.status_code == 201
    assert (
        await client.post(f"{API}/products", json=PRODUCT | {"gtin": gtin})
    ).status_code == 409
    supplier = (
        await client.post(f"{API}/suppliers", json=SUPPLIER | {"inn": "0000000018"})
    ).json()
    await login(client, "pharm", "pharm-pass")
    assert (
        await client.post(f"{API}/product-codes", json=catalog_ids)
    ).status_code == 200
    conflict = catalog_ids | {"product_id": second.json()["id"]}
    assert (await client.post(f"{API}/product-codes", json=conflict)).status_code == 409
    assert (
        await client.post(
            f"{API}/product-codes", json=conflict | {"supplier_id": supplier["id"]}
        )
    ).status_code == 200


async def test_multiline_cannot_partially_accept(client, catalog_ids):
    marked = await client.post(
        f"{API}/products", json=PRODUCT | {"marked": True, "tracking": "medicine"}
    )
    await login(client, "pharm", "pharm-pass")
    await client.post(f"{API}/product-codes", json=catalog_ids)
    await client.post(
        f"{API}/product-codes",
        json=catalog_ids | {"code": "00043", "product_id": marked.json()["id"]},
    )
    start = XML.index("<ТоварнаяПозиция>".encode())
    end = XML.index("</ТоварныеПозиции>".encode())
    multiline = XML[:end] + XML[start:end].replace(b"00042", b"00043") + XML[end:]
    doc_id = (await upload(client, multiline)).json()["id"]
    doc_url = f"{API}/documents/{doc_id}"
    doc = (await client.get(doc_url)).json()
    response = await client.put(
        f"{API}/receipts/{doc_id}/checks", json=check_payload(doc)
    )
    assert response.json()["code"] == "invalid_scans"
    assert (await client.get(doc_url)).json() == doc
    assert all(
        row["on_hand"] == 0
        for row in (await client.get(f"{API}/stock/balances")).json()
    )


async def test_receipt_database_constraints(client, catalog_ids, test_session_factory):
    await login(client, "pharm", "pharm-pass")
    await client.post(f"{API}/product-codes", json=catalog_ids)
    doc_id = (await upload(client)).json()["id"]
    document = (await client.get(f"{API}/documents/{doc_id}")).json()
    path = f"{API}/receipts/{doc_id}"
    checked = await client.put(path + "/checks", json=check_payload(document))
    posted = await client.post(
        path + "/post", json={"revision": checked.json()["revision"]}
    )
    assert posted.status_code == 200
    async with test_session_factory() as session:
        for statement, constraint in (
            (
                "UPDATE document_lines SET declared = 0",
                "ck_document_lines_receipt_values",
            ),
            (
                "UPDATE receipt_lots SET accepted = -1",
                "ck_receipt_lots_positive_quantity",
            ),
            (
                "UPDATE stock_movements SET delta = 0",
                "ck_stock_movements_nonzero_delta",
            ),
        ):
            with pytest.raises(IntegrityError, match=constraint):
                async with session.begin_nested():
                    await session.execute(text(statement))
