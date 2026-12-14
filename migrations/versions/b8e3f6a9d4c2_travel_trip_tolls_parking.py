"""Add tolls_parking_amount to travel_trips (ZAR Edition).

Revision ID: b8e3f6a9d4c2
Revises: a7d2e5f8c3b1
Create Date: 2026-12-14
"""

from alembic import op
import sqlalchemy as sa


revision = "b8e3f6a9d4c2"
down_revision = "a7d2e5f8c3b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("travel_trips") as batch_op:
        batch_op.add_column(
            sa.Column(
                "tolls_parking_amount",
                sa.Numeric(12, 2),
                nullable=False,
                server_default="0.00",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("travel_trips") as batch_op:
        batch_op.drop_column("tolls_parking_amount")
