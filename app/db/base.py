from enum import StrEnum

from sqlalchemy import Enum, MetaData
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


# Базовый класс декларативного ORM SQLAlchemy 2
class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def enum_type(values: type[StrEnum], *, name: str | None = None) -> Enum:
    return Enum(
        values,
        name=name or values.__name__.lower(),
        values_callable=lambda members: [item.value for item in members],
        native_enum=False,
        create_constraint=True,
    )
