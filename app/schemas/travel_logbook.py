"""Pydantic schemas for SARS Travel & Km Logbook."""

from datetime import date, datetime
from typing import List, Optional

from pydantic import Field

from app.schemas.common import StrictModel


class VehicleCreate(StrictModel):
    name: str = Field(..., min_length=1, max_length=120)
    registration: Optional[str] = Field(default=None, max_length=40)
    ownership_type: str = Field(default="personal")  # "personal" | "company"
    tax_year_label: Optional[str] = Field(default=None, max_length=20)
    tax_year_start: Optional[date] = None
    tax_year_end: Optional[date] = None
    opening_odometer: Optional[float] = None
    closing_odometer: Optional[float] = None
    rate_per_km: float = Field(default=4.95, gt=0)
    notes: Optional[str] = None


class VehicleUpdate(StrictModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    registration: Optional[str] = Field(default=None, max_length=40)
    ownership_type: Optional[str] = None
    tax_year_label: Optional[str] = Field(default=None, max_length=20)
    tax_year_start: Optional[date] = None
    tax_year_end: Optional[date] = None
    opening_odometer: Optional[float] = None
    closing_odometer: Optional[float] = None
    rate_per_km: Optional[float] = Field(default=None, gt=0)
    is_active: Optional[bool] = None
    notes: Optional[str] = None


class VehicleOut(StrictModel):
    id: int
    name: str
    registration: str = ""
    ownership_type: str
    tax_year_label: str
    tax_year_start: date
    tax_year_end: date
    opening_odometer: Optional[float] = None
    closing_odometer: Optional[float] = None
    rate_per_km: float
    is_active: bool
    notes: str = ""
    trip_count: int = 0
    business_km: float = 0.0
    total_annual_km: Optional[float] = None
    private_km: Optional[float] = None
    business_pct: Optional[float] = None
    total_claim_amount: float = 0.0
    total_tolls_parking: float = 0.0
    unposted_count: int = 0
    unposted_km: float = 0.0
    unposted_claim_amount: float = 0.0
    unposted_tolls_parking: float = 0.0


class TripCreate(StrictModel):
    vehicle_id: int
    trip_date: date
    from_location: str = Field(..., min_length=1, max_length=200)
    to_location: str = Field(..., min_length=1, max_length=200)
    purpose: str = Field(..., min_length=1, max_length=300)
    customer_id: Optional[int] = None
    start_odometer: Optional[float] = None
    end_odometer: Optional[float] = None
    distance_km: Optional[float] = None
    rate_per_km: Optional[float] = Field(default=None, gt=0)
    tolls_parking_amount: float = Field(default=0.0, ge=0)
    notes: Optional[str] = None
    pending_attachments: Optional[List[str]] = None


class TripUpdate(StrictModel):
    vehicle_id: Optional[int] = None
    trip_date: Optional[date] = None
    from_location: Optional[str] = Field(default=None, min_length=1, max_length=200)
    to_location: Optional[str] = Field(default=None, min_length=1, max_length=200)
    purpose: Optional[str] = Field(default=None, min_length=1, max_length=300)
    customer_id: Optional[int] = None
    start_odometer: Optional[float] = None
    end_odometer: Optional[float] = None
    distance_km: Optional[float] = None
    rate_per_km: Optional[float] = Field(default=None, gt=0)
    tolls_parking_amount: Optional[float] = Field(default=None, ge=0)
    notes: Optional[str] = None


class TripOut(StrictModel):
    id: int
    vehicle_id: int
    vehicle_name: str = ""
    vehicle_registration: str = ""
    trip_date: date
    from_location: str
    to_location: str
    purpose: str
    customer_id: Optional[int] = None
    customer_name: str = ""
    start_odometer: Optional[float] = None
    end_odometer: Optional[float] = None
    distance_km: float
    rate_per_km: float
    claim_amount: float
    tolls_parking_amount: float = 0.0
    total_claim_amount: float = 0.0
    posted_transaction_id: Optional[int] = None
    posted_at: Optional[datetime] = None
    notes: str = ""
    receipt_count: int = 0


class PostClaimRequest(StrictModel):
    trip_ids: List[int] = Field(..., min_length=1)
    expense_date: date
    expense_account_id: int
    tolls_expense_account_id: Optional[int] = None
    paid_from_account_id: int
    payee: str = Field(default="Director / Owner Travel Reimbursement", min_length=1, max_length=200)
    reference: Optional[str] = Field(default=None, max_length=60)
    notes: Optional[str] = None
