from tests.integration.receipt_examples import API, PRODUCT, login
from tests.integration.report_examples import csv_rows
from tests.integration.test_stock_operations import plain_receipt


async def test_targets_roles_and_csv(client, catalog_ids):
    receipt = await plain_receipt(client, catalog_ids)
    await login(client, "manager", "test-key")
    product_id = catalog_ids["product_id"]
    name = 'Футляр; "синий"\nновая строка'
    assert (
        await client.put(
            f"{API}/products/{product_id}",
            json=PRODUCT | {"target_stock": 40, "name": name},
        )
    ).status_code == 200
    empty_id = None
    for norm, archived in [(40, False), (None, False), (0, False), (40, True)]:
        created = await client.post(
            API + "/products", json=PRODUCT | {"target_stock": norm}
        )
        assert created.status_code == 201
        if norm == 40 and not archived:
            empty_id = created.json()["id"]
        if archived:
            assert (
                await client.put(
                    f"{API}/products/{created.json()['id']}",
                    json=PRODUCT | {"target_stock": norm, "archived": True},
                )
            ).status_code == 200
    before = (await client.get(API + "/documents")).json()
    for user, password in [("manager", "test-key"), ("pharm", "pharm-pass")]:
        await login(client, user, password)
        rows = (await client.get(API + "/reports/replenishment")).json()
        assert {r["product_id"]: r["required"] for r in rows} == {
            product_id: 37,
            empty_id: 40,
        }
        parsed = csv_rows(await client.get(API + "/reports/replenishment.csv"))
        assert parsed[1:] == [
            [
                str(r[k])
                for k in (
                    "product_id",
                    "name",
                    "packaging",
                    "target_stock",
                    "available",
                    "required",
                )
            ]
            for r in rows
        ]
    assert (await client.get(API + "/documents")).json() == before
    assert (await client.get(f"{API}/documents/{receipt['id']}")).json() == receipt
    await login(client, "manager", "test-key")
    for norm in (3, 2):
        assert (
            await client.put(
                f"{API}/products/{product_id}", json=PRODUCT | {"target_stock": norm}
            )
        ).status_code == 200
        assert [
            r["product_id"]
            for r in (await client.get(API + "/reports/replenishment")).json()
        ] == [empty_id]
