"""SARS-compliant Travel & Km Logbook routes (South Africa ZAR Edition).

Provides:
- Vehicle & tax-year odometer management (mandatory 1 Mar opening / 28 Feb closing)
- Business trip logging (Date, From -> To, Purpose, Distance km, optional Odometer)
- One-click GL posting of reimbursive travel claims as balanced SlowBooks Expenses
  (DR Travel/Motor Expense, CR Bank or Shareholder/Director Loan — 0% VAT)
- SARS method comparison (Prescribed Rate R4.95/km vs Actual Vehicle Costs x Business %)
- SARS-compliant CSV and forest-green A4 PDF logbook exports
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import io
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models.accounts import Account
from app.models.attachments import Attachment
from app.models.contacts import Customer
from app.models.transactions import Transaction, TransactionLine
from app.models.travel_logbook import TravelTrip, TravelVehicle
from app.schemas.travel_logbook import (
    PostClaimRequest,
    TripCreate,
    TripOut,
    TripUpdate,
    VehicleCreate,
    VehicleOut,
    VehicleUpdate,
)
from app.services import file_store, pending_attachments
from app.services.accounting import create_journal_entry
from app.services.closing_date import check_closing_date
from app.services.csv_export import _SafeWriter
from app.services.pdf_service import _render, render_pdf
from app.services.purchase_posting import refuse_control_account
from app.services.settings_service import get_all_settings

router = APIRouter(prefix="/api/travel-logbook", tags=["travel_logbook"])

SARS_DEFAULT_RATE_2026_2027 = Decimal("4.95")
ALLOWED_PAID_FROM_TYPES = ("asset", "liability", "equity")
ALLOWED_OWNERSHIP_TYPES = ("personal", "company")

# Account name tokens used when estimating actual vehicle costs in the ledger
_VEHICLE_ACCOUNT_KEYWORDS = (
    "motor",
    "vehicle",
    "fuel",
    "petrol",
    "diesel",
    "auto",
    "car ",
    "transport",
    "travel",
)


def _current_sa_tax_year(ref: Optional[date] = None) -> tuple[str, date, date]:
    """Return (label, start, end) for the South African 1 Mar – 28/29 Feb tax year."""
    today = ref or date.today()
    start_year = today.year if today.month >= 3 else today.year - 1
    end_year = start_year + 1
    # Handle leap year February cleanly
    feb_last = 29 if (end_year % 4 == 0 and (end_year % 100 != 0 or end_year % 400 == 0)) else 28
    return (
        f"{start_year}/{end_year}",
        date(start_year, 3, 1),
        date(end_year, 2, feb_last),
    )


def _round2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _round1(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _voided_expense_ids(db: Session, txn_ids: list[int]) -> set[int]:
    if not txn_ids:
        return set()
    rows = (
        db.query(Transaction.source_id)
        .filter(
            Transaction.source_type == "expense_void",
            Transaction.source_id.in_(txn_ids),
        )
        .all()
    )
    return {r[0] for r in rows}


def _active_posted_id(trip: TravelTrip, voided_ids: set[int]) -> Optional[int]:
    """Return posted_transaction_id only if the linked expense hasn't been voided."""
    if trip.posted_transaction_id and trip.posted_transaction_id not in voided_ids:
        return trip.posted_transaction_id
    return None


def _serialize_vehicle(v: TravelVehicle, trips: list[TravelTrip], voided_ids: set[int]) -> VehicleOut:
    biz_km = sum((Decimal(str(t.distance_km)) for t in trips), Decimal("0"))
    total_km_claim = sum((Decimal(str(t.claim_amount)) for t in trips), Decimal("0"))
    total_tolls = sum((Decimal(str(t.tolls_parking_amount or 0)) for t in trips), Decimal("0"))
    total_claim = total_km_claim + total_tolls
    unposted = [t for t in trips if _active_posted_id(t, voided_ids) is None]
    unposted_km = sum((Decimal(str(t.distance_km)) for t in unposted), Decimal("0"))
    unposted_km_claim = sum((Decimal(str(t.claim_amount)) for t in unposted), Decimal("0"))
    unposted_tolls = sum((Decimal(str(t.tolls_parking_amount or 0)) for t in unposted), Decimal("0"))
    unposted_claim = unposted_km_claim + unposted_tolls

    total_annual_km: Optional[float] = None
    private_km: Optional[float] = None
    business_pct: Optional[float] = None
    if v.opening_odometer is not None and v.closing_odometer is not None:
        diff = Decimal(str(v.closing_odometer)) - Decimal(str(v.opening_odometer))
        if diff > 0:
            total_annual_km = float(_round1(diff))
            priv = max(Decimal("0"), diff - biz_km)
            private_km = float(_round1(priv))
            pct = min(Decimal("100"), (biz_km / diff) * Decimal("100"))
            business_pct = float(_round2(pct))

    return VehicleOut(
        id=v.id,
        name=v.name,
        registration=v.registration or "",
        ownership_type=v.ownership_type or "personal",
        tax_year_label=v.tax_year_label or "",
        tax_year_start=v.tax_year_start,
        tax_year_end=v.tax_year_end,
        opening_odometer=float(v.opening_odometer) if v.opening_odometer is not None else None,
        closing_odometer=float(v.closing_odometer) if v.closing_odometer is not None else None,
        rate_per_km=float(v.rate_per_km),
        is_active=bool(v.is_active),
        notes=v.notes or "",
        trip_count=len(trips),
        business_km=float(_round1(biz_km)),
        total_annual_km=total_annual_km,
        private_km=private_km,
        business_pct=business_pct,
        total_claim_amount=float(_round2(total_claim)),
        total_tolls_parking=float(_round2(total_tolls)),
        unposted_count=len(unposted),
        unposted_km=float(_round1(unposted_km)),
        unposted_claim_amount=float(_round2(unposted_claim)),
        unposted_tolls_parking=float(_round2(unposted_tolls)),
    )


def _trip_receipt_counts(db: Session, trip_ids: list[int]) -> dict[int, int]:
    if not trip_ids:
        return {}
    rows = (
        db.query(Attachment.entity_id, func.count(Attachment.id))
        .filter(
            Attachment.entity_type == "travel_trip",
            Attachment.entity_id.in_(trip_ids),
            Attachment.employee_id.is_(None),
        )
        .group_by(Attachment.entity_id)
        .all()
    )
    return {int(eid): int(cnt) for eid, cnt in rows}


def _serialize_trip(
    t: TravelTrip,
    voided_ids: set[int],
    receipt_counts: Optional[dict[int, int]] = None,
) -> TripOut:
    active_txn = _active_posted_id(t, voided_ids)
    km_claim = _round2(Decimal(str(t.claim_amount)))
    tolls = _round2(Decimal(str(t.tolls_parking_amount or 0)))
    return TripOut(
        id=t.id,
        vehicle_id=t.vehicle_id,
        vehicle_name=t.vehicle.name if t.vehicle else "",
        vehicle_registration=(t.vehicle.registration or "") if t.vehicle else "",
        trip_date=t.trip_date,
        from_location=t.from_location,
        to_location=t.to_location,
        purpose=t.purpose,
        customer_id=t.customer_id,
        customer_name=t.customer.name if t.customer else "",
        start_odometer=float(t.start_odometer) if t.start_odometer is not None else None,
        end_odometer=float(t.end_odometer) if t.end_odometer is not None else None,
        distance_km=float(t.distance_km),
        rate_per_km=float(t.rate_per_km),
        claim_amount=float(km_claim),
        tolls_parking_amount=float(tolls),
        total_claim_amount=float(_round2(km_claim + tolls)),
        posted_transaction_id=active_txn,
        posted_at=t.posted_at if active_txn else None,
        notes=t.notes or "",
        receipt_count=(receipt_counts or {}).get(t.id, 0),
    )


def _resolve_distance(
    distance_km: Optional[float],
    start_odo: Optional[float],
    end_odo: Optional[float],
) -> Decimal:
    if start_odo is not None and end_odo is not None:
        if end_odo <= start_odo:
            raise HTTPException(
                status_code=400,
                detail="End odometer must be greater than start odometer",
            )
        calc = _round1(Decimal(str(end_odo)) - Decimal(str(start_odo)))
        if distance_km is None or distance_km <= 0:
            return calc
    if distance_km is None or distance_km <= 0:
        raise HTTPException(
            status_code=400,
            detail="Enter a positive distance in km (or both start and end odometer readings)",
        )
    return _round1(Decimal(str(distance_km)))


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", (text or "Logbook").strip()).strip("_") or "Logbook"


# ---------------------------------------------------------------------------
# Vehicles
# ---------------------------------------------------------------------------


@router.get("/vehicles", response_model=list[VehicleOut])
def list_vehicles(
    include_inactive: bool = Query(False),
    db: Session = Depends(get_db),
):
    q = db.query(TravelVehicle).options(joinedload(TravelVehicle.trips))
    if not include_inactive:
        q = q.filter(TravelVehicle.is_active.is_(True))
    vehicles = q.order_by(TravelVehicle.tax_year_start.desc(), TravelVehicle.id.desc()).all()
    all_txn_ids = [
        t.posted_transaction_id
        for v in vehicles
        for t in v.trips
        if t.posted_transaction_id
    ]
    voided = _voided_expense_ids(db, all_txn_ids)
    return [_serialize_vehicle(v, v.trips, voided) for v in vehicles]


@router.post("/vehicles", response_model=VehicleOut)
def create_vehicle(data: VehicleCreate, db: Session = Depends(get_db)):
    if data.ownership_type not in ALLOWED_OWNERSHIP_TYPES:
        raise HTTPException(status_code=400, detail="ownership_type must be 'personal' or 'company'")

    default_label, default_start, default_end = _current_sa_tax_year()
    fy_start = data.tax_year_start or default_start
    fy_end = data.tax_year_end or default_end
    if fy_end < fy_start:
        raise HTTPException(status_code=400, detail="Tax year end date must be after start date")
    fy_label = (data.tax_year_label or "").strip() or f"{fy_start.year}/{fy_end.year}"

    if (
        data.opening_odometer is not None
        and data.closing_odometer is not None
        and data.closing_odometer < data.opening_odometer
    ):
        raise HTTPException(status_code=400, detail="Closing odometer cannot be less than opening odometer")

    v = TravelVehicle(
        name=data.name.strip(),
        registration=(data.registration or "").strip().upper() or None,
        ownership_type=data.ownership_type,
        tax_year_label=fy_label,
        tax_year_start=fy_start,
        tax_year_end=fy_end,
        opening_odometer=_round1(Decimal(str(data.opening_odometer))) if data.opening_odometer is not None else None,
        closing_odometer=_round1(Decimal(str(data.closing_odometer))) if data.closing_odometer is not None else None,
        rate_per_km=_round2(Decimal(str(data.rate_per_km))),
        notes=(data.notes or "").strip() or None,
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return _serialize_vehicle(v, [], set())


@router.put("/vehicles/{vehicle_id}", response_model=VehicleOut)
def update_vehicle(vehicle_id: int, data: VehicleUpdate, db: Session = Depends(get_db)):
    v = (
        db.query(TravelVehicle)
        .options(joinedload(TravelVehicle.trips))
        .filter(TravelVehicle.id == vehicle_id)
        .first()
    )
    if not v:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    if data.name is not None:
        v.name = data.name.strip()
    if data.registration is not None:
        v.registration = data.registration.strip().upper() or None
    if data.ownership_type is not None:
        if data.ownership_type not in ALLOWED_OWNERSHIP_TYPES:
            raise HTTPException(status_code=400, detail="ownership_type must be 'personal' or 'company'")
        v.ownership_type = data.ownership_type
    if data.tax_year_start is not None:
        v.tax_year_start = data.tax_year_start
    if data.tax_year_end is not None:
        v.tax_year_end = data.tax_year_end
    if v.tax_year_end < v.tax_year_start:
        raise HTTPException(status_code=400, detail="Tax year end date must be after start date")
    if data.tax_year_label is not None:
        v.tax_year_label = data.tax_year_label.strip() or f"{v.tax_year_start.year}/{v.tax_year_end.year}"
    if "opening_odometer" in data.model_fields_set:
        v.opening_odometer = (
            _round1(Decimal(str(data.opening_odometer)))
            if data.opening_odometer is not None
            else None
        )
    if "closing_odometer" in data.model_fields_set:
        v.closing_odometer = (
            _round1(Decimal(str(data.closing_odometer)))
            if data.closing_odometer is not None
            else None
        )
    if (
        v.opening_odometer is not None
        and v.closing_odometer is not None
        and v.closing_odometer < v.opening_odometer
    ):
        raise HTTPException(status_code=400, detail="Closing odometer cannot be less than opening odometer")
    if data.rate_per_km is not None:
        v.rate_per_km = _round2(Decimal(str(data.rate_per_km)))
    if data.is_active is not None:
        v.is_active = bool(data.is_active)
    if data.notes is not None:
        v.notes = data.notes.strip() or None

    db.commit()
    db.refresh(v)
    voided = _voided_expense_ids(
        db, [t.posted_transaction_id for t in v.trips if t.posted_transaction_id]
    )
    return _serialize_vehicle(v, v.trips, voided)


@router.delete("/vehicles/{vehicle_id}")
def delete_vehicle(vehicle_id: int, db: Session = Depends(get_db)):
    v = (
        db.query(TravelVehicle)
        .options(joinedload(TravelVehicle.trips))
        .filter(TravelVehicle.id == vehicle_id)
        .first()
    )
    if not v:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    voided = _voided_expense_ids(
        db, [t.posted_transaction_id for t in v.trips if t.posted_transaction_id]
    )
    if any(_active_posted_id(t, voided) is not None for t in v.trips):
        raise HTTPException(
            status_code=400,
            detail="Cannot delete a vehicle with posted travel claims. Mark it inactive instead.",
        )

    for t in v.trips:
        file_store.delete_record_attachments(db, "travel_trip", t.id)
    db.delete(v)
    db.commit()
    return {"deleted": True, "id": vehicle_id}


# ---------------------------------------------------------------------------
# Trips
# ---------------------------------------------------------------------------


def _query_trips(
    db: Session,
    vehicle_id: Optional[int] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> list[TravelTrip]:
    q = db.query(TravelTrip).options(
        joinedload(TravelTrip.vehicle),
        joinedload(TravelTrip.customer),
    )
    if vehicle_id is not None:
        q = q.filter(TravelTrip.vehicle_id == vehicle_id)
    if start_date is not None:
        q = q.filter(TravelTrip.trip_date >= start_date)
    if end_date is not None:
        q = q.filter(TravelTrip.trip_date <= end_date)
    return q.order_by(TravelTrip.trip_date.desc(), TravelTrip.id.desc()).all()


@router.get("/trips", response_model=list[TripOut])
def list_trips(
    vehicle_id: Optional[int] = Query(None),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    status: str = Query("all"),  # all | unposted | posted
    db: Session = Depends(get_db),
):
    trips = _query_trips(db, vehicle_id=vehicle_id, start_date=start_date, end_date=end_date)
    voided = _voided_expense_ids(
        db, [t.posted_transaction_id for t in trips if t.posted_transaction_id]
    )
    receipt_counts = _trip_receipt_counts(db, [t.id for t in trips])
    out = [_serialize_trip(t, voided, receipt_counts) for t in trips]
    if status == "unposted":
        out = [t for t in out if t.posted_transaction_id is None]
    elif status == "posted":
        out = [t for t in out if t.posted_transaction_id is not None]
    return out


@router.post("/trips", response_model=TripOut)
def create_trip(data: TripCreate, db: Session = Depends(get_db)):
    vehicle = db.query(TravelVehicle).filter(TravelVehicle.id == data.vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehicle not found")

    if data.customer_id is not None:
        cust = db.query(Customer).filter(Customer.id == data.customer_id).first()
        if not cust:
            raise HTTPException(status_code=404, detail="Customer not found")

    dist = _resolve_distance(data.distance_km, data.start_odometer, data.end_odometer)
    rate = _round2(Decimal(str(data.rate_per_km))) if data.rate_per_km is not None else Decimal(str(vehicle.rate_per_km))
    claim = _round2(dist * rate)
    tolls = _round2(Decimal(str(data.tolls_parking_amount or 0)))

    held = pending_attachments.take(db, data.pending_attachments)

    trip = TravelTrip(
        vehicle_id=vehicle.id,
        trip_date=data.trip_date,
        from_location=data.from_location.strip(),
        to_location=data.to_location.strip(),
        purpose=data.purpose.strip(),
        customer_id=data.customer_id,
        start_odometer=_round1(Decimal(str(data.start_odometer))) if data.start_odometer is not None else None,
        end_odometer=_round1(Decimal(str(data.end_odometer))) if data.end_odometer is not None else None,
        distance_km=dist,
        rate_per_km=rate,
        claim_amount=claim,
        tolls_parking_amount=tolls,
        notes=(data.notes or "").strip() or None,
    )
    db.add(trip)
    db.flush()
    if held:
        pending_attachments.bind(db, held, "travel_trip", trip.id)
    db.commit()
    db.refresh(trip)
    # Reload relationships for serialization
    trip = (
        db.query(TravelTrip)
        .options(joinedload(TravelTrip.vehicle), joinedload(TravelTrip.customer))
        .filter(TravelTrip.id == trip.id)
        .first()
    )
    receipt_counts = _trip_receipt_counts(db, [trip.id])
    return _serialize_trip(trip, set(), receipt_counts)


@router.put("/trips/{trip_id}", response_model=TripOut)
def update_trip(trip_id: int, data: TripUpdate, db: Session = Depends(get_db)):
    trip = (
        db.query(TravelTrip)
        .options(joinedload(TravelTrip.vehicle), joinedload(TravelTrip.customer))
        .filter(TravelTrip.id == trip_id)
        .first()
    )
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    voided = _voided_expense_ids(
        db, [trip.posted_transaction_id] if trip.posted_transaction_id else []
    )
    if _active_posted_id(trip, voided) is not None:
        raise HTTPException(
            status_code=400,
            detail="This trip has already been posted to Expenses. Void the linked expense first to edit it.",
        )

    if data.vehicle_id is not None and data.vehicle_id != trip.vehicle_id:
        v = db.query(TravelVehicle).filter(TravelVehicle.id == data.vehicle_id).first()
        if not v:
            raise HTTPException(status_code=404, detail="Vehicle not found")
        trip.vehicle_id = v.id
    if data.trip_date is not None:
        trip.trip_date = data.trip_date
    if data.from_location is not None:
        trip.from_location = data.from_location.strip()
    if data.to_location is not None:
        trip.to_location = data.to_location.strip()
    if data.purpose is not None:
        trip.purpose = data.purpose.strip()
    if "customer_id" in data.model_fields_set:
        if data.customer_id is not None:
            cust = db.query(Customer).filter(Customer.id == data.customer_id).first()
            if not cust:
                raise HTTPException(status_code=404, detail="Customer not found")
        trip.customer_id = data.customer_id

    start_o = float(trip.start_odometer) if trip.start_odometer is not None else None
    end_o = float(trip.end_odometer) if trip.end_odometer is not None else None
    dist_in = float(trip.distance_km)

    if "start_odometer" in data.model_fields_set:
        start_o = data.start_odometer
        trip.start_odometer = _round1(Decimal(str(start_o))) if start_o is not None else None
    if "end_odometer" in data.model_fields_set:
        end_o = data.end_odometer
        trip.end_odometer = _round1(Decimal(str(end_o))) if end_o is not None else None
    if "distance_km" in data.model_fields_set:
        dist_in = data.distance_km

    trip.distance_km = _resolve_distance(dist_in, start_o, end_o)
    if data.rate_per_km is not None:
        trip.rate_per_km = _round2(Decimal(str(data.rate_per_km)))
    trip.claim_amount = _round2(Decimal(str(trip.distance_km)) * Decimal(str(trip.rate_per_km)))
    if "tolls_parking_amount" in data.model_fields_set and data.tolls_parking_amount is not None:
        trip.tolls_parking_amount = _round2(Decimal(str(data.tolls_parking_amount)))
    if data.notes is not None:
        trip.notes = data.notes.strip() or None

    db.commit()
    trip = (
        db.query(TravelTrip)
        .options(joinedload(TravelTrip.vehicle), joinedload(TravelTrip.customer))
        .filter(TravelTrip.id == trip.id)
        .first()
    )
    receipt_counts = _trip_receipt_counts(db, [trip.id])
    return _serialize_trip(trip, voided, receipt_counts)


@router.delete("/trips/{trip_id}")
def delete_trip(trip_id: int, db: Session = Depends(get_db)):
    trip = db.query(TravelTrip).filter(TravelTrip.id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found")

    voided = _voided_expense_ids(
        db, [trip.posted_transaction_id] if trip.posted_transaction_id else []
    )
    if _active_posted_id(trip, voided) is not None:
        raise HTTPException(
            status_code=400,
            detail="Cannot delete a trip that has already been posted to Expenses.",
        )

    file_store.delete_record_attachments(db, "travel_trip", trip.id)
    db.delete(trip)
    db.commit()
    return {"deleted": True, "id": trip_id}


# ---------------------------------------------------------------------------
# One-Click Post Reimbursive Travel Claim to General Ledger (Expense)
# ---------------------------------------------------------------------------


@router.post("/post-claim")
def post_travel_claim(data: PostClaimRequest, db: Session = Depends(get_db)):
    """Post selected unposted business trips as one balanced Expense in the ledger.

    DR Travel / Motor Vehicle Expense (0% VAT — reimbursive travel is VAT-exempt/out of scope)
    CR Bank Account (immediate EFT reimbursement) or Shareholder/Director Loan Account
    """
    check_closing_date(db, data.expense_date)

    expense_acct = db.query(Account).filter(Account.id == data.expense_account_id).first()
    if not expense_acct:
        raise HTTPException(status_code=404, detail="Expense account not found")
    refuse_control_account(expense_acct, "The travel claim")

    tolls_acct = expense_acct
    if data.tolls_expense_account_id is not None:
        tolls_acct = db.query(Account).filter(Account.id == data.tolls_expense_account_id).first()
        if not tolls_acct:
            raise HTTPException(status_code=404, detail="Tolls & parking expense account not found")
        refuse_control_account(tolls_acct, "The tolls & parking claim")

    paid_from = db.query(Account).filter(Account.id == data.paid_from_account_id).first()
    if not paid_from:
        raise HTTPException(status_code=404, detail="Paid-from / credit account not found")
    if paid_from.account_type not in ALLOWED_PAID_FROM_TYPES:
        raise HTTPException(
            status_code=400,
            detail="Paid-from account must be a Bank/Asset, Liability (e.g. Director Loan), or Equity account",
        )
    if paid_from.id == expense_acct.id or paid_from.id == tolls_acct.id:
        raise HTTPException(status_code=400, detail="Expense and paid-from accounts must differ")

    trips = (
        db.query(TravelTrip)
        .options(joinedload(TravelTrip.vehicle))
        .filter(TravelTrip.id.in_(data.trip_ids))
        .order_by(TravelTrip.trip_date.asc(), TravelTrip.id.asc())
        .all()
    )
    if len(trips) != len(set(data.trip_ids)):
        raise HTTPException(status_code=404, detail="One or more selected trips were not found")

    voided = _voided_expense_ids(
        db, [t.posted_transaction_id for t in trips if t.posted_transaction_id]
    )
    already = [t.id for t in trips if _active_posted_id(t, voided) is not None]
    if already:
        raise HTTPException(
            status_code=400,
            detail=f"Trips {already} have already been posted to Expenses.",
        )

    total_km = sum((Decimal(str(t.distance_km)) for t in trips), Decimal("0"))
    total_km_claim = _round2(sum((Decimal(str(t.claim_amount)) for t in trips), Decimal("0")))
    total_tolls = _round2(sum((Decimal(str(t.tolls_parking_amount or 0)) for t in trips), Decimal("0")))
    total_claim = _round2(total_km_claim + total_tolls)
    if total_claim <= 0:
        raise HTTPException(status_code=400, detail="Total travel claim amount must be positive")

    min_d = trips[0].trip_date
    max_d = trips[-1].trip_date
    date_span = min_d.isoformat() if min_d == max_d else f"{min_d.isoformat()} to {max_d.isoformat()}"
    vehicle_names = sorted({t.vehicle.name for t in trips if t.vehicle})
    veh_str = ", ".join(vehicle_names)

    km_desc = (
        f"SARS Reimbursive Travel Claim: {total_km:.1f} km ({len(trips)} trip"
        f"{'s' if len(trips) != 1 else ''}, {date_span})"
    )
    if veh_str:
        km_desc += f" — {veh_str}"

    summary_desc = km_desc
    if total_tolls > 0:
        summary_desc += f" + R{total_tolls:,.2f} tolls/parking"
    if data.notes and data.notes.strip():
        summary_desc += f" | {data.notes.strip()}"

    payee = data.payee.strip()
    ref = (data.reference or "").strip() or f"KM-{data.expense_date.strftime('%Y%m%d')}"

    journal_lines = []
    if total_km_claim > 0:
        journal_lines.append({
            "account_id": expense_acct.id,
            "debit": total_km_claim,
            "credit": Decimal("0"),
            "description": km_desc,
            "vat_code": "out_of_scope",
            "is_capital_goods": False,
        })
    if total_tolls > 0:
        tolls_desc = (
            f"Business Tolls & Parking Reimbursement ({len(trips)} trip"
            f"{'s' if len(trips) != 1 else ''}, {date_span} — SARS s8(1)(b) pass-through)"
        )
        journal_lines.append({
            "account_id": tolls_acct.id,
            "debit": total_tolls,
            "credit": Decimal("0"),
            "description": tolls_desc,
            "vat_code": "out_of_scope",
            "is_capital_goods": False,
        })
    journal_lines.append({
        "account_id": paid_from.id,
        "debit": Decimal("0"),
        "credit": total_claim,
        "description": (
            f"Travel & tolls reimbursement — {payee}"
            if total_tolls > 0
            else f"Travel reimbursement — {payee}"
        ),
    })

    txn = create_journal_entry(
        db,
        data.expense_date,
        f"Expense: {payee}",
        journal_lines,
        source_type="expense",
        reference=ref,
    )
    txn.memo = summary_desc
    db.flush()

    now = datetime.now(timezone.utc)
    for t in trips:
        t.posted_transaction_id = txn.id
        t.posted_at = now

    # Copy any tollgate/parking receipt attachments from the claimed trips onto
    # the posted Expense so auditors & bookkeepers can view proof right inside Expenses too.
    trip_ids_list = [t.id for t in trips]
    trip_attachments = (
        db.query(Attachment)
        .filter(
            Attachment.entity_type == "travel_trip",
            Attachment.entity_id.in_(trip_ids_list),
            Attachment.employee_id.is_(None),
        )
        .order_by(Attachment.id.asc())
        .all()
    )
    copied_receipts = 0
    for att in trip_attachments:
        raw = None if att.missing else file_store.read_data(db, att.stored_file_id)
        if raw is None:
            continue
        file_store.add_attachment(
            db,
            entity_type="expense",
            entity_id=txn.id,
            filename=att.filename,
            content_type=att.mime_type,
            data=raw,
        )
        copied_receipts += 1

    db.commit()
    return {
        "success": True,
        "transaction_id": txn.id,
        "trip_count": len(trips),
        "total_km": float(_round1(total_km)),
        "total_km_claim": float(total_km_claim),
        "total_tolls_parking": float(total_tolls),
        "total_claim": float(total_claim),
        "reference": ref,
        "expense_account": expense_acct.name,
        "tolls_expense_account": tolls_acct.name if total_tolls > 0 else None,
        "paid_from_account": paid_from.name,
        "receipts_copied": copied_receipts,
    }


# ---------------------------------------------------------------------------
# SARS Summary & Method Comparison (Prescribed Rate vs Actual Vehicle Costs)
# ---------------------------------------------------------------------------


@router.get("/summary")
def logbook_summary(
    vehicle_id: Optional[int] = Query(None),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    db: Session = Depends(get_db),
):
    default_label, default_start, default_end = _current_sa_tax_year()

    vehicle = None
    if vehicle_id is not None:
        vehicle = (
            db.query(TravelVehicle)
            .options(joinedload(TravelVehicle.trips))
            .filter(TravelVehicle.id == vehicle_id)
            .first()
        )
        if not vehicle:
            raise HTTPException(status_code=404, detail="Vehicle not found")
        start_date = start_date or vehicle.tax_year_start
        end_date = end_date or vehicle.tax_year_end
    else:
        start_date = start_date or default_start
        end_date = end_date or default_end

    trips = _query_trips(db, vehicle_id=vehicle_id, start_date=start_date, end_date=end_date)
    posted_ids_all = [t.posted_transaction_id for t in trips if t.posted_transaction_id]
    voided = _voided_expense_ids(db, posted_ids_all)
    active_posted_txn_ids = {
        tid for tid in posted_ids_all if tid not in voided
    }

    business_km = sum((Decimal(str(t.distance_km)) for t in trips), Decimal("0"))
    prescribed_total = _round2(sum((Decimal(str(t.claim_amount)) for t in trips), Decimal("0")))
    tolls_total = _round2(sum((Decimal(str(t.tolls_parking_amount or 0)) for t in trips), Decimal("0")))
    combined_total = _round2(prescribed_total + tolls_total)

    unposted_trips = [t for t in trips if _active_posted_id(t, voided) is None]
    unposted_km = sum((Decimal(str(t.distance_km)) for t in unposted_trips), Decimal("0"))
    unposted_claim = _round2(sum((Decimal(str(t.claim_amount)) for t in unposted_trips), Decimal("0")))
    unposted_tolls = _round2(sum((Decimal(str(t.tolls_parking_amount or 0)) for t in unposted_trips), Decimal("0")))
    unposted_combined = _round2(unposted_claim + unposted_tolls)

    posted_claim = _round2(prescribed_total - unposted_claim)
    posted_tolls = _round2(tolls_total - unposted_tolls)
    posted_combined = _round2(combined_total - unposted_combined)

    # Annual bookend odometer calculations (when a specific vehicle is chosen, or single active vehicle)
    total_annual_km: Optional[float] = None
    private_km: Optional[float] = None
    business_pct: Optional[float] = None
    opening_odo: Optional[float] = None
    closing_odo: Optional[float] = None
    ownership_type = vehicle.ownership_type if vehicle else "personal"
    rate_per_km = float(vehicle.rate_per_km) if vehicle else float(SARS_DEFAULT_RATE_2026_2027)

    if vehicle is not None:
        opening_odo = float(vehicle.opening_odometer) if vehicle.opening_odometer is not None else None
        closing_odo = float(vehicle.closing_odometer) if vehicle.closing_odometer is not None else None
        if vehicle.opening_odometer is not None and vehicle.closing_odometer is not None:
            diff = Decimal(str(vehicle.closing_odometer)) - Decimal(str(vehicle.opening_odometer))
            if diff > 0:
                total_annual_km = float(_round1(diff))
                private_km = float(_round1(max(Decimal("0"), diff - business_km)))
                business_pct = float(_round2(min(Decimal("100"), (business_km / diff) * Decimal("100"))))

    # Actual vehicle/fuel expenses recorded in the ledger in this period
    # (excluding posted reimbursive travel claim txns so we never double-count!)
    expense_accts = (
        db.query(Account)
        .filter(Account.account_type == "expense", Account.is_active.is_(True))
        .all()
    )
    matched_accts = [
        a for a in expense_accts
        if any(kw in (a.name or "").lower() for kw in _VEHICLE_ACCOUNT_KEYWORDS)
    ]
    matched_ids = [a.id for a in matched_accts]
    actual_vehicle_expenses = Decimal("0")
    if matched_ids:
        q_lines = (
            db.query(TransactionLine)
            .join(Transaction, TransactionLine.transaction_id == Transaction.id)
            .filter(
                TransactionLine.account_id.in_(matched_ids),
                Transaction.date >= start_date,
                Transaction.date <= end_date,
            )
        )
        if active_posted_txn_ids:
            q_lines = q_lines.filter(~Transaction.id.in_(active_posted_txn_ids))
        for ln in q_lines.all():
            actual_vehicle_expenses += Decimal(str(ln.debit or 0)) - Decimal(str(ln.credit or 0))
    actual_vehicle_expenses = _round2(max(Decimal("0"), actual_vehicle_expenses))

    actual_deductible: Optional[float] = None
    recommended_method = "prescribed"
    if business_pct is not None:
        actual_deductible = float(
            _round2(actual_vehicle_expenses * Decimal(str(business_pct)) / Decimal("100"))
        )
        if actual_deductible > float(prescribed_total):
            recommended_method = "actual"

    # SARS audit readiness checklist
    audit_checks = {
        "has_vehicle": vehicle is not None or db.query(TravelVehicle).count() > 0,
        "has_opening_odometer": opening_odo is not None,
        "has_closing_odometer": closing_odo is not None,
        "has_trips": len(trips) > 0,
        "all_trips_have_purpose": all(bool((t.purpose or "").strip() and (t.to_location or "").strip()) for t in trips),
    }

    return {
        "period_start": start_date.isoformat(),
        "period_end": end_date.isoformat(),
        "tax_year_label": vehicle.tax_year_label if vehicle else default_label,
        "vehicle_id": vehicle.id if vehicle else None,
        "vehicle_name": vehicle.name if vehicle else "All Vehicles",
        "ownership_type": ownership_type,
        "rate_per_km": rate_per_km,
        "opening_odometer": opening_odo,
        "closing_odometer": closing_odo,
        "trip_count": len(trips),
        "business_km": float(_round1(business_km)),
        "total_annual_km": total_annual_km,
        "private_km": private_km,
        "business_pct": business_pct,
        "prescribed_claim_total": float(prescribed_total),
        "tolls_parking_total": float(tolls_total),
        "combined_claim_total": float(combined_total),
        "posted_claim_total": float(posted_claim),
        "posted_tolls_parking": float(posted_tolls),
        "posted_combined_total": float(posted_combined),
        "unposted_count": len(unposted_trips),
        "unposted_km": float(_round1(unposted_km)),
        "unposted_claim_total": float(unposted_claim),
        "unposted_tolls_parking": float(unposted_tolls),
        "unposted_combined_total": float(unposted_combined),
        "actual_vehicle_expenses": float(actual_vehicle_expenses),
        "actual_vehicle_accounts": [a.name for a in matched_accts],
        "actual_deductible_estimate": actual_deductible,
        "recommended_method": recommended_method,
        "audit_checks": audit_checks,
    }


# ---------------------------------------------------------------------------
# SARS CSV & Forest-Green A4 PDF Exports
# ---------------------------------------------------------------------------


def build_travel_logbook_csv(
    db: Session,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    vehicle_id: Optional[int] = None,
) -> str:
    """Reusable SARS Travel Logbook CSV builder (also included in SARS 5-Year Audit ZIP)."""
    trips = _query_trips(db, vehicle_id=vehicle_id, start_date=start_date, end_date=end_date)
    voided = _voided_expense_ids(
        db, [t.posted_transaction_id for t in trips if t.posted_transaction_id]
    )
    receipt_counts = _trip_receipt_counts(db, [t.id for t in trips])

    buf = io.StringIO()
    w = _SafeWriter(buf)
    w.writerow([
        "Date",
        "Vehicle",
        "Registration",
        "From",
        "To",
        "Business Purpose",
        "Client",
        "Start Odometer",
        "End Odometer",
        "Business km",
        "Rate (R/km)",
        "Km Claim (R)",
        "Tolls & Parking (R)",
        "Total Claim (R)",
        "Receipts",
        "Posted Expense #",
        "Notes",
    ])
    for t in reversed(trips):  # chronological for SARS audit
        posted = _active_posted_id(t, voided)
        km_claim = _round2(Decimal(str(t.claim_amount)))
        tolls = _round2(Decimal(str(t.tolls_parking_amount or 0)))
        tot = _round2(km_claim + tolls)
        w.writerow([
            t.trip_date.isoformat(),
            t.vehicle.name if t.vehicle else "",
            (t.vehicle.registration or "") if t.vehicle else "",
            t.from_location,
            t.to_location,
            t.purpose,
            t.customer.name if t.customer else "",
            f"{float(t.start_odometer):.1f}" if t.start_odometer is not None else "",
            f"{float(t.end_odometer):.1f}" if t.end_odometer is not None else "",
            f"{float(t.distance_km):.1f}",
            f"{float(t.rate_per_km):.2f}",
            f"{float(km_claim):.2f}",
            f"{float(tolls):.2f}",
            f"{float(tot):.2f}",
            str(receipt_counts.get(t.id, 0)),
            str(posted) if posted else "",
            t.notes or "",
        ])
    return buf.getvalue()


@router.get("/export.csv")
def export_logbook_csv(
    vehicle_id: Optional[int] = Query(None),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    db: Session = Depends(get_db),
):
    content = build_travel_logbook_csv(
        db, start_date=start_date, end_date=end_date, vehicle_id=vehicle_id
    )
    settings = get_all_settings(db)
    company_slug = _slug(settings.get("company_name") or "Company")
    fname = f"SARS_Travel_Logbook_{company_slug}.csv"
    return Response(
        content=content.encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/export.pdf")
def export_logbook_pdf(
    vehicle_id: Optional[int] = Query(None),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    db: Session = Depends(get_db),
):
    settings = get_all_settings(db)
    summary = logbook_summary(
        vehicle_id=vehicle_id, start_date=start_date, end_date=end_date, db=db
    )
    trips = list(
        reversed(
            _query_trips(
                db,
                vehicle_id=vehicle_id,
                start_date=date.fromisoformat(summary["period_start"]),
                end_date=date.fromisoformat(summary["period_end"]),
            )
        )
    )
    vehicle = (
        db.query(TravelVehicle).filter(TravelVehicle.id == vehicle_id).first()
        if vehicle_id is not None
        else None
    )
    voided = _voided_expense_ids(
        db, [t.posted_transaction_id for t in trips if t.posted_transaction_id]
    )
    trip_rows = [_serialize_trip(t, voided) for t in trips]

    html = _render(
        "travel_logbook_pdf.html",
        settings,
        summary=summary,
        vehicle=vehicle,
        trips=trip_rows,
        generated_on=date.today(),
    )
    pdf_bytes = render_pdf(html)
    company_slug = _slug(settings.get("company_name") or "Company")
    fy_slug = _slug(summary["tax_year_label"])
    fname = f"SARS_Travel_Logbook_{company_slug}_{fy_slug}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{fname}"'},
    )
