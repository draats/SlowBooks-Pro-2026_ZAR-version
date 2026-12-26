"""ZA Tier 3: South African Payroll (PAYE/UIF/SDL/EMP201/EMP501) tables.

Revision ID: b9e4c2a1d8f3
Revises: a7d2e9f1c4b8
Create Date: 2026-12-26 17:25:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b9e4c2a1d8f3"
down_revision: Union[str, None] = "a7d2e9f1c4b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_names(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def upgrade() -> None:
    bind = op.get_bind()
    tables = _table_names(bind)

    if "sa_payroll_runs" not in tables:
        op.create_table(
            "sa_payroll_runs",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column("pay_period", sa.String(7), nullable=False),
            sa.Column("pay_date", sa.Date(), nullable=False),
            sa.Column(
                "include_sdl", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
            sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
            sa.Column(
                "total_gross", sa.Numeric(15, 2), nullable=False, server_default="0"
            ),
            sa.Column(
                "total_paye", sa.Numeric(15, 2), nullable=False, server_default="0"
            ),
            sa.Column(
                "total_uif_employee",
                sa.Numeric(15, 2),
                nullable=False,
                server_default="0",
            ),
            sa.Column(
                "total_uif_employer",
                sa.Numeric(15, 2),
                nullable=False,
                server_default="0",
            ),
            sa.Column(
                "total_sdl", sa.Numeric(15, 2), nullable=False, server_default="0"
            ),
            sa.Column(
                "total_net", sa.Numeric(15, 2), nullable=False, server_default="0"
            ),
            sa.Column(
                "total_cost_to_company",
                sa.Numeric(15, 2),
                nullable=False,
                server_default="0",
            ),
            sa.Column(
                "transaction_id",
                sa.Integer(),
                sa.ForeignKey("transactions.id"),
                nullable=True,
            ),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=True,
            ),
        )
        op.create_index("ix_sa_payroll_runs_id", "sa_payroll_runs", ["id"])
        op.create_index(
            "ix_sa_payroll_runs_pay_period", "sa_payroll_runs", ["pay_period"]
        )

    if "sa_payroll_lines" not in tables:
        op.create_table(
            "sa_payroll_lines",
            sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
            sa.Column(
                "run_id",
                sa.Integer(),
                sa.ForeignKey("sa_payroll_runs.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "employee_id",
                sa.Integer(),
                sa.ForeignKey("employees.id"),
                nullable=True,
            ),
            sa.Column("employee_name", sa.String(200), nullable=False),
            sa.Column("id_number", sa.String(40), nullable=True),
            sa.Column("tax_number", sa.String(40), nullable=True),
            sa.Column(
                "age_band", sa.String(20), nullable=False, server_default="under_65"
            ),
            sa.Column(
                "medical_dependants", sa.Integer(), nullable=False, server_default="0"
            ),
            sa.Column(
                "gross_salary", sa.Numeric(15, 2), nullable=False, server_default="0"
            ),
            sa.Column(
                "other_allowances",
                sa.Numeric(15, 2),
                nullable=False,
                server_default="0",
            ),
            sa.Column("paye", sa.Numeric(15, 2), nullable=False, server_default="0"),
            sa.Column(
                "uif_employee", sa.Numeric(15, 2), nullable=False, server_default="0"
            ),
            sa.Column(
                "uif_employer", sa.Numeric(15, 2), nullable=False, server_default="0"
            ),
            sa.Column("sdl", sa.Numeric(15, 2), nullable=False, server_default="0"),
            sa.Column(
                "other_deductions",
                sa.Numeric(15, 2),
                nullable=False,
                server_default="0",
            ),
            sa.Column("net_pay", sa.Numeric(15, 2), nullable=False, server_default="0"),
            sa.Column("notes", sa.String(250), nullable=True),
        )
        op.create_index("ix_sa_payroll_lines_id", "sa_payroll_lines", ["id"])
        op.create_index("ix_sa_payroll_lines_run_id", "sa_payroll_lines", ["run_id"])


def downgrade() -> None:
    bind = op.get_bind()
    tables = _table_names(bind)

    if "sa_payroll_lines" in tables:
        op.drop_index("ix_sa_payroll_lines_run_id", table_name="sa_payroll_lines")
        op.drop_index("ix_sa_payroll_lines_id", table_name="sa_payroll_lines")
        op.drop_table("sa_payroll_lines")

    if "sa_payroll_runs" in tables:
        op.drop_index("ix_sa_payroll_runs_pay_period", table_name="sa_payroll_runs")
        op.drop_index("ix_sa_payroll_runs_id", table_name="sa_payroll_runs")
        op.drop_table("sa_payroll_runs")
