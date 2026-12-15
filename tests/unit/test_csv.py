import csv
import io
from decimal import Decimal

from app.reports.csv import decimal_text, download


def test_csv_preserves_codes_quotes_newlines_and_empty_headers():
    headers = ["Код", "Название", "Цена", "Сумма"]
    row = ["00017", 'Серия; "А"\nновая строка', "1,2349", "3,70"]
    response = download("report.csv", headers, [row])
    assert response.body.startswith(b"\xef\xbb\xbf")
    assert list(
        csv.reader(io.StringIO(response.body.decode("utf-8-sig")), delimiter=";")
    ) == [headers, row]
    assert (
        response.headers["content-disposition"] == 'attachment; filename="report.csv"'
    )
    empty = download("report.csv", headers, [])
    assert empty.body.decode("utf-8-sig") == "Код;Название;Цена;Сумма\r\n"
    assert decimal_text(Decimal("1.0050"), 4) == "1,0050"
