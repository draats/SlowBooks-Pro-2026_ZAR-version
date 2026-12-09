"""add South African VAT fields to contacts, documents, lines, and ledger

Adds:
- customers / vendors: vat_number, company_reg_number
- invoices / credit_memos / bills / vendor_credits: vat_inclusive
- credit_memos: reason (SARS Section 21 reason for credit note)
- invoice_lines / credit_memo_lines: vat_code
- bill_lines / vendor_credit_lines / transaction_lines: vat_code, is_capital_goods

Idempotent, column by column (a database built by create_all already has them).

Revision ID: e3b5a7c9d1f2
Revises: d2a4f6b8c0e1
Create Date: 2026-12-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e3b5a7c9d1f2"
down_revision: Union[str, None] = "d2a4f6b8c0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_ADDITIONS: list[tuple[str, list[tuple[str, sa.Column]]]] = [
    (
        "customers",
        [
            ("vat_number", sa.Column("vat_number", sa.String(50), nullable=True)),
            (
                "company_reg_number",
                sa.Column("company_reg_number", sa.String(50), nullable=True),
            ),
        ],
    ),
    (
        "vendors",
        [
            ("vat_number", sa.Column("vat_number", sa.String(50), nullable=True)),
            (
                "company_reg_number",
                sa.Column("company_reg_number", sa.String(50), nullable=True),
            ),
        ],
    ),
    (
        "invoices",
        [
            (
                "vat_inclusive",
                sa.Column(
                    "vat_inclusive",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                ),
            ),
        ],
    ),
    (
        "invoice_lines",
        [
            ("vat_code", sa.Column("vat_code", sa.String(20), nullable=True)),
        ],
    ),
    (
        "credit_memos",
        [
            (
                "vat_inclusive",
                sa.Column(
                    "vat_inclusive",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                ),
            ),
            ("reason", sa.Column("reason", sa.String(255), nullable=True)),
        ],
    ),
    (
        "credit_memo_lines",
        [
            ("vat_code", sa.Column("vat_code", sa.String(20), nullable=True)),
        ],
    ),
    (
        "bills",
        [
            (
                "vat_inclusive",
                sa.Column(
                    "vat_inclusive",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                ),
            ),
        ],
    ),
    (
        "bill_lines",
        [
            ("vat_code", sa.Column("vat_code", sa.String(20), nullable=True)),
            (
                "is_capital_goods",
                sa.Column(
                    "is_capital_goods",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                ),
            ),
        ],
    ),
    (
        "vendor_credits",
        [
            (
                "vat_inclusive",
                sa.Column(
                    "vat_inclusive",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                ),
            ),
        ],
    ),
    (
        "vendor_credit_lines",
        [
            ("vat_code", sa.Column("vat_code", sa.String(20), nullable=True)),
            (
                "is_capital_goods",
                sa.Column(
                    "is_capital_goods",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                ),
            ),
        ],
    ),
    (
        "transaction_lines",
        [
            ("vat_code", sa.Column("vat_code", sa.String(20), nullable=True)),
            (
                "is_capital_goods",
                sa.Column(
                    "is_capital_goods",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.false(),
                ),
            ),
        ],
    ),
]


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())
    for table, cols in _ADDITIONS:
        if table not in existing_tables:
            continue
        have = {c["name"] for c in insp.get_columns(table)}
        to_add = [col for name, col in cols if name not in have]
        if not to_add:
            continue
        with op.batch_alter_table(table) as batch:
            for col in to_add:
                batch.add_column(col)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_tables = set(insp.get_table_names())
    for table, cols in reversed(_ADDITIONS):
        if table not in existing_tables:
            continue
        have = {c["name"] for c in insp.get_columns(table)}
        drop_names = [name for name, _col in reversed(cols) if name in have]
        if not drop_names:
            continue
        with op.batch_alter_table(table) as batch:
            for name in drop_names:
                batch.drop_column(name)
