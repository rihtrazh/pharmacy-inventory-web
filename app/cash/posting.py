from app.cash.schemas import Check, SplitReturnChoice
from app.stock.operations import finish_operation, reject, take


def select_return(movements, returned, product, line, index, choice=None):
    candidates = [(m, s) for m, pid, s in movements if pid == product.id]
    if isinstance(choice, SplitReturnChoice):
        if product.marked:
            reject(
                "Маркированные пачки возвращаются по кодам без ручной разбивки.", index
            )
        if sum(part.quantity for part in choice.allocations) != line.quantity:
            reject(
                "Сумма распределения должна совпадать с количеством строки чека.", index
            )
        parts = [
            (part.sale_line_id, part.lot_id, part.quantity)
            for part in choice.allocations
        ]
    elif choice:
        parts = [(choice.sale_line_id, choice.lot_id, line.quantity)]
    else:
        candidates = [(m, s) for m, s in candidates if -m.delta > returned.get(m.id, 0)]
        if not product.marked and len({m.lot_id for m, _ in candidates}) > 1:
            reject("Уточните исходную строку и партию возврата.", index)
        parts = [(None, None, line.quantity)]
    selected = []
    for sale_line_id, lot_id, quantity in parts:
        matching = [
            (m, s)
            for m, s in candidates
            if sale_line_id is None
            or (m.line_id == sale_line_id and m.lot_id == lot_id)
        ]
        if sale_line_id is not None and not matching:
            reject(
                "Строка и партия не относятся к исходной продаже этого товара.", index
            )
        options = [
            dict(
                lot_id=m.lot_id,
                pack_id=m.pack_id,
                sgtin=s,
                quantity=-m.delta - returned.get(m.id, 0),
                base=m.id,
            )
            for m, s in matching
            if -m.delta > returned.get(m.id, 0)
        ]
        # sale_movements is ordered by movement ID, including repeated pairs.
        taken = take(options, quantity, line.sgtins, marked=product.marked, line=index)
        for row, count in taken:
            returned[row["base"]] = returned.get(row["base"], 0) + count
        selected.extend(taken)
    return selected


async def post_check(repos, event, actor, choices):
    check = Check.model_validate(event.payload)
    if choices and check.type != "PAYBACK":
        reject("Уточнение допустимо только для возврата.")
    for choice in choices:
        if choice.line > len(check.lines):
            reject(
                "Уточнение допустимо только для существующей строки возврата.",
                choice.line,
            )
    codes = await repos.catalog.codes(None, {line.product_code for line in check.lines})
    for index, line in enumerate(check.lines, 1):
        if line.product_code not in codes:
            reject(f"Не сопоставлен код кассы {line.product_code}.", index)
    products = await repos.catalog.products_by_id(
        {code.product_id for code in codes.values()}
    )
    rows = await repos.stock.stock_positions()
    allocations = []
    sale = None
    movements = []
    returned = {}
    if check.type == "PAYBACK":
        sale = await repos.cash.by_external_id(check.sale_id)
        if sale is None or sale.status != "posted" or sale.type != "SELL":
            reject("Исходная продажа еще не проведена.")
        movements = await repos.stock.sale_movements(sale.document_id)
        returned = await repos.stock.returned_quantities(
            [m.id for m, _, _ in movements]
        )
    choices_by_line = {c.line: c for c in choices}
    reserved = {}
    # Reserve every explicit choice before automatic selection, regardless of
    # the order of lines in the check or choices in the retry command.
    for index, choice in sorted(choices_by_line.items()):
        line = check.lines[index - 1]
        product = products[codes[line.product_code].product_id]
        reserved[index] = select_return(
            movements, returned, product, line, index, choice
        )
    seen = set()
    for index, line in enumerate(check.lines, 1):
        link = codes.get(line.product_code)
        product = products[link.product_id]
        if seen.intersection(line.sgtins):
            reject("Код пачки повторяется в строках чека.", index)
        seen.update(line.sgtins)
        if check.type == "SELL":
            selected = take(
                [r for r in rows if r["product_id"] == product.id and r["eligible"]],
                line.quantity,
                line.sgtins,
                marked=product.marked,
                line=index,
            )
            entries = [
                (r["lot_id"], "main", r["pack_id"], -n, None) for r, n in selected
            ]
            explanation = None
        else:
            choice = choices_by_line.get(index)
            selected = (
                reserved[index]
                if choice
                else select_return(movements, returned, product, line, index)
            )
            occupied = await repos.stock.occupied_pack_ids(
                [r["pack_id"] for r, _ in selected if r["pack_id"] is not None]
            )
            if occupied:
                reject("Возвращаемая пачка уже числится на складе.", index)
            entries = []
            for row, count in selected:
                if (
                    row["pack_id"] is not None
                    and await repos.stock.latest_pack_movement(row["pack_id"])
                    != row["base"]
                ):
                    reject("Последнее выбытие пачки относится к другой продаже.", index)
                entries.append(
                    (row["lot_id"], "quarantine", row["pack_id"], count, row["base"])
                )
            explanation = (
                choice.reason if choice else "Фактический возврат по чеку PAYBACK"
            )
        allocations.append((product.id, line.quantity, explanation, entries))
    doc = await repos.documents.create_operation(
        "sale" if check.type == "SELL" else "customer_return",
        actor,
        check.id,
        base_id=sale.document_id if sale else None,
    )
    await finish_operation(repos, doc, actor, allocations)
    return doc
