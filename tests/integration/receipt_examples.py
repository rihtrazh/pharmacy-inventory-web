from pathlib import Path

API = "/api/v1"
INVOICES = Path(__file__).resolve().parents[2] / "demo/invoices"
XML = (INVOICES / "plain.xml").read_bytes()
SUPPLIER = {"name": "Учебный поставщик", "inn": "0000000017"}
PRODUCT = {
    "name": "Футляр",
    "packaging": "1 шт.",
    "manufacturer": "Учебная мастерская",
    "tracking": "plain",
    "marked": False,
}
POINT = {"mdlp_recipient_id": "demo-point", "expiry_warning_days": 30}
PHARM = {
    "login": "pharm",
    "password": "pharm-pass",
    "name": "Анна",
    "role": "pharmacist",
}


async def login(client, login, password):
    response = await client.post(
        f"{API}/auth/login", json={"login": login, "password": password}
    )
    assert response.status_code == 200


async def upload(client, content=XML, path="/receipts/import"):
    return await client.post(
        API + path, content=content, headers={"Content-Type": "application/xml"}
    )


def check_payload(doc):
    return {
        "revision": doc["revision"],
        "lines": [
            {
                "line_id": line["id"],
                "presented": line["declared"],
                "accepted": line["declared"],
            }
            for line in doc["lines"]
        ],
    }
