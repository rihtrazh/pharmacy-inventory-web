from tests.integration.receipt_examples import (
    API,
    PRODUCT,
    SUPPLIER,
    XML,
    check_payload,
    login,
    upload,
)
from tests.integration.test_stock_operations import balance, manual, plain_receipt


async def test_identity_archive_and_historical_print(client, catalog_ids):
    receipt = await plain_receipt(client, catalog_ids)
    product_id, supplier_id = catalog_ids["product_id"], catalog_ids["supplier_id"]
    original = (await client.get(f"{API}/documents/{receipt['id']}/print")).json()
    assert (
        await client.put(f"{API}/products/{product_id}", json=PRODUCT)
    ).status_code == 403
    await login(client, "manager", "test-key")
    for key, value in [
        ("packaging", "2 шт."),
        ("gtin", "04601234567893"),
        ("tracking", "expiry"),
        ("marked", True),
        ("manufacturer", "Другой"),
    ]:
        result = await client.put(
            f"{API}/products/{product_id}", json=PRODUCT | {key: value}
        )
        assert result.status_code == 409 and result.json()["code"] == "catalog_identity"
    assert (
        await client.put(
            f"{API}/products/{product_id}",
            json=PRODUCT | {"name": "Новое имя", "target_stock": 40, "archived": True},
        )
    ).status_code == 200
    assert (
        await client.put(
            f"{API}/suppliers/{supplier_id}",
            json=SUPPLIER | {"name": "Новое имя", "archived": True},
        )
    ).status_code == 200
    assert (
        await client.get(f"{API}/documents/{receipt['id']}/print")
    ).json() == original
    assert (await client.get(API + "/reports/replenishment")).json() == []
    assert await balance(client) == (3, 3)
    await login(client, "pharm", "pharm-pass")
    response = await upload(client, XML.replace(b">00017<", b">00222<"))
    assert (
        response.status_code == 422
    )  # Archived supplier cannot receive another ordinary shipment.
    _, returned = await manual(
        client,
        "supplier-returns",
        receipt["lines"][0]["lots"][0]["id"],
        1,
        receipt_id=receipt["id"],
    )
    assert returned.status_code == 200
    assert await balance(client) == (2, 2)
    await login(client, "manager", "test-key")
    assert (
        await client.put(f"{API}/suppliers/{supplier_id}", json=SUPPLIER)
    ).status_code == 200
    await login(client, "pharm", "pharm-pass")
    uploaded = await upload(client, XML.replace(b">00017<", b">00223<"))
    assert uploaded.status_code == 200
    doc = (await client.get(f"{API}/documents/{uploaded.json()['id']}")).json()
    checked = await client.put(
        f"{API}/receipts/{doc['id']}/checks", json=check_payload(doc)
    )
    assert checked.status_code in (404, 422)


async def test_unused_identity_can_change_but_gtin_stays_unique(client, catalog_ids):
    first = catalog_ids["product_id"]
    data = PRODUCT | {"gtin": "04601234567893", "packaging": "2 шт."}
    assert (await client.put(f"{API}/products/{first}", json=data)).status_code == 200
    assert (await client.put(f"{API}/products/{first}", json=data)).status_code == 200
    second = (await client.post(API + "/products", json=PRODUCT)).json()["id"]
    assert (await client.put(f"{API}/products/{second}", json=data)).status_code == 409
    assert (
        await client.put(f"{API}/products/{first}", json=data | {"target_stock": -1})
    ).status_code == 422
