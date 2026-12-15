"""Exercise the exact demo runner against real API, PostgreSQL and MDLP simulator."""

import asyncio
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from demo import runner


async def test_demo_seed_resume_and_full_scenario(
    client, test_session_factory, headers, evotor, simulator, tmp_path, monkeypatch
):
    from app.users.schemas import Login
    from app.users.service import bootstrap_manager

    async with test_session_factory() as session:
        await bootstrap_manager(
            session,
            Login(login="manager", password="manager-demo"),
            "Учебный руководитель",
        )
    monkeypatch.setattr(runner, "STATE", tmp_path / "state.json")
    monkeypatch.setenv("MDLP_API_KEY", headers["X-MDLP-Key"])
    monkeypatch.setenv("EVOTOR_API_KEY", evotor["X-Evotor-Key"])
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    state = {"day": today.isoformat(), "expiry": f"{today.year + 4}-12-31"}
    loop = asyncio.get_running_loop()
    callbacks = []

    class Bridge:
        def request(self, method, path, **kwargs):
            if method == "POST" and path == "/api/v1/integrations/mdlp/receipts":
                callbacks.append(kwargs["json"])
            return asyncio.run_coroutine_threadsafe(
                client.request(method, path, **kwargs), loop
            ).result(timeout=30)

        def post(self, path, **kwargs):
            return self.request("POST", path, **kwargs)

    demo = runner.Demo(Bridge(), state)
    real_receipt = demo.receipt

    def interrupted(number, *args):
        if number == "ДЕМО-ОЖИДАНИЕ":
            raise RuntimeError("simulated interruption")
        return real_receipt(number, *args)

    monkeypatch.setattr(demo, "receipt", interrupted)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        await asyncio.to_thread(demo.seed)
    # Resume with checkpoint file, including the already-posted quarantine transfer.
    demo = runner.Demo(Bridge(), json.loads(runner.STATE.read_text()))
    await asyncio.to_thread(demo.seed)
    # Retry after the example receipt was posted but before its ID was saved.
    assortment_id = demo.state.pop("assortment_receipt")
    documents = await asyncio.to_thread(demo.collection, "/documents")
    await asyncio.to_thread(demo.seed)
    assert demo.state["assortment_receipt"] == assortment_id
    assert await asyncio.to_thread(demo.collection, "/documents") == documents
    assortment = await asyncio.to_thread(demo.document, assortment_id)
    assert assortment["status"] == "posted"
    assert len(assortment["lines"]) == 8
    for line in assortment["lines"]:
        balance = await asyncio.to_thread(
            demo.call, "GET", f"/stock/balances/{line['product_id']}"
        )
        assert balance["on_hand"] == balance["available"] == line["declared"]
    warnings = await asyncio.to_thread(demo.call, "GET", "/stock/expiring?mode=warning")
    assert len(warnings) == 1
    assert warnings[0]["product_id"] != demo.state["product"]
    await asyncio.to_thread(demo.checkpoint, 26, 19, 21)
    await asyncio.to_thread(demo.workshop)
    workshop_documents = await asyncio.to_thread(demo.collection, "/documents")
    await asyncio.to_thread(demo.workshop)
    assert await asyncio.to_thread(demo.collection, "/documents") == workshop_documents
    for code in ("demo-workshop-plain", "demo-workshop-expiry"):
        balance = await asyncio.to_thread(
            demo.call, "GET", f"/stock/balances/{demo.state[code]['product']}"
        )
        assert balance["on_hand"] == 6
    warnings = await asyncio.to_thread(demo.call, "GET", "/stock/expiring?mode=warning")
    assert any(
        r["product_id"] == demo.state["demo-workshop-expiry"]["product"]
        for r in warnings
    )
    await asyncio.to_thread(demo.checkpoint, 26, 19, 21)
    await asyncio.to_thread(demo.login, "pharm")
    doc = await asyncio.to_thread(demo.document, demo.state["d08"])
    await asyncio.to_thread(demo.check)
    saved = await asyncio.to_thread(demo.document, doc["id"])
    assert saved["lines"][0]["accepted"] == 9
    await asyncio.to_thread(demo.check)
    assert await asyncio.to_thread(demo.document, doc["id"]) == saved
    await asyncio.to_thread(demo.checkpoint, 26, 19, 21)
    result = await client.post(
        f"/api/v1/receipts/{doc['id']}/post",
        json={"revision": saved["revision"]},
    )
    assert result.status_code == 200, result.text
    await asyncio.to_thread(demo.checkpoint, 35, 19, 21)
    await client.post(f"/api/v1/receipts/{doc['id']}/send-701")
    callbacks.clear()
    await asyncio.to_thread(demo.confirm, doc["id"])
    await asyncio.to_thread(demo.checkpoint, 35, 28, 12)
    await asyncio.to_thread(demo.confirm, doc["id"])
    assert len(callbacks) == 2 and callbacks[0] == callbacks[1]
    await asyncio.to_thread(demo.checkpoint, 35, 28, 12)
    await asyncio.to_thread(demo.cash)
    await asyncio.to_thread(demo.cash)
    await asyncio.to_thread(demo.checkpoint, 34, 27, 13)
    await asyncio.to_thread(demo.cash, True)
    await asyncio.to_thread(demo.cash, True)
    await asyncio.to_thread(demo.checkpoint, 35, 27, 13)
    await asyncio.to_thread(demo.supplier_return)
    await asyncio.to_thread(demo.supplier_return)
    await asyncio.to_thread(demo.checkpoint, 34, 27, 13)
    await asyncio.to_thread(demo.seed)
    await asyncio.to_thread(demo.checkpoint, 34, 27, 13)


def test_demo_refuses_working_database(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://demo:fake@localhost:5433/working"
    )
    with pytest.raises(RuntimeError, match="Refusing"):
        runner.require_demo()
