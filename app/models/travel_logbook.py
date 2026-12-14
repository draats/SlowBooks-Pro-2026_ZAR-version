"""SARS-compliant Travel & Km Logbook models (South Africa ZAR Edition).

Tracks vehicles (with mandatory 1 March opening and 28 February closing
odometer readings per SARS tax year) and individual business trips
(Date, From, To, Business Purpose, optional Start/End Odometer, Distance km,
SARS prescribed rate per km, and optional link to a posted GL Expense).
"""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.database import Base


def _utcnow():
    return datetime.now(timezone.utc)


class TravelVehicle(Base):
    __tablename__ = "travel_vehicles"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    registration = Column(String(40), nullable=True)
    # "personal" (reimbursed by Pty Ltd or used by Sole Prop) or "company"
    ownership_type = Column(String(20), nullable=False, default="personal")
    tax_year_label = Column(String(20), nullable=False, default="2026/2027")
    tax_year_start = Column(Date, nullable=False)
    tax_year_end = Column(Date, nullable=False)
    opening_odometer = Column(Numeric(12, 1), nullable=True)
    closing_odometer = Column(Numeric(12, 1), nullable=True)
    # 2026/2027 SARS prescribed reimbursive rate: R4.95 / km
    rate_per_km = Column(Numeric(10, 2), nullable=False, default=Decimal("4.95"))
    is_active = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)

    trips = relationship(
        "TravelTrip",
        back_populates="vehicle",
        cascade="all, delete-orphan",
        order_by="TravelTrip.trip_date.desc(), TravelTrip.id.desc()",
    )


class TravelTrip(Base):
    __tablename__ = "travel_trips"

    id = Column(Integer, primary_key=True, index=True)
    vehicle_id = Column(
        Integer,
        ForeignKey("travel_vehicles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    trip_date = Column(Date, nullable=False, index=True)
    from_location = Column(String(200), nullable=False)
    to_location = Column(String(200), nullable=False)
    purpose = Column(String(300), nullable=False)
    customer_id = Column(
        Integer,
        ForeignKey("customers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    start_odometer = Column(Numeric(12, 1), nullable=True)
    end_odometer = Column(Numeric(12, 1), nullable=True)
    distance_km = Column(Numeric(10, 1), nullable=False)
    rate_per_km = Column(Numeric(10, 2), nullable=False, default=Decimal("4.95"))
    claim_amount = Column(Numeric(12, 2), nullable=False)
    tolls_parking_amount = Column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    posted_transaction_id = Column(
        Integer,
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    posted_at = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)

    vehicle = relationship("TravelVehicle", back_populates="trips")
    customer = relationship("Customer")
    posted_transaction = relationship("Transaction")
