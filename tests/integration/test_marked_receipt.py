from xml.etree import ElementTree as ET

import pytest
from sqlalchemy import func, select

from app.documents.models import LineCode
from app.stock.models import StockMovement
from tests.integration.marked_examples import (
    CODES,
    FOREIGN,
    GTIN,
    LOT,
    XML,
    get_draft,
    physical_line,
    save,
)
from tests.integration.receipt_examples import (
    API,
    INVOICES,
    upload,
)


async def test_d08_reconciliation_and_replacement(
    client, marked_catalog, test_session_factory
):
    doc = await get_draft(client)
    line = doc["lines"][0]
    assert line["invoice_marking"] == {"gtin": GTIN, "sgtins": CODES}
    assert line["scans"] == line["missing_sgtins"] == []
    data = physical_line(line)
    data["scans"].append(
        {
            "raw": "]d201" + GTIN + "21" + CODES[0][14:] + "\x1d91abcd",
            "result": "repeat",
        }
    )
    response = await save(client, doc, data)
    assert response.status_code == 200, response.text
    checked = response.json()
    scanned = checked["lines"][0]
    assert scanned["missing_sgtins"] == [CODES[9]]
    assert [
        r["sgtin"] for r in scanned["scans"] if r["lot_id"] == scanned["lots"][0]["id"]
    ] == CODES[:9]
    rejected, repeated = scanned["scans"][-2:]
    assert (
        rejected["sgtin"] == FOREIGN
        and rejected["reason"]
        and rejected["lot_id"] is None
    )
    assert repeated["sgtin"] == CODES[0] and repeated["raw"] == data["scans"][-1]["raw"]
    assert (await client.get(f"{API}/documents/{doc['id']}")).json() == checked
    url = f"/receipts/{doc['id']}"
    blocked = await client.post(
        API + url + "/post", json={"revision": checked["revision"]}
    )
    assert (
        blocked.status_code == 409
        and blocked.json()["code"] == "mdlp_notification_required"
    )
    async with test_session_factory() as session:
        assert (
            await session.scalar(select(func.count()).select_from(StockMovement)) == 0
        )
    assert (await save(client, doc, data)).status_code == 409
    updated = await save(client, checked, data)
    assert updated.status_code == 200
    loaded = await upload(
        client,
        XML.replace(b"100.0000", b"101.0000"),
        url + "/replace-file?revision=" + str(updated.json()["revision"]),
    )
    assert loaded.status_code == 200, loaded.text
    current = (await client.get(f"{API}/documents/{doc['id']}")).json()["lines"][0]
    assert current["presented"] is None and current["scans"] == current["lots"] == []
    async with test_session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(LineCode)) == 0


async def test_scans_require_distinct_physical_packs(client, marked_catalog):
    doc = await get_draft(client)
    data = physical_line(doc["lines"][0])
    for scan in (
        {"raw": CODES[0], "result": "rejected", "reason": "Две пачки с одним кодом"},
        {"raw": CODES[9], "result": "repeat"},
        {"raw": FOREIGN, "result": "accepted"},
        {"raw": "НЕ ЧИТАЕТСЯ", "result": "accepted"},
        {"raw": "1" + CODES[9][1:], "result": "accepted"},
        {"raw": CODES[9], "result": "accepted", "lot_index": 9},
    ):
        bad = data | {"scans": data["scans"][:-1] + [scan]}
        assert (await save(client, doc, bad)).status_code == 422
    assert (await client.get(f"{API}/documents/{doc['id']}")).json() == doc
    both = data | {
        "accepted": 8,
        "lots": [LOT | {"accepted": 8}],
        "scans": [
            {"raw": CODES[0], "result": "rejected"},
            *data["scans"][1:9],
            {"raw": CODES[0], "result": "rejected"},
        ],
    }
    response = await save(client, doc, both)
    assert response.status_code == 200, response.text
    disputed = [
        s for s in response.json()["lines"][0]["scans"] if s["sgtin"] == CODES[0]
    ]
    assert len(disputed) == 2 and all(
        s["result"] == "rejected" and s["lot_id"] is None for s in disputed
    )


async def test_mixed_receipt_refuse_all_marked(client, marked_catalog):
    tree = ET.fromstring(XML)
    tree.find(".//ДокументМДЛП").text = "2"
    tree.find("ТоварныеПозиции").append(
        ET.fromstring((INVOICES / "plain.xml").read_bytes()).find(".//ТоварнаяПозиция")
    )
    doc = await get_draft(client, ET.tostring(tree, encoding="utf-8"))
    send_url = f"{API}/receipts/{doc['id']}/send-701"
    assert (await client.post(send_url)).status_code == 409
    marked, plain = doc["lines"]
    plain_check = {"line_id": plain["id"], "presented": 3, "accepted": 3}
    checked = (await save(client, doc, physical_line(marked), plain_check)).json()
    url = f"{API}/receipts/{doc['id']}/post"
    assert (
        await client.post(url, json={"revision": checked["revision"]})
    ).status_code == 409
    assert all(
        p["on_hand"] == 0 for p in (await client.get(f"{API}/stock/balances")).json()
    )
    rejected = {
        "line_id": marked["id"],
        "presented": 2,
        "accepted": 0,
        "reason": "Отказ от маркированной строки",
        "scans": [
            {"raw": FOREIGN, "result": "rejected"},
            {"raw": "", "result": "rejected"},
        ],
    }
    checked = (await save(client, checked, rejected, plain_check)).json()
    assert (
        await client.post(url, json={"revision": checked["revision"]})
    ).status_code == 200
    exchange = (await client.post(send_url)).json()
    assert exchange["status"] == "not_required" and exchange["attempt_key"] is None
    [act] = (await client.get(f"{API}/documents?base_document_id={doc['id']}")).json()
    [line] = (await client.get(f"{API}/documents/{act['id']}/print")).json()["lines"]
    assert line["missing_sgtins"] == CODES
    assert [scan["sgtin"] for scan in line["scans"]] == [FOREIGN, None]
    balances = (await client.get(f"{API}/stock/balances")).json()
    assert (
        sum(p["on_hand"] for p in balances) == 3
        and next(p["on_hand"] for p in balances if p["product_id"] == marked_catalog)
        == 0
    )


async def test_two_lines_one_code_and_failed_replacement(
    client, marked_catalog, monkeypatch
):
    from copy import deepcopy

    from app.receipts.repository import InvoiceRepository

    tree = ET.fromstring(XML)
    positions = tree.find("ТоварныеПозиции")
    entry = positions[0]
    entry.find("Количество").text = "1"
    codes = entry.find("СписокКиз")
    codes.set("ТипКиз", "GTIN")
    codes[:] = []
    ET.SubElement(codes, "ЗначениеКиз").text = GTIN
    positions.append(deepcopy(entry))
    xml = ET.tostring(tree, encoding="utf-8")
    doc = await get_draft(client, xml)
    lines = [
        {
            "line_id": line["id"],
            "accepted": 1,
            "presented": 1,
            "lots": [LOT | {"accepted": 1}],
            "scans": [{"raw": CODES[0], "result": "accepted"}],
        }
        for line in doc["lines"]
    ]
    result = await save(client, doc, *lines)
    assert result.status_code == 422 and result.json()["code"] == "invalid_scans"
    lines[1]["scans"][0]["raw"] = CODES[1]
    result = await save(client, doc, *lines)
    assert result.status_code == 200
    checked = result.json()
    assert checked["lines"][0]["invoice_marking"] == {"gtin": GTIN, "sgtins": None}

    async def fail(*args):
        raise RuntimeError("controlled replacement failure")

    monkeypatch.setattr(InvoiceRepository, "save", fail)
    with pytest.raises(RuntimeError, match="controlled replacement failure"):
        await upload(
            client,
            xml.replace(b"100.0000", b"101.0000"),
            f"/receipts/{doc['id']}/replace-file?revision={checked['revision']}",
        )
    assert (await client.get(f"{API}/documents/{doc['id']}")).json() == checked


async def test_scan_distribution_by_lot(client, marked_catalog):
    from copy import deepcopy

    tree = ET.fromstring(XML)
    series = tree.find(".//Серии")
    second = deepcopy(series[0])
    second.find("СерияТовара").text = "Д08-Б"
    series.append(second)
    doc = await get_draft(client, ET.tostring(tree, encoding="utf-8"))
    data = physical_line(doc["lines"][0])
    data["lots"] = [LOT | {"accepted": 6}, LOT | {"number": "Д08-Б", "accepted": 3}]
    for n, scan in enumerate(data["scans"][:9]):
        scan["lot_index"] = 0 if n < 6 else 1
    data["scans"][6]["lot_index"] = 0
    assert (await save(client, doc, data)).status_code == 422
    data["scans"][6]["lot_index"] = 1
    result = await save(client, doc, data)
    assert result.status_code == 200
    [line] = result.json()["lines"]
    assert [s["lot_id"] for s in line["scans"][:9]] == [line["lots"][0]["id"]] * 6 + [
        line["lots"][1]["id"]
    ] * 3
