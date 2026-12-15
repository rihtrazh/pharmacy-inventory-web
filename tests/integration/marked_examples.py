import json
from xml.etree import ElementTree as ET

from tests.integration.receipt_examples import API, INVOICES, upload

XML = (INVOICES / "d08.xml").read_bytes()
CODES = [entry.text for entry in ET.fromstring(XML).findall(".//ЗначениеКиз")]
FOREIGN = CODES[-1][:-2] + "11"
GTIN = CODES[0][:14]
LOT = {"number": "Д08-А", "expiry": "2030-12-31", "accepted": 9}


async def get_draft(client, xml=XML):
    response = await upload(client, xml)
    assert response.status_code == 200, response.text
    return (await client.get(f"{API}/documents/{response.json()['id']}")).json()


def physical_line(line):
    return json.loads((INVOICES / "d08-check.json").read_text()) | {
        "line_id": line["id"]
    }


async def save(client, doc, *lines):
    return await client.put(
        f"{API}/receipts/{doc['id']}/checks",
        json={"revision": doc["revision"], "lines": lines},
    )


NOTIFICATION = json.loads((INVOICES / "d08-601.json").read_text())
URL = f"{API}/integrations/mdlp/notifications"


async def post(client, doc):
    return await client.post(
        f"{API}/receipts/{doc['id']}/post", json={"revision": doc["revision"]}
    )
