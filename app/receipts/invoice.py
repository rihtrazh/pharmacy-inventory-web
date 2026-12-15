import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from xml.etree.ElementTree import Element, ParseError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from app.core.errors import AppError
from app.marking.codes import parse_sgtin


@dataclass(frozen=True)
class InvoiceItem:
    external_code: str | None
    source_name: str
    manufacturer: str
    declared: int
    unit_price: Decimal
    series: list[dict[str, str]]
    marking: dict | None


@dataclass(frozen=True)
class Invoice:
    number: str
    date: date
    supplier_inn: str
    sender_place: str | None
    recipient_place: str | None
    recipient_inn: str | None
    items: list[InvoiceItem]


def invalid(field: str) -> AppError:
    return AppError(
        "invalid_invoice", "Проверьте поле накладной или поддерживаемый формат.", field
    )


def node(parent: Element, path: str) -> Element:
    matches = parent.findall(path)
    if len(matches) != 1:
        raise invalid(path)
    return matches[0]


def value(parent: Element, path: str, *, optional: bool = False) -> str | None:
    if optional and parent.find(path) is None:
        return None
    child = node(parent, path)
    result = (child.text or "").strip()
    if optional and not result and not len(child):
        return None
    if not result or len(child) or len(result) > 500:
        raise invalid(path)
    return result


def parse_day(raw: str, field: str) -> date:
    try:
        if not re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}", raw):
            raise ValueError
        return datetime.strptime(raw, "%d.%m.%Y").date()
    except ValueError:
        raise invalid(field) from None


def marking_from_xml(item: Element) -> dict | None:
    if value(item, "ГИСМТ", optional=True) not in (None, "0"):
        raise invalid("ГИСМТ")
    flag = value(item, "МДЛП", optional=True)
    if flag in (None, "0"):
        if item.find("СписокКиз") is not None:
            raise invalid("СписокКиз")
        return None
    if flag != "1" or item.find("СписокКиз") is None:
        raise invalid("МДЛП")
    container = node(item, "СписокКиз")
    kind = container.get("ТипКиз")
    if (
        kind not in ("GTIN", "SGTIN")
        or not len(container)
        or (container.text or "").strip()
    ):
        raise invalid("СписокКиз")
    codes = []
    for entry in container:
        raw = (entry.text or "").strip()
        if entry.tag != "ЗначениеКиз" or len(entry) or (entry.tail or "").strip():
            raise invalid("ЗначениеКиз")
        if kind == "GTIN":
            if not re.fullmatch(r"[0-9]{14}", raw):
                raise invalid("ЗначениеКиз")
            codes.append(raw)
        else:
            code = parse_sgtin(raw)
            if code is None:
                raise invalid("ЗначениеКиз")
            codes.append(code)
    if len(set(codes)) != len(codes) or len({code[:14] for code in codes}) != 1:
        raise invalid("СписокКиз")
    result = {"gtin": codes[0][:14]}
    if kind == "SGTIN":
        result["sgtins"] = codes
    return result


def item_from_xml(item: Element) -> InvoiceItem:
    marking = marking_from_xml(item)
    series = []
    if item.find("Серии") is not None:
        container = node(item, "Серии")
        if (container.text or "").strip():
            raise invalid("Серии")
        for entry in container:
            if entry.tag != "Серия" or (entry.tail or "").strip():
                raise invalid("Серии")
            number = value(entry, "СерияТовара")
            if len(number) > 20:
                raise invalid("СерияТовара")
            expiry = parse_day(value(entry, "СрокГодностиТовара"), "СрокГодностиТовара")
            series.append({"number": number, "expiry": expiry.isoformat()})
    if any(item.find(tag) is not None for tag in ("СерияТовара", "СрокГодностиТовара")):
        raise invalid("режим учета")
    if item.find("Распак") is not None:
        raise invalid("Распак")
    amount = value(item, "Количество")
    if not re.fullmatch(r"[0-9]{1,12}(?:\.0{1,6})?", amount):
        raise invalid("Количество")
    quantity = int(Decimal(amount))
    if not 0 < quantity <= 2147483647:
        raise invalid("Количество")
    if marking and "sgtins" in marking and len(marking["sgtins"]) != quantity:
        raise invalid("СписокКиз")
    if node(item, "Количество").get("Распак", "1") != "1":
        raise invalid("Распак")
    price = value(item, "ЦенаОптНДС")
    if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,4})?", price):
        raise invalid("ЦенаОптНДС")
    return InvoiceItem(
        value(item, "Код1", optional=True),
        value(item, "Товар"),
        value(item, "Изготовитель"),
        quantity,
        Decimal(price),
        series,
        marking,
    )


def parse_invoice(content: bytes) -> Invoice:
    try:
        root = ElementTree.fromstring(content, forbid_dtd=True)
    except (ParseError, DefusedXmlException, LookupError, ValueError):
        raise invalid("XML") from None
    if root.tag != "Документ":
        raise invalid("Документ")
    header = node(root, "ЗаголовокДокумента")
    if value(header, "ТипДок", optional=True) not in (None, "ПРХ"):
        raise invalid("ТипДок")
    mode = value(header, "ДокументМДЛП", optional=True) or "0"
    if mode not in ("0", "1", "2"):
        raise invalid("ДокументМДЛП")
    number = value(header, "НомерДок")
    invoice_date = parse_day(value(header, "ДатаДок"), "ДатаДок")
    supplier = node(header, "Поставщик")
    recipient = node(header, "Получатель")
    value(header, "Поставщик")
    value(header, "Получатель")
    inn = value(node(header, "РеквизитыПоставщика"), "ИНН")
    if not re.fullmatch(r"(?:[0-9]{10}|[0-9]{12})", inn):
        raise invalid("РеквизитыПоставщика/ИНН")
    lines = node(root, "ТоварныеПозиции")
    if not len(lines):
        raise invalid("ТоварныеПозиции")
    items = []
    for index, line in enumerate(lines, start=1):
        try:
            if line.tag != "ТоварнаяПозиция":
                raise invalid("ТоварнаяПозиция")
            items.append(item_from_xml(line))
        except AppError as exc:
            raise invalid(f"строка {index}.{exc.field}") from None
    marked = [item for item in items if item.marking]
    actual_mode = "0" if not marked else ("1" if len(marked) == len(items) else "2")
    if mode != actual_mode:
        raise invalid("ДокументМДЛП")
    if marked:
        if node(header, "ДокументМДЛП").get("ТипСхемы") != "0":
            raise invalid("ДокументМДЛП/ТипСхемы")
        if not supplier.get("МестоДеятельности") or not recipient.get(
            "МестоДеятельности"
        ):
            raise invalid("МестоДеятельности")
        codes = [code for item in marked for code in item.marking.get("sgtins", [])]
        if len(set(codes)) != len(codes):
            raise invalid("СписокКиз")
    return Invoice(
        number,
        invoice_date,
        inn,
        supplier.get("МестоДеятельности"),
        recipient.get("МестоДеятельности"),
        value(header, "РеквизитыПолучателя/ИНН", optional=True),
        items,
    )
