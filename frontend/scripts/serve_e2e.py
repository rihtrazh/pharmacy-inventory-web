"""Disposable PostgreSQL schema and real FastAPI for browser tests only."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from uuid import uuid4

os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5434/app_test_db"
)
os.environ["APP_ORIGIN"] = "http://localhost:3100"
os.environ["EVOTOR_API_KEY"] = "browser-tests-evotor-key-0000000000"
os.environ["MDLP_API_KEY"] = "browser-tests-mdlp-key-000000000000"
os.environ["MDLP_SIMULATOR_URL"] = "http://127.0.0.1:8101"
os.environ["SESSION_SECRET"] = "browser-tests-only-not-a-deployment-secret"

from datetime import datetime
from zoneinfo import ZoneInfo

import uvicorn
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core import dates
from app.db.session import get_session
from app.main import app
from app.users.schemas import Login
from app.users.service import bootstrap_manager

dates.warehouse_now = lambda: datetime(
    2026, 12, 11, 12, tzinfo=ZoneInfo("Europe/Moscow")
)

url = make_url(os.environ["DATABASE_URL"])
if (
    url.database != "app_test_db"
    or url.username != "test"
    or url.host not in {"localhost", "127.0.0.1"}
):
    raise RuntimeError("Browser tests require local test/app_test_db")
schema = "browser_test_" + uuid4().hex


def engine():
    return create_async_engine(
        url, connect_args={"server_settings": {"search_path": schema}}
    )


async def prepare():
    db = engine()
    async with db.begin() as conn:
        await conn.execute(text(f"CREATE SCHEMA {schema}"))

        def upgrade(connection):
            config = Config("alembic.ini")
            config.attributes["connection"] = connection
            command.upgrade(config, "head")

        await conn.run_sync(upgrade)
    sessions = async_sessionmaker(db, expire_on_commit=False)

    async def session_override():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    async with sessions() as session:
        await bootstrap_manager(
            session,
            Login(login="manager", password="manager-test"),
            "Руководитель теста",
        )
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://localhost:3100",
        headers={"Origin": "http://localhost:3100", "X-CSRF-Protection": "1"},
    ) as client:
        response = await client.post(
            "/api/v1/auth/login", json={"login": "manager", "password": "manager-test"}
        )
        response.raise_for_status()
        response = await client.put(
            "/api/v1/settings",
            json={"mdlp_recipient_id": "demo-point", "expiry_warning_days": 30},
        )
        response.raise_for_status()
        response = await client.post(
            "/api/v1/users",
            json={
                "login": "pharm",
                "password": "pharm-test",
                "name": "Фармацевт теста",
                "role": "pharmacist",
            },
        )
        response.raise_for_status()
        for i in range(105):
            response = await client.post(
                "/api/v1/products",
                json={
                    "name": f"Товар {i:03d}",
                    "packaging": "1 шт.",
                    "manufacturer": "Учебный производитель",
                    "tracking": "plain",
                    "marked": False,
                },
            )
            response.raise_for_status()
        supplier = await client.post(
            "/api/v1/suppliers",
            json={
                "name": "Учебный поставщик",
                "inn": "0000000017",
                "mdlp_sender_id": "demo-sender",
            },
        )
        supplier.raise_for_status()
        cards = (await client.get("/api/v1/products?limit=1")).json()
        response = await client.post(
            "/api/v1/auth/login", json={"login": "pharm", "password": "pharm-test"}
        )
        response.raise_for_status()
        response = await client.post(
            "/api/v1/product-codes",
            json={
                "supplier_id": supplier.json()["id"],
                "product_id": cards[0]["id"],
                "code": "00042",
            },
        )
        response.raise_for_status()
        receipt = await client.post(
            "/api/v1/receipts/import",
            content=Path("demo/invoices/plain.xml").read_bytes(),
            headers={"Content-Type": "application/xml"},
        )
        receipt.raise_for_status()
        doc_id = receipt.json()["id"]
        draft = (await client.get(f"/api/v1/documents/{doc_id}")).json()
        checked = await client.put(
            f"/api/v1/receipts/{doc_id}/checks",
            json={
                "revision": draft["revision"],
                "lines": [
                    {
                        "line_id": line["id"],
                        "presented": line["declared"],
                        "accepted": line["declared"],
                    }
                    for line in draft["lines"]
                ],
            },
        )
        checked.raise_for_status()
        response = await client.post(
            f"/api/v1/receipts/{doc_id}/post",
            json={"revision": checked.json()["revision"]},
        )
        response.raise_for_status()
        from frontend.scripts.expiry_fixture import prepare_expired

        await prepare_expired(client, supplier.json()["id"])
    app.dependency_overrides.clear()
    await db.dispose()


async def cleanup():
    db = engine()
    async with db.begin() as conn:
        await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
    await db.dispose()


if __name__ == "__main__":
    runtime = tempfile.TemporaryDirectory(prefix="vkr-browser-")
    os.environ["MDLP_SIMULATOR_DB"] = str(Path(runtime.name) / "mdlp.sqlite3")
    manifest = Path("frontend/.e2e-runtime.json")
    manifest.write_text(json.dumps({"mdlp_db": os.environ["MDLP_SIMULATOR_DB"]}))
    simulator = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "simulators.mdlp:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8101",
            "--log-level",
            "warning",
        ]
    )
    try:
        for _attempt in range(100):
            try:
                urllib.request.urlopen(
                    "http://127.0.0.1:8101/openapi.json", timeout=1
                ).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Browser MDLP simulator did not start")
        asyncio.run(prepare())
        db = engine()
        sessions = async_sessionmaker(db, expire_on_commit=False)

        async def session_override():
            async with sessions() as session:
                yield session

        app.dependency_overrides[get_session] = session_override
        uvicorn.run(app, host="127.0.0.1", port=8100, log_level="warning")
    finally:
        simulator.terminate()
        simulator.wait(timeout=10)
        manifest.unlink(missing_ok=True)
        runtime.cleanup()
        asyncio.run(cleanup())
