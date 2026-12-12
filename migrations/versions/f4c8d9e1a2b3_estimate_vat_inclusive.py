"""Add vat_inclusive to estimates (Quotes & Proforma Invoices)

Revision ID: f4c8d9e1a2b3
Revises: e3b5a7c9d1f2
Create Date: 2026-12-12
"""

from alembic import op
import sqlalchemy as sa


revision = "f4c8d9e1a2b3"
down_revision = "e3b5a7c9d1f2"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if not _has_column("estimates", "vat_inclusive"):
        op.add_column(
            "estimates",
            sa.Column(
                "vat_inclusive",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )


def downgrade() -> None:
    if _has_column("estimates", "vat_inclusive"):
        op.drop_column("estimates", "vat_inclusive")
