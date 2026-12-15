from decimal import ROUND_HALF_UP, Decimal


def line_amount(quantity: int, unit_price: Decimal) -> Decimal:
    return (unit_price * quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
