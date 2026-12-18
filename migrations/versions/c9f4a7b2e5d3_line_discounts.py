"""Add per-line product discount fields and customer PDF visibility toggle.

Revision ID: c9f4a7b2e5d3
Revises: b8e3f6a9d4c2
Create Date: 2026-12-18
"""

from alembic import op
import sqlalchemy as sa


revision = "c9f4a7b2e5d3"
down_revision = "b8e3f6a9d4c2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("invoices") as batch_op:
        batch_op.add_column(
            sa.Column(
                "show_discounts_on_pdf",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
    with op.batch_alter_table("invoice_lines") as batch_op:
        batch_op.add_column(
            sa.Column("original_rate", sa.Numeric(17, 4), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "discount_percent",
                sa.Numeric(6, 2),
                nullable=False,
                server_default="0",
            )
        )
    with op.batch_alter_table("estimates") as batch_op:
        batch_op.add_column(
            sa.Column(
                "show_discounts_on_pdf",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
    with op.batch_alter_table("estimate_lines") as batch_op:
        batch_op.add_column(
            sa.Column("original_rate", sa.Numeric(17, 4), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "discount_percent",
                sa.Numeric(6, 2),
                nullable=False,
                server_default="0",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("estimate_lines") as batch_op:
        batch_op.drop_column("discount_percent")
        batch_op.drop_column("original_rate")
    with op.batch_alter_table("estimates") as batch_op:
        batch_op.drop_column("show_discounts_on_pdf")
    with op.batch_alter_table("invoice_lines") as batch_op:
        batch_op.drop_column("discount_percent")
        batch_op.drop_column("original_rate")
    with op.batch_alter_table("invoices") as batch_op:
        batch_op.drop_column("show_discounts_on_pdf")
