import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from tests.integration.receipt_examples import API
from tests.integration.test_inventory import close, counted, inventory
from tests.integration.test_stock_operations import balance, marked_receipt


@pytest.fixture
async def test_session_factory(schema_engine, upgrade):
    async with schema_engine.begin() as conn:
        await conn.run_sync(upgrade, "head")
    return async_sessionmaker(schema_engine, expire_on_commit=False)


async def test_receipt_checks_must_not_erase_inventory_discrepancy(
    client, marked_catalog, headers
):
    _, codes = await marked_receipt(client, headers, "review-inventory", 2, "v", False)
    doc = await inventory(client)
    unknown = codes[0][:-2] + "99"
    doc = await counted(
        client,
        doc,
        doc["lines"][0]["id"],
        2,
        "Найдена другая пачка",
        [codes[0], unknown],
    )
    assert doc["lines"][0]["count_extra_sgtins"] == [unknown]
    assert (await close(client, doc)).status_code == 409
    response = await client.put(
        f"{API}/receipts/{doc['id']}/checks",
        json={
            "revision": doc["revision"],
            "lines": [
                {
                    "line_id": doc["lines"][0]["id"],
                    "presented": 1,
                    "accepted": 1,
                    "lots": [
                        {"number": "Д08-А", "expiry": "2030-12-31", "accepted": 1}
                    ],
                    "scans": [{"raw": codes[0], "result": "accepted"}],
                }
            ],
        },
    )
    assert response.status_code == 409, (
        "Сверка поступления должна отклонять ведомость инвентаризации, "
        "не стирая ожидаемые и фактические коды"
    )
    assert response.json()["code"] == "document_state"
    assert (await client.get(f"{API}/documents/{doc['id']}")).json() == doc
    assert (await close(client, doc)).status_code == 409
    assert await balance(client) == (2, 0)

    # Other receipt commands must reject the same foreign document before processing it.
    responses = [
        await client.post(
            f"{API}/receipts/{doc['id']}/replace-file",
            params={"revision": doc["revision"]},
            content=b"invalid XML must not be parsed for an inventory",
            headers={"Content-Type": "application/xml"},
        ),
        await client.post(
            f"{API}/receipts/{doc['id']}/post", json={"revision": doc["revision"]}
        ),
        await client.post(f"{API}/receipts/{doc['id']}/send-701"),
    ]
    for rejected in responses:
        assert rejected.status_code == 409, rejected.text
        assert rejected.json()["code"] == "document_state"
    assert (await client.get(f"{API}/documents/{doc['id']}")).json() == doc
    assert (await close(client, doc)).status_code == 409
    assert await balance(client) == (2, 0)
