import asyncio
import os
import socket
import subprocess
import sys
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
from pydantic import HttpUrl, SecretStr

from app.core import dates
from app.core.config import settings
from tests.integration.marked_examples import GTIN
from tests.integration.receipt_examples import (
    API,
    PHARM,
    POINT,
    PRODUCT,
    SUPPLIER,
    login,
)


@pytest.fixture
async def catalog_ids(client, manager):
    await login(client, "manager", "test-key")
    assert (await client.put(f"{API}/settings", json=POINT)).status_code == 200
    assert (await client.post(f"{API}/users", json=PHARM)).status_code == 201
    supplier = await client.post(f"{API}/suppliers", json=SUPPLIER)
    product = await client.post(f"{API}/products", json=PRODUCT)
    assert supplier.status_code == product.status_code == 201
    return {
        "supplier_id": supplier.json()["id"],
        "product_id": product.json()["id"],
        "code": "00042",
    }


@pytest.fixture
async def marked_catalog(client, catalog_ids, monkeypatch):
    monkeypatch.setattr(
        dates,
        "warehouse_now",
        lambda: datetime(2026, 12, 7, tzinfo=ZoneInfo("Europe/Moscow")),
    )
    supplier = await client.post(
        f"{API}/suppliers", json=SUPPLIER | {"mdlp_sender_id": "demo-sender"}
    )
    product = await client.post(
        f"{API}/products",
        json=PRODUCT | {"tracking": "medicine", "marked": True, "gtin": GTIN},
    )
    assert supplier.status_code == product.status_code == 201
    await login(client, "pharm", "pharm-pass")
    for code, product_id in [
        ("00008", product.json()["id"]),
        ("00042", catalog_ids["product_id"]),
    ]:
        response = await client.post(
            f"{API}/product-codes",
            json={
                "supplier_id": supplier.json()["id"],
                "product_id": product_id,
                "code": code,
            },
        )
        assert response.status_code == 200
    return product.json()["id"]


@pytest.fixture
def headers(monkeypatch):
    key = "test-mdlp-key-for-the-notifications-endpoint"
    monkeypatch.setattr(settings, "mdlp_api_key", SecretStr(key))
    return {"X-MDLP-Key": key}


@pytest.fixture
async def simulator(tmp_path, monkeypatch):
    monkeypatch.setenv("MDLP_SIMULATOR_DB", str(tmp_path / "messages.sqlite3"))
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        monkeypatch.setattr(settings, "mdlp_simulator_url", HttpUrl(url))
        with subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "simulators.mdlp:app",
                "--fd",
                str(sock.fileno()),
                "--log-level",
                "warning",
            ],
            pass_fds=(sock.fileno(),),
            env=os.environ.copy(),
        ) as process:
            try:
                async with httpx.AsyncClient(
                    base_url=url, timeout=0.3, trust_env=False
                ) as remote:
                    async with asyncio.timeout(10):
                        while process.poll() is None:
                            try:
                                if (
                                    await remote.get("/openapi.json")
                                ).status_code == 200:
                                    break
                            except httpx.TransportError:
                                pass
                            await asyncio.sleep(0.025)
                        else:
                            pytest.fail("Имитатор не запустился.")
                    yield remote
            finally:
                process.terminate()


@pytest.fixture
def evotor(monkeypatch):
    key = "test-dedicated-key-for-evotor-integration"
    monkeypatch.setattr(settings, "evotor_api_key", SecretStr(key))
    return {"X-Evotor-Key": key}
