"""Employee accounts and single pharmacy settings."""

import sqlalchemy as sa
from alembic import op

revision = "ba022a32ea01"
down_revision = "71d941812b6e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("login", sa.String(100)))
    op.add_column("users", sa.Column("password_hash", sa.String()))
    op.add_column("users", sa.Column("role", sa.String(10)))
    op.add_column("users", sa.Column("is_active", sa.Boolean()))
    # Historical rows retain their IDs and names. A manager assigns credentials later.
    op.execute(
        "UPDATE users SET login = 'legacy-' || id, role = 'pharmacist', is_active = false"
    )
    for field in ("login", "role", "is_active"):
        op.alter_column("users", field, nullable=False)
    op.create_unique_constraint("uq_users_login", "users", ["login"])
    op.create_check_constraint(
        "user_role", "users", "role IN ('manager', 'pharmacist')"
    )
    op.create_check_constraint(
        "active_password", "users", "NOT is_active OR password_hash IS NOT NULL"
    )

    table = op.create_table(
        "warehouse_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("mdlp_recipient_id", sa.String(100)),
        sa.Column("expiry_warning_days", sa.Integer(), nullable=False),
        sa.CheckConstraint("id = 1", name="single_point"),
        sa.CheckConstraint("expiry_warning_days >= 0", name="expiry_warning_days"),
    )
    op.bulk_insert(table, [{"id": 1, "expiry_warning_days": 30}])


def downgrade() -> None:
    op.drop_table("warehouse_settings")
    for field in ("active_password", "user_role"):
        op.drop_constraint(op.f("ck_users_" + field), "users", type_="check")
    op.drop_constraint("uq_users_login", "users", type_="unique")
    for field in ("is_active", "role", "password_hash", "login"):
        op.drop_column("users", field)
