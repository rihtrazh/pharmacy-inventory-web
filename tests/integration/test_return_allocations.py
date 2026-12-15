import asyncio
from copy import deepcopy
from xml.etree import ElementTree as ET

import pytest
from sqlalchemy import func, select

from app.core.errors import AppError
from app.documents.models import Document
from app.stock.models import StockMovement
from app.stock.repository import StockRepository
from tests.integration.marked_examples import post
from tests.integration.receipt_examples import API, XML, check_payload, login, upload
from tests.integration.report_examples import at
from tests.integration.test_stock_operations import balance, cash
from tests.integration.test_stock_operations import (
    test_session_factory as test_session_factory,
)


@pytest.fixture
async def return_stock(client, catalog_ids, monkeypatch):
    at(monkeypatch, "2026-12-07T12:00:00+03:00")
    product = (await client.get(API + "/products")).json()[0]
    response = await client.put(
        f"{API}/products/{product['id']}",
        json={k: v for k, v in product.items() if k != "id"}
        | {"tracking": "series_expiry"},
    )
    assert response.status_code == 200, response.text
    await login(client, "pharm", "pharm-pass")
    assert (
        await client.post(API + "/product-codes", json=catalog_ids)
    ).status_code == 200
    assert (
        await client.post(
            API + "/product-codes",
            json=dict(source="cash", code="cash", product_id=product["id"]),
        )
    ).status_code == 200
    receipts = []
    # Receive B first: the earlier expiry of A, not arrival order, selects it first.
    for series, quantity, expiry in [("Б", 4, "2028-08-31"), ("А", 3, "2028-04-30")]:
        root = ET.fromstring(XML)
        root.find(".//НомерДок").text = series
        root.find(".//Количество").text = str(quantity)
        imported = await upload(client, ET.tostring(root, encoding="utf-8"))
        assert imported.status_code == 200, imported.text
        draft = (await client.get(f"{API}/documents/{imported.json()['id']}")).json()
        body = check_payload(draft)
        body["lines"][0]["lots"] = [
            dict(number=series, expiry=expiry, accepted=quantity)
        ]
        checked = await client.put(f"{API}/receipts/{draft['id']}/checks", json=body)
        assert checked.status_code == 200, checked.text
        assert (await post(client, checked.json())).status_code == 200
        receipts.append(draft["id"])
    return product["id"], receipts


async def detail(client, event):
    response = await client.get(f"{API}/cash-events/{event['id']}")
    assert response.status_code == 200, response.text
    return response.json()


def allocation(candidate, quantity):
    return {k: candidate[k] for k in ("sale_line_id", "lot_id")} | {
        "quantity": quantity
    }


def choice(candidates, quantities, line=1):
    return dict(
        line=line,
        reason="Проверены серии и исходная продажа",
        allocations=[
            allocation(c, n) for c, n in zip(candidates, quantities, strict=True)
        ],
    )


async def retry(client, event, choices):
    response = await client.post(
        f"{API}/cash-events/{event['id']}/retry", json={"choices": choices}
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
async def pending_return(client, return_stock, evotor):
    sale = await cash(client, evotor, "sale", 5)
    assert sale["status"] == "posted"
    event = await cash(client, evotor, "return", 5, sale="sale")
    assert event["status"] == "review"
    return event, (await detail(client, event))["return_options"][0]["candidates"]


async def assert_no_return(client, sessions):
    assert await balance(client) == (2, 2)
    async with sessions() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(Document)
                .where(Document.kind == "customer_return")
            )
            == 0
        )
        assert (
            await session.scalar(select(func.count()).select_from(StockMovement)) == 4
        )


async def test_full_return_from_two_lots(client, return_stock, evotor):
    product_id, receipts = return_stock
    sale = await cash(client, evotor, "sale", 5)
    assert sale["status"] == "posted"
    printed = (await client.get(f"{API}/documents/{sale['document_id']}/print")).json()
    assert [(r["series"], r["quantity"]) for r in printed["lines"]] == [
        ("А", -3),
        ("Б", -2),
    ]
    assert await balance(client) == (2, 2)
    event = await cash(client, evotor, "return", 5, sale="sale")
    assert event["id"] > 0 and event["status"] == "review" and event["reason"]
    assert event["problem_line"] == 1 and event["document_id"] is None
    # Neither old single-lot choice can cover the original five-unit line.
    for row in printed["lines"]:
        failed = await retry(
            client,
            event,
            [
                dict(
                    line=1,
                    sale_line_id=row["line_id"],
                    lot_id=row["lot_id"],
                    reason="Сверка",
                )
            ],
        )
        assert failed["status"] == "review" and failed["document_id"] is None
    duplicate = await client.post(
        f"{API}/cash-events/{event['id']}/retry",
        json={
            "choices": [
                dict(
                    line=1,
                    sale_line_id=r["line_id"],
                    lot_id=r["lot_id"],
                    reason="Сверка",
                )
                for r in printed["lines"]
            ]
        },
    )
    assert duplicate.status_code == 422
    assert (
        await client.get(API + "/documents", params={"kind": "customer_return"})
    ).json() == []
    assert await balance(client) == (2, 2)
    before = await detail(client, event)
    assert "return_options" in before
    options = before["return_options"]
    assert len(options) == 1
    assert (
        options[0]["line"],
        options[0]["product_id"],
        options[0]["sale_document_id"],
    ) == (1, product_id, sale["document_id"])
    candidates = options[0]["candidates"]
    assert [
        (
            c["series"],
            c["expiry"],
            c["receipt_id"],
            c["sold"],
            c["returned"],
            c["remaining"],
        )
        for c in candidates
    ] == [
        ("А", "2028-04-30", receipts[1], 3, 0, 3),
        ("Б", "2028-08-31", receipts[0], 2, 0, 2),
    ]
    command = [choice(candidates, [3, 2])]
    result = await retry(client, event, command)
    assert result["status"] == "posted", result
    assert await balance(client) == (7, 2)
    assert await retry(client, event, command) == result
    assert await cash(client, evotor, "return", 5, sale="sale") == result
    after = await detail(client, event)
    assert after["payload"] == before["payload"] and after["return_options"] == []
    document = (await client.get(f"{API}/documents/{result['document_id']}")).json()
    assert (
        len(document["lines"]) == 1
        and document["base_document_id"] == sale["document_id"]
    )
    assert document["lines"][0]["reason"] == command[0]["reason"]
    assert document["posted_by"] == result["retried_by"]
    for candidate, quantity in zip(candidates, [3, 2], strict=True):
        history = (
            await client.get(
                API + "/stock/movements", params={"lot_id": candidate["lot_id"]}
            )
        ).json()
        expense = next(m for m in history if m["document_id"] == sale["document_id"])
        incoming = [m for m in history if m["document_id"] == result["document_id"]]
        assert len(incoming) == 1
        assert (
            incoming[0]["delta"],
            incoming[0]["zone"],
            incoming[0]["base_movement_id"],
        ) == (quantity, "quarantine", expense["id"])


async def test_partial_return_updates_options(client, return_stock, evotor):
    await cash(client, evotor, "sale", 5)
    event = await cash(client, evotor, "partial", 3, sale="sale")
    candidates = (await detail(client, event))["return_options"][0]["candidates"]
    result = await retry(client, event, [choice(candidates, [2, 1])])
    assert result["status"] == "posted"
    assert await balance(client) == (5, 2)
    next_event = await cash(client, evotor, "remaining", 2, sale="sale")
    assert next_event["status"] == "review"
    candidates = (await detail(client, next_event))["return_options"][0]["candidates"]
    assert [(c["sold"], c["returned"], c["remaining"]) for c in candidates] == [
        (3, 2, 1),
        (2, 1, 1),
    ]
    assert (await retry(client, next_event, [choice(candidates, [1, 1])]))[
        "status"
    ] == "posted"
    excess = await cash(client, evotor, "excess", sale="sale")
    assert excess["status"] == "review"
    assert (await detail(client, excess))["return_options"][0]["candidates"] == []
    assert await balance(client) == (7, 2)


@pytest.mark.parametrize("body", [None, {}, {"choices": []}])
async def test_empty_retry_preserves_ambiguity(
    client, pending_return, body, test_session_factory
):
    event, _ = pending_return
    kwargs = {} if body is None else {"json": body}
    response = await client.post(f"{API}/cash-events/{event['id']}/retry", **kwargs)
    assert response.status_code == 200
    assert (
        response.json()["status"] == "review" and response.json()["problem_line"] == 1
    )
    await assert_no_return(client, test_session_factory)


@pytest.mark.parametrize(
    "case",
    [
        "zero",
        "negative",
        "fraction",
        "bool",
        "string",
        "empty",
        "duplicate_pair",
        "duplicate_line",
        "mixed",
        "extra",
        "blank_reason",
        "invalid_id",
        "string_id",
    ],
)
async def test_invalid_allocation_is_422_without_writes(
    client, pending_return, test_session_factory, case
):
    event, candidates = pending_return
    before = await detail(client, event)
    item = choice(candidates, [3, 2])
    choices = [item]
    invalid_quantities = {
        "zero": 0,
        "negative": -1,
        "fraction": 1.5,
        "bool": True,
        "string": "3",
    }
    if case in invalid_quantities:
        item["allocations"][0]["quantity"] = invalid_quantities[case]
    elif case == "empty":
        item["allocations"] = []
    elif case == "duplicate_pair":
        item["allocations"].append(deepcopy(item["allocations"][0]))
    elif case == "duplicate_line":
        choices.append(
            dict(
                line=1,
                reason="Сверка",
                **{k: candidates[0][k] for k in ("sale_line_id", "lot_id")},
            )
        )
    elif case == "mixed":
        item.update({k: candidates[0][k] for k in ("sale_line_id", "lot_id")})
    elif case == "extra":
        item["allocations"][0]["source"] = "cash"
    elif case == "blank_reason":
        item["reason"] = "  "
    elif case == "invalid_id":
        item["allocations"][0]["lot_id"] = 0
    elif case == "string_id":
        item["allocations"][0]["sale_line_id"] = str(candidates[0]["sale_line_id"])
    response = await client.post(
        f"{API}/cash-events/{event['id']}/retry", json={"choices": choices}
    )
    assert response.status_code == 422, response.text
    assert await detail(client, event) == before
    await assert_no_return(client, test_session_factory)


@pytest.mark.parametrize(
    "case", ["too_few", "too_many", "lot_limit", "wrong_pair", "unknown_line"]
)
async def test_invalid_distribution_keeps_review(
    client, pending_return, test_session_factory, case
):
    event, candidates = pending_return
    item = choice(candidates, [3, 2])
    if case == "too_few":
        item["allocations"][1]["quantity"] = 1
    elif case == "too_many":
        item["allocations"][1]["quantity"] = 3
    elif case == "lot_limit":
        item["allocations"][0]["quantity"] = 4
        item["allocations"][1]["quantity"] = 1
    elif case == "wrong_pair":
        receipt = (
            await client.get(f"{API}/documents/{candidates[0]['receipt_id']}")
        ).json()
        item["allocations"][0]["sale_line_id"] = receipt["lines"][0]["id"]
    else:
        item["line"] = 2
    failed = await retry(client, event, [item])
    assert failed["status"] == "review" and failed["reason"]
    assert failed["problem_line"] == item["line"]
    assert failed["document_id"] is None and failed["retried_by"] is not None
    await assert_no_return(client, test_session_factory)


async def test_explicit_choices_reserve_before_automatic_lines(
    client, return_stock, evotor
):
    await cash(client, evotor, "sale", 5)
    event = await cash(
        client,
        evotor,
        "return",
        sale="sale",
        lines=[
            dict(product_code="cash", quantity=2),
            dict(product_code="cash", quantity=3),
        ],
    )
    options = (await detail(client, event))["return_options"]
    assert options[0]["candidates"] == options[1]["candidates"]
    # Reserve all of A for the second line; the first line can then use only B.
    result = await retry(
        client, event, [choice(options[1]["candidates"][:1], [3], line=2)]
    )
    assert result["status"] == "posted", result
    doc = (await client.get(f"{API}/documents/{result['document_id']}")).json()
    assert len(doc["lines"]) == 2
    printed = (
        await client.get(f"{API}/documents/{result['document_id']}/print")
    ).json()
    assert [(r["series"], r["quantity"]) for r in printed["lines"]] == [
        ("Б", 2),
        ("А", 3),
    ]
    assert await balance(client) == (7, 2)


@pytest.mark.parametrize("explicit_first", [False, True])
async def test_lines_cannot_share_returned_units(
    client, return_stock, evotor, test_session_factory, explicit_first
):
    await cash(client, evotor, "sale", 5)
    event = await cash(
        client,
        evotor,
        "return",
        sale="sale",
        lines=[dict(product_code="cash", quantity=3)] * 2,
    )
    candidates = (await detail(client, event))["return_options"][0]["candidates"]
    commands = [choice(candidates[:1], [3], line=2)]
    if explicit_first:
        commands.insert(0, choice(candidates[:1], [3]))
    result = await retry(client, event, commands)
    assert result["status"] == "review" and result["reason"]
    assert result["problem_line"] == (2 if explicit_first else 1)
    await assert_no_return(client, test_session_factory)


async def test_foreign_sale_is_rejected(
    client, pending_return, evotor, test_session_factory
):
    event, candidates = pending_return
    # A different sale of the same product and B lot must not be usable as a basis.
    await cash(client, evotor, "other-sale")
    other = await cash(client, evotor, "other-return", 2, sale="other-sale")
    foreign = (await detail(client, other))["return_options"][0]["candidates"][0]
    command = choice(candidates, [3, 2])
    command["allocations"][1]["sale_line_id"] = foreign["sale_line_id"]
    failed = await retry(client, event, [command])
    assert failed["status"] == "review" and failed["problem_line"] == 1
    assert await balance(client) == (1, 1)
    async with test_session_factory() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(Document)
                .where(Document.kind == "customer_return")
            )
            == 0
        )


async def test_foreign_product_is_rejected(
    client, pending_return, evotor, test_session_factory
):
    _, candidates = pending_return
    # A valid original sale pair must also match the product in the PAYBACK line.
    await login(client, "manager", "test-key")
    from tests.integration.receipt_examples import PRODUCT

    product = await client.post(
        API + "/products", json=PRODUCT | {"name": "Другой товар"}
    )
    assert product.status_code == 201
    await login(client, "pharm", "pharm-pass")
    assert (
        await client.post(
            API + "/product-codes",
            json=dict(source="cash", code="other", product_id=product.json()["id"]),
        )
    ).status_code == 200
    other_product = await cash(
        client,
        evotor,
        "other-product",
        sale="sale",
        lines=[dict(product_code="other", quantity=5)],
    )
    assert (await detail(client, other_product))["return_options"][0][
        "candidates"
    ] == []
    failed = await retry(client, other_product, [choice(candidates, [3, 2])])
    assert failed["status"] == "review" and failed["problem_line"] == 1
    await assert_no_return(client, test_session_factory)


@pytest.mark.parametrize("same_event", [False, True])
async def test_concurrent_retries_for_last_unit(
    client, return_stock, evotor, monkeypatch, same_event
):
    await cash(client, evotor, "sale", 5)
    first = await cash(client, evotor, "first", sale="sale")
    second = first if same_event else await cash(client, evotor, "second", sale="sale")
    candidates = (await detail(client, first))["return_options"][0]["candidates"]
    previous = await cash(client, evotor, "previous", 4, sale="sale")
    assert (await retry(client, previous, [choice(candidates, [2, 2])]))[
        "status"
    ] == "posted"
    assert [
        (c["returned"], c["remaining"])
        for c in (await detail(client, first))["return_options"][0]["candidates"]
    ] == [(2, 1)]
    barrier = asyncio.Barrier(2)
    original = StockRepository.settings

    async def synchronized_settings(self, *, lock=False):
        if lock:
            await barrier.wait()
        return await original(self, lock=lock)

    command = [choice(candidates[:1], [1])]
    with monkeypatch.context() as patch:
        patch.setattr(StockRepository, "settings", synchronized_settings)
        async with asyncio.timeout(10):
            a, b = await asyncio.gather(
                retry(client, first, command), retry(client, second, command)
            )
    if same_event:
        assert a == b and a["status"] == "posted"
    else:
        assert sorted([a["status"], b["status"]]) == ["posted", "review"]
        loser = a if a["status"] == "review" else b
        assert loser["reason"] and loser["problem_line"] == 1
    assert await balance(client) == (7, 2)
    assert (
        len(
            (
                await client.get(API + "/documents", params={"kind": "customer_return"})
            ).json()
        )
        == 2
    )


async def test_return_savepoint_rolls_back_written_movements(
    client, pending_return, test_session_factory, monkeypatch
):
    event, candidates = pending_return
    original = StockRepository.record_movements

    async def fail_after_write(self, entries):
        await original(self, entries)
        raise AppError("stock_operation", "Проверка отката после записи", "1")

    command = [choice(candidates, [3, 2])]
    with monkeypatch.context() as patch:
        patch.setattr(StockRepository, "record_movements", fail_after_write)
        failed = await retry(client, event, command)
    assert failed["status"] == "review" and failed["problem_line"] == 1
    assert failed["reason"] == "Проверка отката после записи"
    await assert_no_return(client, test_session_factory)
    assert (await retry(client, event, command))["status"] == "posted"


async def test_options_are_read_only_and_follow_permissions(
    client, pending_return, test_session_factory
):
    event, candidates = pending_return
    before = await detail(client, event)
    assert await detail(client, event) == before
    await login(client, "manager", "test-key")
    assert await detail(client, event) == before
    response = await client.post(
        f"{API}/cash-events/{event['id']}/retry",
        json={"choices": [choice(candidates, [3, 2])]},
    )
    assert response.status_code == 403
    assert await detail(client, event) == before
    await assert_no_return(client, test_session_factory)
    client.cookies.clear()
    assert (await client.get(f"{API}/cash-events/{event['id']}")).status_code == 401
    assert (
        await client.post(f"{API}/cash-events/{event['id']}/retry")
    ).status_code == 401


async def test_options_for_early_and_unknown_code_return(client, return_stock, evotor):
    early = await cash(client, evotor, "early", 5, sale="sale")
    before = await detail(client, early)
    assert before["return_options"] == [] and before["reason"]
    sale = await cash(client, evotor, "sale", 5)
    assert (await detail(client, sale))["return_options"] == []
    assert len((await detail(client, early))["return_options"][0]["candidates"]) == 2
    unknown = await cash(
        client,
        evotor,
        "unknown",
        sale="sale",
        lines=[
            dict(product_code="unknown", quantity=1),
            dict(product_code="cash", quantity=1),
        ],
    )
    before = await detail(client, unknown)
    assert before["problem_line"] == 1 and before["reason"]
    assert [o["line"] for o in before["return_options"]] == [2]
    product_id, _ = return_stock
    assert (
        await client.post(
            API + "/product-codes",
            json=dict(source="cash", code="unknown", product_id=product_id),
        )
    ).status_code == 200
    options = (await detail(client, unknown))["return_options"]
    assert [o["line"] for o in options] == [1, 2]
    result = await retry(
        client, unknown, [choice(o["candidates"][:1], [1], o["line"]) for o in options]
    )
    assert result["status"] == "posted"
    assert (await detail(client, unknown))["payload"] == before["payload"]


async def test_manual_choices_rejected_for_sell(client, return_stock, evotor):
    sale = await cash(client, evotor, "sale", 5)
    pending = await cash(client, evotor, "return", 5, sale="sale")
    candidates = (await detail(client, pending))["return_options"][0]["candidates"]
    sell = await cash(client, evotor, "short-sell", 3)
    assert sell["status"] == "review"
    result = await retry(client, sell, [choice(candidates, [1, 2])])
    assert result["status"] == "review" and result["reason"]
    assert (await detail(client, sell))["return_options"] == []
    assert (await detail(client, sale))["return_options"] == []
    assert await balance(client) == (2, 2)


async def test_marked_return_rejects_split_but_keeps_code_path(
    client, marked_catalog, headers, simulator, evotor
):
    from tests.integration.test_stock_operations import marked_receipt

    assert (
        await client.post(
            API + "/product-codes",
            json=dict(source="cash", code="cash", product_id=marked_catalog),
        )
    ).status_code == 200
    _, codes = await marked_receipt(client, headers, "marked", 1, "r", True)
    early = await cash(client, evotor, "early", codes=codes, sale="sale")
    sale = await cash(client, evotor, "sale", codes=codes)
    assert sale["status"] == "posted"
    assert (await detail(client, early))["return_options"] == []
    printed = (await client.get(f"{API}/documents/{sale['document_id']}/print")).json()
    row = printed["lines"][0]
    failed = await retry(
        client,
        early,
        [choice([dict(sale_line_id=row["line_id"], lot_id=row["lot_id"])], [1])],
    )
    assert failed["status"] == "review" and failed["problem_line"] == 1
    assert await balance(client) == (0, 0)
    response = await client.post(f"{API}/cash-events/{early['id']}/retry")
    assert response.status_code == 200 and response.json()["status"] == "posted"
    assert await balance(client) == (1, 0)


async def test_candidates_distinguish_repeated_sale_lines(client, return_stock, evotor):
    await cash(
        client,
        evotor,
        "sale",
        lines=[
            dict(product_code="cash", quantity=2),
            dict(product_code="cash", quantity=3),
        ],
    )
    event = await cash(client, evotor, "return", 5, sale="sale")
    candidates = (await detail(client, event))["return_options"][0]["candidates"]
    assert [(c["series"], c["sold"]) for c in candidates] == [
        ("А", 2),
        ("А", 1),
        ("Б", 2),
    ]
    assert candidates[0]["lot_id"] == candidates[1]["lot_id"]
    assert candidates[0]["sale_line_id"] != candidates[1]["sale_line_id"]
    assert (await retry(client, event, [choice(candidates, [2, 1, 2])]))[
        "status"
    ] == "posted"
    assert await balance(client) == (7, 2)


async def test_repeated_movement_pair_is_grouped_and_consumed_by_id(
    client, return_stock, evotor, test_session_factory
):
    sale = await cash(client, evotor, "sale", 5)
    history = (await client.get(API + "/stock/movements")).json()
    expense = next(
        m
        for m in history
        if m["document_id"] == sale["document_id"] and m["delta"] == -3
    )
    # Simulate persisted sale data containing two movements of the same pair.
    # The HTTP commands below still obtain every choice ID from return_options.
    async with test_session_factory() as session, session.begin():
        movement = await session.get(StockMovement, expense["id"])
        movement.delta = -1
        session.add(
            StockMovement(
                line_id=movement.line_id,
                lot_id=movement.lot_id,
                zone=movement.zone,
                delta=-2,
            )
        )
    first = await cash(client, evotor, "first", 2, sale="sale")
    candidates = (await detail(client, first))["return_options"][0]["candidates"]
    assert [(c["sold"], c["remaining"]) for c in candidates] == [(3, 3), (2, 2)]
    result = await retry(client, first, [choice(candidates[:1], [2])])
    assert result["status"] == "posted"
    history = (
        await client.get(
            API + "/stock/movements", params={"lot_id": candidates[0]["lot_id"]}
        )
    ).json()
    expenses = [m for m in history if m["document_id"] == sale["document_id"]]
    returns = [m for m in history if m["document_id"] == result["document_id"]]
    assert [(m["delta"], m["base_movement_id"]) for m in returns] == [
        (1, expenses[0]["id"]),
        (1, expenses[1]["id"]),
    ]
    last = await cash(client, evotor, "last", 3, sale="sale")
    candidates = (await detail(client, last))["return_options"][0]["candidates"]
    assert [(c["sold"], c["returned"], c["remaining"]) for c in candidates] == [
        (3, 2, 1),
        (2, 0, 2),
    ]
    assert (await retry(client, last, [choice(candidates, [1, 2])]))[
        "status"
    ] == "posted"
    assert await balance(client) == (7, 2)


async def test_return_openapi_contract(client):
    from app.cash.schemas import Retry

    response = await client.get("/openapi.json")
    assert response.status_code == 200
    spec = response.json()
    schemas = spec["components"]["schemas"]

    def resolved(schema):
        while "$ref" in schema:
            schema = schemas[schema["$ref"].rsplit("/", 1)[1]]
        return schema

    command = spec["paths"][API + "/cash-events/{event_id}/retry"]["post"]
    assert not command["requestBody"].get("required", False)
    assert schemas["EventDetail"]["properties"]["return_options"]["items"][
        "$ref"
    ].endswith("/ReturnOptions")
    assert schemas["ReturnOptions"]["properties"]["candidates"]["items"][
        "$ref"
    ].endswith("/ReturnCandidate")
    assert set(schemas["ReturnCandidate"]["required"]) == {
        "sale_line_id",
        "lot_id",
        "series",
        "expiry",
        "receipt_id",
        "sold",
        "returned",
        "remaining",
    }
    variants = resolved(schemas["Retry"]["properties"]["choices"]["items"])["anyOf"]
    assert {v["$ref"].rsplit("/", 1)[1] for v in variants} == {
        "ReturnChoice",
        "SplitReturnChoice",
    }
    for model in ("Retry", "ReturnChoice", "SplitReturnChoice", "ReturnAllocation"):
        assert schemas[model]["additionalProperties"] is False
    assert schemas["SplitReturnChoice"]["properties"]["allocations"]["minItems"] == 1
    quantity = resolved(schemas["ReturnAllocation"]["properties"]["quantity"])
    assert quantity["type"] == "integer" and quantity["exclusiveMinimum"] == 0
    for example in schemas["Retry"]["examples"]:
        assert Retry.model_validate(example).model_dump() == example
