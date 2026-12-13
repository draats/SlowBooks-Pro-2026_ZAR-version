"""Add SARS Travel & Km Logbook tables (travel_vehicles, travel_trips)

Revision ID: a7d2e5f8c3b1
Revises: f4c8d9e1a2b3
Create Date: 2026-12-13
"""

from alembic import op
import sqlalchemy as sa


revision = "a7d2e5f8c3b1"
down_revision = "f4c8d9e1a2b3"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return name in insp.get_table_names()


def upgrade() -> None:
    if not _has_table("travel_vehicles"):
        op.create_table(
            "travel_vehicles",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("registration", sa.String(40), nullable=True),
            sa.Column(
                "ownership_type",
                sa.String(20),
                nullable=False,
                server_default="personal",
            ),
            sa.Column(
                "tax_year_label",
                sa.String(20),
                nullable=False,
                server_default="2026/2027",
            ),
            sa.Column("tax_year_start", sa.Date(), nullable=False),
            sa.Column("tax_year_end", sa.Date(), nullable=False),
            sa.Column("opening_odometer", sa.Numeric(12, 1), nullable=True),
            sa.Column("closing_odometer", sa.Numeric(12, 1), nullable=True),
            sa.Column(
                "rate_per_km",
                sa.Numeric(10, 2),
                nullable=False,
                server_default="4.95",
            ),
            sa.Column(
                "is_active",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            ),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_travel_vehicles_id", "travel_vehicles", ["id"])

    if not _has_table("travel_trips"):
        op.create_table(
            "travel_trips",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column(
                "vehicle_id",
                sa.Integer(),
                sa.ForeignKey("travel_vehicles.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("trip_date", sa.Date(), nullable=False),
            sa.Column("from_location", sa.String(200), nullable=False),
            sa.Column("to_location", sa.String(200), nullable=False),
            sa.Column("purpose", sa.String(300), nullable=False),
            sa.Column(
                "customer_id",
                sa.Integer(),
                sa.ForeignKey("customers.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("start_odometer", sa.Numeric(12, 1), nullable=True),
            sa.Column("end_odometer", sa.Numeric(12, 1), nullable=True),
            sa.Column("distance_km", sa.Numeric(10, 1), nullable=False),
            sa.Column(
                "rate_per_km",
                sa.Numeric(10, 2),
                nullable=False,
                server_default="4.95",
            ),
            sa.Column("claim_amount", sa.Numeric(12, 2), nullable=False),
            sa.Column(
                "posted_transaction_id",
                sa.Integer(),
                sa.ForeignKey("transactions.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("posted_at", sa.DateTime(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_travel_trips_id", "travel_trips", ["id"])
        op.create_index("ix_travel_trips_vehicle_id", "travel_trips", ["vehicle_id"])
        op.create_index("ix_travel_trips_trip_date", "travel_trips", ["trip_date"])
        op.create_index("ix_travel_trips_customer_id", "travel_trips", ["customer_id"])
        op.create_index(
            "ix_travel_trips_posted_transaction_id",
            "travel_trips",
            ["posted_transaction_id"],
        )


def downgrade() -> None:
    if _has_table("travel_trips"):
        op.drop_table("travel_trips")
    if _has_table("travel_vehicles"):
        op.drop_table("travel_vehicles")
