"""add quote and proforma invoice fields to estimates

Adds document typing (quote / proforma / estimate), PO number, multi-currency
columns (currency, exchange_rate), and a self-link (converted_proforma_id) for
Quote -> Proforma Invoice conversion.

Idempotent, column by column (a database built by create_all already has them).

Revision ID: d2a4f6b8c0e1
Revises: c1128e5a7d0f
Create Date: 2026-12-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d2a4f6b8c0e1"
down_revision: Union[str, None] = "c1128e5a7d0f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "estimates"


def _have(insp) -> set[str]:
    return {c["name"] for c in insp.get_columns(TABLE)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if TABLE not in insp.get_table_names():
        return
    have = _have(insp)
    to_add = []
    if "doc_type" not in have:
        to_add.append(
            sa.Column(
                "doc_type",
                sa.String(20),
                nullable=False,
                server_default="quote",
            )
        )
    if "po_number" not in have:
        to_add.append(sa.Column("po_number", sa.String(100), nullable=True))
    if "currency" not in have:
        to_add.append(sa.Column("currency", sa.String(3), nullable=True))
    if "exchange_rate" not in have:
        to_add.append(sa.Column("exchange_rate", sa.Numeric(18, 8), nullable=True))
    if "converted_proforma_id" not in have:
        to_add.append(
            sa.Column("converted_proforma_id", sa.Integer(), nullable=True)
        )
    if not to_add:
        return
    with op.batch_alter_table(TABLE) as batch:
        for col in to_add:
            batch.add_column(col)


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if TABLE not in insp.get_table_names():
        return
    have = _have(insp)
    drop_names = [
        name
        for name in (
            "converted_proforma_id",
            "exchange_rate",
            "currency",
            "po_number",
            "doc_type",
        )
        if name in have
    ]
    if not drop_names:
        return
    with op.batch_alter_table(TABLE) as batch:
        for name in drop_names:
            batch.drop_column(name)
