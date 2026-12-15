from uuid import UUID

from simulators.mdlp import decide
from tests.integration.marked_examples import (
    CODES,
    FOREIGN,
    NOTIFICATION,
    URL,
    get_draft,
    physical_line,
    post,
    save,
)
from tests.integration.receipt_examples import API, login
from tests.integration.report_examples import at, csv_rows
from tests.integration.test_stock_operations import (
    balance,
    cash,
    manual,
    marked_receipt,
)


async def test_d08(client, marked_catalog, headers, simulator, evotor, monkeypatch):
    await login(client, "manager", "test-key")
    cards = (await client.get(API + "/products")).json()
    card = next(p for p in cards if p["id"] == marked_catalog)
    body = {k: v for k, v in card.items() if k != "id"} | {
        "name": "Парацетамол Д-08",
        "target_stock": 40,
    }
    assert (
        await client.put(f"{API}/products/{marked_catalog}", json=body)
    ).status_code == 200
    await login(client, "pharm", "pharm-pass")
    await client.post(
        API + "/product-codes",
        json=dict(source="cash", code="cash", product_id=marked_catalog),
    )
    at(monkeypatch, "2026-11-15T12:00:00+03:00")
    initial, codes = await marked_receipt(
        client, headers, "prior", 24, "p", True, invoice_date="2026-11-15"
    )
    lot = initial["lines"][0]["lots"][0]["id"]
    assert (await manual(client, "transfers", lot, 5, codes[:5], to_zone="quarantine"))[
        1
    ].status_code == 200
    await marked_receipt(
        client, headers, "pending", 2, "q", False, invoice_date="2026-11-15"
    )
    at(monkeypatch, "2026-12-07T12:00:00+03:00")
    draft = await get_draft(client)
    assert (
        await client.post(URL, headers=headers, json=NOTIFICATION)
    ).status_code == 200
    checked = await save(client, draft, physical_line(draft["lines"][0]))
    assert checked.status_code == 200

    async def checkpoint(on_hand, available, required, *, posted=True):
        assert await balance(client) == (on_hand, available)
        detail = (
            await client.get(
                f"{API}/stock/balances/{marked_catalog}", params={"limit": 100}
            )
        ).json()
        assert (detail["on_hand"], detail["available"]) == (on_hand, available)
        assert len(detail["positions"]) == on_hand
        assert (
            sum(
                r["quantity"]
                for r in detail["positions"]
                if not r["unavailable_reasons"]
            )
            == available
        )
        rows = csv_rows(await client.get(API + "/reports/replenishment.csv"))
        assert len(rows) == 2 and rows[1][-3:] == ["40", str(available), str(required)]
        await login(client, "manager", "test-key")
        accounting = csv_rows(
            await client.get(
                API + "/reports/accounting.csv",
                params={"date_from": "2026-12-01", "date_to": "2026-12-31"},
            )
        )
        assert len(accounting) == (2 if posted else 1)
        if posted:
            assert accounting[1][4] == "Д-08"
            assert accounting[1][-3:] == ["9", "100,0000", "900,00"]
        await login(client, "pharm", "pharm-pass")

    await checkpoint(26, 19, 21, posted=False)
    assert (await post(client, checked.json())).status_code == 200
    doc_id = draft["id"]
    await checkpoint(35, 19, 21)
    acts = (
        await client.get(
            API + "/documents",
            params={"kind": "discrepancy", "base_document_id": doc_id},
        )
    ).json()
    assert len(acts) == 1
    act = (await client.get(f"{API}/documents/{acts[0]['id']}/print")).json()
    assert act["lines"][0]["missing_sgtins"] == [CODES[9]]
    assert any(
        s["sgtin"] == FOREIGN and s["result"] == "rejected"
        for s in act["lines"][0]["scans"]
    )
    sent = (await client.post(f"{API}/receipts/{doc_id}/send-701")).json()
    assert (await simulator.get("/701/" + sent["attempt_key"])).json()[
        "sgtins"
    ] == CODES[:9]
    answer = decide(UUID(sent["attempt_key"]), "confirmed", None).model_dump(
        mode="json"
    )
    first_callback = None
    for _ in range(2):
        callback = await client.post(
            API + "/integrations/mdlp/receipts", headers=headers, json=answer
        )
        assert callback.status_code == 200
        if first_callback is None:
            first_callback = callback.json()
        assert callback.json() == first_callback
        await checkpoint(35, 28, 12)
    sale = await cash(client, evotor, "d08-sale", codes=CODES[:1])
    assert sale["status"] == "posted"
    await checkpoint(34, 27, 13)
    assert await cash(client, evotor, "d08-sale", codes=CODES[:1]) == sale
    await checkpoint(34, 27, 13)
    returned = await cash(client, evotor, "d08-back", codes=CODES[:1], sale="d08-sale")
    assert returned["status"] == "posted"
    await checkpoint(35, 27, 13)
    assert (
        await cash(client, evotor, "d08-back", codes=CODES[:1], sale="d08-sale")
        == returned
    )
    await checkpoint(35, 27, 13)
    doc = (await client.get(f"{API}/documents/{doc_id}")).json()
    lot = doc["lines"][0]["lots"][0]["id"]
    assert (
        await manual(
            client,
            "transfers",
            lot,
            codes=CODES[:1],
            from_zone="quarantine",
            to_zone="main",
        )
    )[1].status_code == 409
    assert (
        await manual(
            client,
            "supplier-returns",
            lot,
            codes=CODES[:1],
            from_zone="quarantine",
            receipt_id=doc_id,
        )
    )[1].status_code == 200
    await checkpoint(34, 27, 13)
    history = (
        await client.get(API + "/stock/movements", params={"sgtin": CODES[0]})
    ).json()
    assert [r["delta"] for r in history] == [1, -1, 1, -1]
    assert history[2]["base_movement_id"] == history[1]["id"]
    assert {r["lot_id"] for r in history} == {lot}
    assert history[0]["document_id"] == doc_id
    for code in (CODES[9], FOREIGN):
        assert (
            await client.get(API + "/stock/movements", params={"sgtin": code})
        ).json() == []
