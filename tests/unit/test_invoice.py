from decimal import Decimal
from pathlib import Path

import pytest

from app.core.errors import AppError
from app.receipts.invoice import parse_invoice

XML = (Path(__file__).resolve().parents[2] / "demo/invoices/plain.xml").read_text()


@pytest.mark.parametrize("encoding", ["UTF-8", "windows-1251"])
def test_invoice_encoding_and_precision(encoding):
    invoice = parse_invoice(XML.replace("UTF-8", encoding).encode(encoding))
    assert invoice.number == "00017"
    assert invoice.supplier_inn == "0000000017"
    assert invoice.items[0].external_code == "00042"
    assert invoice.items[0].declared == 3
    assert invoice.items[0].unit_price == Decimal("1.2349")
    assert invoice.items[0].source_name == "Футляр для очков"


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ("3.000000", "3.5", "Количество"),
        ("3.000000", "0", "Количество"),
        ('Распак="1"', 'Распак="2"', "Распак"),
        ("1.2349", "1.23499", "ЦенаОптНДС"),
        ("1.2349", "-1", "ЦенаОптНДС"),
        ("06.12.2026", "31.11.2026", "ДатаДок"),
        ("<Код1>", "<МДЛП>1</МДЛП><Код1>", "МДЛП"),
        ("<Код1>", "<ГИСМТ>0</ГИСМТ><ГИСМТ>1</ГИСМТ><Код1>", "ГИСМТ"),
        ("<ТипДок>", "<ДокументМДЛП>2</ДокументМДЛП><ТипДок>", "ДокументМДЛП"),
        ("<Код1>", "<Серии><Серия/></Серии><Код1>", "Серии"),
        ("<НомерДок>", "<НомерДок>17</НомерДок><НомерДок>", "НомерДок"),
        ("<Изготовитель>", "<Другой>А</Другой><Пусто/><ИзготовительНеверный>", "XML"),
        ("<Документ>", "<!DOCTYPE Документ><Документ>", "XML"),
        ("Документ>", "Неверно>", "Документ"),
        ("UTF-8", "unknown-encoding", "XML"),
    ],
)
def test_bad_input_is_localized(old, new, field):
    with pytest.raises(AppError) as err:
        parse_invoice(XML.replace(old, new).encode())
    assert err.value.code == "invalid_invoice"
    assert field in err.value.field


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ('ТипСхемы="0"', 'ТипСхемы="1"', "ТипСхемы"),
        ('ТипКиз="SGTIN"', 'ТипКиз="SSCC"', "СписокКиз"),
        ("10.000000", "11.000000", "СписокКиз"),
        ("a000000000010", "a000000000009", "СписокКиз"),
        ("a000000000010", "нечитаемый", "ЗначениеКиз"),
        ('МестоДеятельности="demo-sender"', "", "МестоДеятельности"),
    ],
)
def test_marked_invoice_fields(old, new, field):
    content = (
        Path(__file__).resolve().parents[2] / "demo/invoices/d08.xml"
    ).read_text()
    with pytest.raises(AppError) as err:
        parse_invoice(content.replace(old, new).encode())
    assert field in err.value.field
