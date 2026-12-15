import csv
import io
from datetime import datetime

from app.core import dates
from tests.integration.marked_examples import post
from tests.integration.receipt_examples import API, XML, check_payload, upload


def at(monkeypatch, instant):
    monkeypatch.setattr(dates, "warehouse_now", lambda: datetime.fromisoformat(instant))


def csv_rows(response):
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment;" in response.headers["content-disposition"]
    return list(
        csv.reader(io.StringIO(response.content.decode("utf-8-sig")), delimiter=";")
    )


async def additional_receipt(client, number, *, price="1.2349"):
    raw = XML.replace(b">00017<", f">{number}<".encode()).replace(
        b">1.2349<", f">{price}<".encode()
    )
    uploaded = await upload(client, raw)
    assert uploaded.status_code == 200, uploaded.text
    doc = (await client.get(f"{API}/documents/{uploaded.json()['id']}")).json()
    checked = await client.put(
        f"{API}/receipts/{doc['id']}/checks", json=check_payload(doc)
    )
    assert checked.status_code == 200, checked.text
    assert (await post(client, checked.json())).status_code == 200
    return (await client.get(f"{API}/documents/{doc['id']}")).json()
