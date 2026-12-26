"""ZA Tier 2: BOM recipe components, customer price tiers, vendor bank details.

Revision ID: a7d2e9f1c4b8
Revises: 8e83c3cbbbe8
Create Date: 2026-12-26 17:05:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a7d2e9f1c4b8"
down_revision: Union[str, None] = "8e83c3cbbbe8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_names(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def _column_names(bind, table: str) -> set[str]:
    return {col["name"] for col in sa.inspect(bind).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    tables = _table_names(bind)

    if "item_bom_components" not in tables:
        op.create_table(
            "item_bom_components",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column(
                "parent_item_id",
                sa.Integer(),
                sa.ForeignKey("items.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "component_item_id",
                sa.Integer(),
                sa.ForeignKey("items.id"),
                nullable=False,
            ),
            sa.Column("quantity", sa.Numeric(14, 4), nullable=False),
            sa.Column("notes", sa.String(200), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=True,
            ),
            sa.UniqueConstraint(
                "parent_item_id",
                "component_item_id",
                name="uq_bom_parent_component",
            ),
        )
        op.create_index(
            "ix_item_bom_components_id", "item_bom_components", ["id"], unique=False
        )
        op.create_index(
            "ix_item_bom_components_parent_item_id",
            "item_bom_components",
            ["parent_item_id"],
            unique=False,
        )
        op.create_index(
            "ix_item_bom_components_component_item_id",
            "item_bom_components",
            ["component_item_id"],
            unique=False,
        )

    if "customers" in tables:
        cols = _column_names(bind, "customers")
        if "price_tier" not in cols:
            op.add_column(
                "customers", sa.Column("price_tier", sa.String(30), nullable=True)
            )
        if "default_discount_pct" not in cols:
            op.add_column(
                "customers",
                sa.Column("default_discount_pct", sa.Numeric(6, 2), nullable=True),
            )

    if "vendors" in tables:
        cols = _column_names(bind, "vendors")
        for col_name, col_len in (
            ("bank_name", 100),
            ("bank_account_holder", 200),
            ("bank_account_number", 50),
            ("bank_branch_code", 20),
            ("bank_account_type", 30),
        ):
            if col_name not in cols:
                op.add_column(
                    "vendors", sa.Column(col_name, sa.String(col_len), nullable=True)
                )


def downgrade() -> None:
    bind = op.get_bind()
    tables = _table_names(bind)

    if "vendors" in tables:
        cols = _column_names(bind, "vendors")
        for col_name in (
            "bank_account_type",
            "bank_branch_code",
            "bank_account_number",
            "bank_account_holder",
            "bank_name",
        ):
            if col_name in cols:
                op.drop_column("vendors", col_name)

    if "customers" in tables:
        cols = _column_names(bind, "customers")
        if "default_discount_pct" in cols:
            op.drop_column("customers", "default_discount_pct")
        if "price_tier" in cols:
            op.drop_column("customers", "price_tier")

    if "item_bom_components" in tables:
        op.drop_index(
            "ix_item_bom_components_component_item_id", table_name="item_bom_components"
        )
        op.drop_index(
            "ix_item_bom_components_parent_item_id", table_name="item_bom_components"
        )
        op.drop_index("ix_item_bom_components_id", table_name="item_bom_components")
        op.drop_table("item_bom_components")
