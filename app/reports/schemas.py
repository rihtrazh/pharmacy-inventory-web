from pydantic import BaseModel


class ReplenishmentRow(BaseModel):
    product_id: int
    name: str
    packaging: str
    target_stock: int
    available: int
    required: int
