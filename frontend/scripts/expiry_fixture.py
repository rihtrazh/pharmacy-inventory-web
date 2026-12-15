"""Seed dated receipts through API before restoring the browser test clock."""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.core import dates


async def prepare_expired(client, supplier_id):
    previous_clock = dates.warehouse_now
    dates.warehouse_now = lambda: datetime(
        2026, 12, 1, 12, tzinfo=ZoneInfo("Europe/Moscow")
    )

    async def call(method, path, **kwargs):
        response = await client.request(method, "/api/v1" + path, **kwargs)
        response.raise_for_status()
        return response.json()

    try:
        for browser in ["chromium", "webkit"]:
            name = "expired-" + browser
            await call(
                "POST",
                "/auth/login",
                json={"login": "manager", "password": "manager-test"},
            )
            product = await call(
                "POST",
                "/products",
                json={
                    "name": name,
                    "packaging": "1 шт.",
                    "manufacturer": "Учебный производитель",
                    "tracking": "series_expiry",
                    "marked": False,
                },
            )
            await call(
                "POST", "/auth/login", json={"login": "pharm", "password": "pharm-test"}
            )
            await call(
                "POST",
                "/product-codes",
                json={
                    "supplier_id": supplier_id,
                    "code": name,
                    "product_id": product["id"],
                },
            )
            xml = (
                Path("demo/invoices/plain.xml")
                .read_text()
                .replace("<НомерДок>00017</НомерДок>", f"<НомерДок>{name}</НомерДок>")
                .replace("00042", name)
                .replace("06.12.2026", "01.12.2026")
                .replace(
                    "<Серии/>",
                    "<Серии><Серия><СерияТовара>СТ</СерияТовара><СрокГодностиТовара>10.12.2026</СрокГодностиТовара></Серия></Серии>",
                )
            )
            imported = await call(
                "POST",
                "/receipts/import",
                content=xml.encode(),
                headers={"Content-Type": "application/xml"},
            )
            doc = await call("GET", f"/documents/{imported['id']}")
            checked = await call(
                "PUT",
                f"/receipts/{doc['id']}/checks",
                json={
                    "revision": doc["revision"],
                    "lines": [
                        {
                            "line_id": doc["lines"][0]["id"],
                            "presented": 3,
                            "accepted": 3,
                            "lots": [
                                {"number": "СТ", "expiry": "2026-12-10", "accepted": 3}
                            ],
                        }
                    ],
                },
            )
            await call(
                "POST",
                f"/receipts/{doc['id']}/post",
                json={"revision": checked["revision"]},
            )
    finally:
        dates.warehouse_now = previous_clock
