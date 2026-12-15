from app.core import dates
from app.core.money import line_amount
from app.reports.csv import decimal_text, download
from app.reports.schemas import ReplenishmentRow
from app.users.permissions import Permission
from app.users.service import authorized

REPLENISHMENT_HEADERS = [
    "Код товара",
    "Наименование",
    "Фасовка",
    "Желаемый остаток",
    "Доступно",
    "Требуется",
]
ACCOUNTING_HEADERS = [
    "Вид документа",
    "Номер",
    "Дата проведения",
    "Исходное поступление",
    "Номер накладной",
    "Дата накладной",
    "Поставщик",
    "Товар",
    "Серия",
    "Количество",
    "Закупочная цена с НДС",
    "Сумма",
]


async def replenishment(session, actor, *, csv=False):
    async with authorized(session, actor, Permission.REPLENISHMENT) as repos:
        rows = [
            ReplenishmentRow.model_validate(row).model_dump()
            for row in await repos.stock.replenishment()
        ]
        if csv:
            return download(
                "replenishment.csv",
                REPLENISHMENT_HEADERS,
                [
                    [
                        row[key]
                        for key in (
                            "product_id",
                            "name",
                            "packaging",
                            "target_stock",
                            "available",
                            "required",
                        )
                    ]
                    for row in rows
                ],
            )
        return rows


async def accounting(session, actor, date_from, date_to):
    start, end = dates.local_period(date_from, date_to)
    async with authorized(session, actor, Permission.ACCOUNTING_EXPORT) as repos:
        records = await repos.reports.accounting(start, end)
        rows = []
        for record in records:
            original = record["receipt_print"]
            product = original["products"][str(record["product_id"])]
            rows.append(
                [
                    "Поступление" if record["kind"] == "receipt" else "Корректировка",
                    record["document_id"],
                    record["posted_at"]
                    .astimezone(dates.WAREHOUSE_ZONE)
                    .date()
                    .isoformat(),
                    record["receipt_id"],
                    record["invoice_number"],
                    record["invoice_date"].isoformat(),
                    original["supplier"],
                    product["name"],
                    record["series_number"] or "",
                    record["quantity"],
                    decimal_text(record["unit_price"], 4),
                    decimal_text(
                        line_amount(record["quantity"], record["unit_price"]), 2
                    ),
                ]
            )
        return download("accounting.csv", ACCOUNTING_HEADERS, rows)
