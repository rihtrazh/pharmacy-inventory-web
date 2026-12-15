"""Local demonstration only: API seeding, persistent checkpoints and simulator actions."""

import argparse
import asyncio
import base64
import fcntl
import json
import os
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import UUID
from xml.etree import ElementTree as ET

import httpx
from sqlalchemy.engine import make_url

from app.core.dates import warehouse_now

ROOT = Path(__file__).parent
STATE = Path("/app/demo-state/state.json")
GTIN = "04601234567893"


@dataclass(frozen=True)
class Item:
    code: str
    name: str
    packaging: str = "1 шт."
    quantity: int = 6
    price: str = "1.2349"
    target: int | None = None
    days: int | None = None


ASSORTMENT = (
    Item("A-101", "Бинт стерильный", "5 м × 10 см", 32, "28.50", 25, 180),
    Item("A-102", "Салфетки марлевые", "10 шт.", 8, "54", 20, 21),
    Item("A-103", "Пластырь бактерицидный", "20 шт.", 16, "85", 16, 365),
    Item("A-104", "Перчатки нитриловые", "Размер M, 50 пар", 4, "460", 10, 270),
    Item("A-105", "Маска одноразовая", "10 шт.", 45, "65", 30, 120),
    Item("A-106", "Термометр электронный", "1 шт.", 7, "320", 10),
    Item("A-107", "Таблетница на неделю", "7 отделений", 12, "145", 8),
    Item("A-108", "Бахилы одноразовые", "10 пар", 25, "39.90", 25),
)


def require_demo():
    url = make_url(os.environ.get("DATABASE_URL", ""))
    if os.environ.get("DEMO_MODE") != "1" or (url.host, url.database, url.username) != (
        "demo-db",
        "pharmacy_demo",
        "demo",
    ):
        raise RuntimeError("Refusing: only isolated demo-db/pharmacy_demo is allowed")


def store(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    temporary.replace(STATE)


async def bootstrap():
    from sqlalchemy import select

    from app.db.session import engine, session_factory
    from app.users.models import User
    from app.users.schemas import Login
    from app.users.service import bootstrap_manager

    try:
        async with session_factory() as session:
            existing = await session.scalar(select(User.id).limit(1))
        if existing is None:
            async with session_factory() as session:
                await bootstrap_manager(
                    session,
                    Login(login="manager", password="manager-demo"),
                    "Руководитель учебного пункта",
                )
    finally:
        await engine.dispose()


class Demo:
    def __init__(self, client, state):
        self.client, self.state = client, state

    def call(self, method, path, **kwargs):
        response = self.client.request(method, "/api/v1" + path, **kwargs)
        if not response.is_success:
            raise RuntimeError(
                f"{method} {path}: {response.status_code} {response.text}"
            )
        return response.json() if response.content else None

    def login(self, role):
        self.call(
            "POST", "/auth/login", json={"login": role, "password": role + "-demo"}
        )

    def collection(self, path):
        rows = []
        for offset in range(0, 100000, 100):
            page = self.call("GET", f"{path}?offset={offset}&limit=100")
            rows.extend(page)
            if len(page) < 100:
                return rows
        raise RuntimeError("Unexpected demo collection size")

    def xml(self, number, count, prefix):
        tree = ET.fromstring((ROOT / "invoices/d08.xml").read_bytes())
        tree.find(".//НомерДок").text = number
        tree.find(".//ДатаДок").text = datetime.fromisoformat(
            self.state["day"]
        ).strftime("%d.%m.%Y")
        tree.find(".//СрокГодностиТовара").text = datetime.fromisoformat(
            self.state["expiry"]
        ).strftime("%d.%m.%Y")
        tree.find(".//Количество").text = str(count)
        container = tree.find(".//СписокКиз")
        container[:] = []
        codes = [f"{GTIN}{prefix}{i:012d}" for i in range(1, count + 1)]
        for code in codes:
            ET.SubElement(container, "ЗначениеКиз").text = code
        return ET.tostring(tree, encoding="utf-8", xml_declaration=True), codes

    def notification(self, number, codes):
        self.call(
            "POST",
            "/integrations/mdlp/notifications",
            headers={"X-MDLP-Key": os.environ["MDLP_API_KEY"]},
            json={
                "external_id": "demo-601-" + number,
                "sender_place": "demo-sender",
                "recipient_place": "demo-point",
                "invoice_number": number,
                "invoice_date": self.state["day"],
                "sgtins": codes,
            },
        )

    def document(self, identifier):
        return self.call("GET", f"/documents/{identifier}")

    def confirm(self, identifier, result="confirmed"):
        from simulators.mdlp import decide

        doc = self.document(identifier)
        exchange = doc["exchange"]
        if doc["status"] != "posted":
            raise RuntimeError("Сначала проведите поступление в кабинете")
        if exchange["status"] not in ("waiting", result):
            raise RuntimeError("Сначала отправьте 701 в кабинете")
        # decide returns the saved answer, including its original timestamp, on retry.
        answer = decide(
            UUID(exchange["attempt_key"]),
            result,
            "Учебный отказ" if result == "rejected" else None,
        )
        self.call(
            "POST",
            "/integrations/mdlp/receipts",
            headers={"X-MDLP-Key": os.environ["MDLP_API_KEY"]},
            json=answer.model_dump(mode="json"),
        )

    def receipt(self, number, count, prefix, confirmed):
        xml, codes = self.xml(number, count, prefix)
        imported = self.call(
            "POST",
            "/receipts/import",
            content=xml,
            headers={"Content-Type": "application/xml"},
        )
        doc = self.document(imported["id"])
        if doc["status"] == "draft":
            self.notification(number, codes)
            doc = self.call(
                "PUT",
                f"/receipts/{doc['id']}/checks",
                json={
                    "revision": doc["revision"],
                    "lines": [
                        {
                            "line_id": doc["lines"][0]["id"],
                            "presented": count,
                            "accepted": count,
                            "lots": [
                                {
                                    "number": "Д08-А",
                                    "expiry": self.state["expiry"],
                                    "accepted": count,
                                }
                            ],
                            "scans": [
                                {"raw": code, "result": "accepted", "lot_index": 0}
                                for code in codes
                            ],
                        }
                    ],
                },
            )
            self.call(
                "POST",
                f"/receipts/{doc['id']}/post",
                json={"revision": doc["revision"]},
            )
        if confirmed:
            doc = self.document(doc["id"])
            if doc["exchange"]["status"] == "ready":
                self.call("POST", f"/receipts/{doc['id']}/send-701")
            self.confirm(doc["id"])
        return self.document(doc["id"]), codes

    def manual(self, key, kind, body):
        # Save draft ID before posting so a restart never creates a second movement.
        identifier = self.state.get(key)
        if identifier is None:
            identifier = self.call("POST", "/stock/" + kind, json=body)["id"]
            self.state[key] = identifier
            store(self.state)
        doc = self.document(identifier)
        if doc["status"] == "draft":
            self.call(
                "POST",
                f"/stock/documents/{identifier}/post",
                json={"revision": doc["revision"]},
            )

    def seed(self):
        if self.state.get("initialized"):
            self.assortment()
            print("Демо уже заполнено; изменения сохранены.")
            return
        self.login("manager")
        if not any(u["login"] == "pharm" for u in self.collection("/users")):
            self.call(
                "POST",
                "/users",
                json={
                    "login": "pharm",
                    "password": "pharm-demo",
                    "name": "Фармацевт учебного пункта",
                    "role": "pharmacist",
                },
            )
        self.call(
            "PUT",
            "/settings",
            json={"mdlp_recipient_id": "demo-point", "expiry_warning_days": 30},
        )
        suppliers = self.collection("/suppliers")
        supplier = next((s for s in suppliers if s["inn"] == "0000000017"), None)
        if supplier is None:
            supplier = self.call(
                "POST",
                "/suppliers",
                json={
                    "name": "Учебный поставщик",
                    "inn": "0000000017",
                    "mdlp_sender_id": "demo-sender",
                },
            )
        products = self.collection("/products")
        product = next((p for p in products if p["gtin"] == GTIN), None)
        if product is None:
            product = self.call(
                "POST",
                "/products",
                json={
                    "name": "Парацетамол Д-08",
                    "packaging": "Учебная фасовка",
                    "manufacturer": "Учебная мастерская",
                    "tracking": "medicine",
                    "marked": True,
                    "gtin": GTIN,
                    "target_stock": 40,
                },
            )
        self.state["product"] = product["id"]
        store(self.state)
        self.login("pharm")
        self.call(
            "POST",
            "/product-codes",
            json={
                "source": "supplier",
                "supplier_id": supplier["id"],
                "code": "00008",
                "product_id": product["id"],
            },
        )
        self.call(
            "POST",
            "/product-codes",
            json={"source": "cash", "code": "demo-d08", "product_id": product["id"]},
        )
        prior, codes = self.receipt("ДЕМО-НАЧАЛО", 24, "p", True)
        self.manual(
            "initial_quarantine",
            "transfers",
            {
                "from_zone": "main",
                "to_zone": "quarantine",
                "reason": "Учебный начальный карантин",
                "lines": [
                    {
                        "lot_id": prior["lines"][0]["lots"][0]["id"],
                        "quantity": 5,
                        "sgtins": codes[:5],
                    }
                ],
            },
        )
        self.receipt("ДЕМО-ОЖИДАНИЕ", 2, "q", False)
        self.assortment()
        xml, codes = self.xml("Д-08", 10, "a")
        (STATE.parent / "Д-08.xml").write_bytes(xml)
        self.notification("Д-08", codes)
        imported = self.call(
            "POST",
            "/receipts/import",
            content=xml,
            headers={"Content-Type": "application/xml"},
        )
        self.state["d08"] = imported["id"]
        self.checkpoint(26, 19, 21)
        self.state["initialized"] = True
        store(self.state)
        print("Демо готово: начальные остатки 26 / 19 / 21; Д-08 ожидает сверку.")

    def check(self):
        """Fill only the untouched D-08 draft. Posting stays in the browser."""
        doc = self.document(self.state["d08"])
        if doc["status"] != "draft" or doc["revision"] != 1:
            print("Д-08 уже изменён. Сохранённые данные оставлены без изменений.")
            return
        line = json.loads(
            (ROOT / "invoices/d08-check.json").read_text(encoding="utf-8")
        )
        line["line_id"] = doc["lines"][0]["id"]
        line["lots"][0]["expiry"] = self.state["expiry"]
        self.call(
            "PUT",
            f"/receipts/{doc['id']}/checks",
            json={"revision": doc["revision"], "lines": [line]},
        )
        print("Сверка Д-08 сохранена. Откройте документ и проведите поступление.")

    def assortment(self):
        if "assortment_receipt" in self.state:
            return
        self.state.setdefault("assortment_day", warehouse_now().date().isoformat())
        store(self.state)
        self.state["assortment_receipt"] = self.goods_receipt(
            "ДЕМО-АССОРТИМЕНТ",
            date.fromisoformat(self.state["assortment_day"]),
            ASSORTMENT,
        )
        store(self.state)

    def goods_receipt(self, number, day, items):
        """Use the ordinary import, verification and posting flow for unmarked goods."""
        self.login("manager")
        supplier = next(
            s for s in self.collection("/suppliers") if s["inn"] == "0000000017"
        )
        products = {
            (p["name"], p["packaging"], p["manufacturer"]): p["id"]
            for p in self.collection("/products")
        }
        tree = ET.fromstring((ROOT / "invoices/plain.xml").read_bytes())
        tree.find(".//НомерДок").text = number
        tree.find(".//ДатаДок").text = day.strftime("%d.%m.%Y")
        positions = tree.find("ТоварныеПозиции")
        template = positions[0]
        positions.remove(template)
        manufacturer = template.findtext("Изготовитель")
        for index, item in enumerate(items, start=1):
            key = (item.name, item.packaging, manufacturer)
            if key not in products:
                products[key] = self.call(
                    "POST",
                    "/products",
                    json={
                        "name": item.name,
                        "packaging": item.packaging,
                        "manufacturer": manufacturer,
                        "tracking": "series_expiry" if item.days else "plain",
                        "marked": False,
                        "target_stock": item.target,
                    },
                )["id"]
            position = deepcopy(template)
            position.find("Код1").text = item.code
            position.find("Товар").text = item.name
            position.find("Количество").text = str(item.quantity)
            position.find("ЦенаОптНДС").text = item.price
            if item.days:
                expiry = day + timedelta(days=item.days)
                series = ET.SubElement(position.find("Серии"), "Серия")
                ET.SubElement(series, "СерияТовара").text = f"УЧ-{index:02}"
                ET.SubElement(series, "СрокГодностиТовара").text = expiry.strftime(
                    "%d.%m.%Y"
                )
            positions.append(position)

        self.login("pharm")
        for item in items:
            self.call(
                "POST",
                "/product-codes",
                json={
                    "source": "supplier",
                    "supplier_id": supplier["id"],
                    "code": item.code,
                    "product_id": products[item.name, item.packaging, manufacturer],
                },
            )
        imported = self.call(
            "POST",
            "/receipts/import",
            content=ET.tostring(tree, encoding="utf-8", xml_declaration=True),
            headers={"Content-Type": "application/xml"},
        )
        doc = self.document(imported["id"])
        if doc["status"] == "draft":
            lines = []
            for row in doc["lines"]:
                qty = row["declared"]
                line = {"line_id": row["id"], "presented": qty, "accepted": qty}
                if row["invoice_series"]:
                    line["lots"] = [{**row["invoice_series"][0], "accepted": qty}]
                lines.append(line)
            doc = self.call(
                "PUT",
                f"/receipts/{doc['id']}/checks",
                json={"revision": doc["revision"], "lines": lines},
            )
            self.call(
                "POST",
                f"/receipts/{doc['id']}/post",
                json={"revision": doc["revision"]},
            )
        elif doc["status"] != "posted":
            raise RuntimeError("Учебное поступление отменено; нужен свежий демостенд")
        return doc["id"]

    def workshop(self):
        if not self.state.get("initialized"):
            raise RuntimeError("Run Start.cmd first")
        if self.state.get("workshop_initialized"):
            print("Учебные товары уже добавлены; результаты работы сохранены.")
            return
        self.state.setdefault("workshop_day", warehouse_now().date().isoformat())
        store(self.state)
        day = date.fromisoformat(self.state["workshop_day"])
        for item in (
            Item("demo-workshop-plain", "Учебный футляр — пересчёт"),
            Item("demo-workshop-expiry", "Учебный товар — срок через 14 дней", days=14),
        ):
            receipt = self.goods_receipt(item.code, day, [item])
            self.state[item.code] = {
                "product": self.document(receipt)["lines"][0]["product_id"],
                "receipt": receipt,
            }
            store(self.state)
        self.state["workshop_initialized"] = True
        store(self.state)
        print(
            "Добавлены два учебных товара по 6 единиц. Откройте Остатки → Сроки годности или Документы → Инвентаризация."
        )

    def checkpoint(self, on_hand=None, available=None, required=None):
        row = self.call("GET", f"/stock/balances/{self.state['product']}")
        report = next(
            r
            for r in self.call("GET", "/reports/replenishment")
            if r["product_id"] == self.state["product"]
        )
        actual = (row["on_hand"], row["available"], report["required"])
        if on_hand is not None and actual != (on_hand, available, required):
            raise RuntimeError(
                f"Остатки {actual}, ожидались {(on_hand, available, required)}"
            )
        print("Парацетамол Д-08 — на складе / доступно / требуется:", *actual)

    def cash(self, returned=False):
        code = GTIN + "a000000000001"
        key = "demo-d08-return" if returned else "demo-d08-sale"
        # Event ID, payload and occurrence timestamp remain stable on retries.
        payload = self.state.get(key)
        if payload is None:
            payload = {
                "id": key,
                "type": "PAYBACK" if returned else "SELL",
                "occurred_at": warehouse_now().isoformat(),
                "lines": [
                    {"product_code": "demo-d08", "quantity": 1, "sgtins": [code]}
                ],
            }
            if returned:
                payload["sale_id"] = "demo-d08-sale"
            self.state[key] = payload
            store(self.state)
        event = self.call(
            "POST",
            "/integrations/evotor/checks",
            headers={"X-Evotor-Key": os.environ["EVOTOR_API_KEY"]},
            json=payload,
        )
        if not returned and event["status"] == "posted":
            print(f"Продажа проведена. Кассовое событие № {event['id']}.")
        else:
            print(
                "Кассовое событие:",
                event["id"],
                event["status"],
                event.get("reason") or "",
            )

    def supplier_return(self):
        doc = self.document(self.state["d08"])
        line = {
            "lot_id": doc["lines"][0]["lots"][0]["id"],
            "quantity": 1,
            "sgtins": [GTIN + "a000000000001"],
        }
        # Demonstrate the server's quarantine rule, without posting any movement.
        if "supplier_return" not in self.state:
            draft = self.call(
                "POST",
                "/stock/transfers",
                json={
                    "from_zone": "quarantine",
                    "to_zone": "main",
                    "reason": "Проверка запрета отпуска возврата",
                    "lines": [line],
                },
            )
            response = self.client.post(
                f"/api/v1/stock/documents/{draft['id']}/post",
                json={"revision": draft["revision"]},
            )
            if (
                response.status_code != 409
                or response.json().get("code") != "stock_operation"
                or response.json().get("field") != "1"
            ):
                raise RuntimeError("Ожидался отказ выхода возврата из карантина")
            self.call(
                "POST",
                f"/documents/{draft['id']}/cancel",
                json={
                    "revision": draft["revision"],
                    "reason": "Учебная проверка запрета завершена",
                },
            )
        self.manual(
            "supplier_return",
            "supplier-returns",
            {
                "from_zone": "quarantine",
                "receipt_id": doc["id"],
                "reason": "Учебный возврат поставщику",
                "lines": [line],
            },
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "seed",
            "check",
            "confirm",
            "reject",
            "sale",
            "return",
            "supplier-return",
            "status",
            "export",
            "workshop",
        ],
    )
    args = parser.parse_args()
    require_demo()
    STATE.parent.mkdir(parents=True, exist_ok=True)
    lock = (STATE.parent / "runner.lock").open("w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if args.action == "export":
        print(base64.b64encode((STATE.parent / "Д-08.xml").read_bytes()).decode())
        return
    if args.action == "seed":
        asyncio.run(bootstrap())
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if not state:
        today = warehouse_now().date()
        state = {"day": today.isoformat(), "expiry": f"{today.year + 4}-12-31"}
        store(state)
    with httpx.Client(
        base_url="http://demo-api:8000",
        timeout=30,
        headers={"Origin": "http://localhost:3300", "X-CSRF-Protection": "1"},
    ) as client:
        demo = Demo(client, state)
        if args.action == "seed":
            demo.seed()
        else:
            demo.login("pharm")
            if args.action == "check":
                demo.check()
            elif args.action in {"confirm", "reject"}:
                demo.confirm(
                    state["d08"],
                    "confirmed" if args.action == "confirm" else "rejected",
                )
                if args.action == "confirm":
                    print("Подтверждение МДЛП по накладной Д-08 получено.")
            elif args.action in {"sale", "return"}:
                demo.cash(args.action == "return")
            elif args.action == "workshop":
                demo.workshop()
            elif args.action == "supplier-return":
                demo.supplier_return()
            demo.checkpoint()


if __name__ == "__main__":
    main()
