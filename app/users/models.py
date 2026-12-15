from sqlalchemy import CheckConstraint, Identity, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, enum_type
from app.users.permissions import Role


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "NOT is_active OR password_hash IS NOT NULL", name="active_password"
        ),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    login: Mapped[str] = mapped_column(String(100), unique=True)
    password_hash: Mapped[str | None]
    role: Mapped[Role] = mapped_column(enum_type(Role, name="user_role"))
    is_active: Mapped[bool]
