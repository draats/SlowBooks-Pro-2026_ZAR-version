"""South African VAT (SARS — Value-Added Tax Act 89 of 1991) engine.

Centralizes:
- Settings helpers (`is_vat_registered`, `vat_standard_rate`, `vat_basis`, `vat_period`)
- On-demand Input VAT control account (`2215 Input VAT`) alongside existing
  Output VAT (`2200 Sales Tax Payable`)
- Line-level VAT calculation supporting SA VAT codes (`standard`, `zero_rated`,
  `exempt`, `out_of_scope`) and both VAT-Exclusive and VAT-Inclusive pricing
- SA VAT period date presets (bi-monthly odd/even, monthly, 6-monthly)
"""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.models.accounts import Account, AccountType
from app.services.accounting import (
    _q,
    ensure_account,
    get_sales_tax_account_id,
)
from app.services.settings_service import get_all_settings

VAT_CODE_STANDARD = "standard"
VAT_CODE_ZERO_RATED = "zero_rated"
VAT_CODE_EXEMPT = "exempt"
VAT_CODE_OUT_OF_SCOPE = "out_of_scope"

VAT_CODES = (
    VAT_CODE_STANDARD,
    VAT_CODE_ZERO_RATED,
    VAT_CODE_EXEMPT,
    VAT_CODE_OUT_OF_SCOPE,
)

VAT_CODE_LABELS = {
    VAT_CODE_STANDARD: "Standard (15%)",
    VAT_CODE_ZERO_RATED: "Zero-Rated (0%)",
    VAT_CODE_EXEMPT: "Exempt",
    VAT_CODE_OUT_OF_SCOPE: "Out of Scope",
}

INPUT_VAT_ACCOUNT_NUMBER = "2215"
INPUT_VAT_ACCOUNT_NAME = "Input VAT"
OUTPUT_VAT_ACCOUNT_NUMBER = "2200"


@dataclass(frozen=True)
class LineVatBreakdown:
    """Computed VAT figures for a single document line."""

    vat_code: str
    net: Decimal  # Excl. VAT (booked to income / expense / inventory)
    vat: Decimal  # Output or Input VAT
    gross: Decimal  # Incl. VAT (booked to A/R, A/P, or Bank)


def is_vat_registered(db_or_settings) -> bool:
    """True when the company is registered for South African VAT."""
    if isinstance(db_or_settings, dict):
        s = db_or_settings
    else:
        s = get_all_settings(db_or_settings)
    return str(s.get("vat_registered") or "false").strip().lower() == "true"


def vat_standard_rate_fraction(db_or_settings) -> Decimal:
    """Standard SA VAT rate as a fraction (default 0.15 for 15.0%)."""
    if isinstance(db_or_settings, dict):
        s = db_or_settings
    else:
        s = get_all_settings(db_or_settings)
    raw = str(s.get("vat_standard_rate") or "15.0").strip()
    try:
        return Decimal(raw) / Decimal("100")
    except Exception:
        return Decimal("0.15")


def vat_basis(db_or_settings) -> str:
    """'invoice' (accrual) or 'payments' (cash)."""
    if isinstance(db_or_settings, dict):
        s = db_or_settings
    else:
        s = get_all_settings(db_or_settings)
    b = str(s.get("vat_basis") or "invoice").strip().lower()
    return b if b in ("invoice", "payments") else "invoice"


def get_output_vat_account_id(db: Session) -> int:
    """Output VAT account — uses the existing 2200 Sales Tax Payable control account."""
    return get_sales_tax_account_id(db)


def get_input_vat_account_id(db: Session) -> int:
    """Input VAT account (2215 Input VAT, Other Current Liability contra-account).

    Created on demand so existing charts without it never fail and non-VAT
    companies stay untouched.
    """
    return ensure_account(
        db,
        INPUT_VAT_ACCOUNT_NUMBER,
        INPUT_VAT_ACCOUNT_NAME,
        AccountType.LIABILITY,
        "other_current_liability",
    ).id


def find_input_vat_account(db: Session) -> Optional[Account]:
    """Find Input VAT account without creating it (safe for read-only reports)."""
    return (
        db.query(Account)
        .filter(
            (Account.name == INPUT_VAT_ACCOUNT_NAME)
            | (Account.account_number == INPUT_VAT_ACCOUNT_NUMBER)
        )
        .first()
    )


def effective_line_vat_code(line, *, default_taxable: bool = True) -> str:
    """Determine a line's SA VAT code, falling back cleanly to legacy `is_taxable`."""
    code = getattr(line, "vat_code", None)
    if code in VAT_CODES:
        return code
    is_taxable = getattr(line, "is_taxable", None)
    if is_taxable is False:
        return VAT_CODE_OUT_OF_SCOPE
    if is_taxable is True:
        return VAT_CODE_STANDARD
    return VAT_CODE_STANDARD if default_taxable else VAT_CODE_OUT_OF_SCOPE


def line_is_standard_vat(line, *, default_taxable: bool = True) -> bool:
    return effective_line_vat_code(line, default_taxable=default_taxable) == VAT_CODE_STANDARD


def compute_vat_line_totals(
    lines: Iterable,
    tax_rate,
    *,
    vat_inclusive: bool = False,
    default_taxable: bool = True,
) -> tuple[Decimal, Decimal, Decimal, list[LineVatBreakdown]]:
    """Compute (subtotal_excl, tax_amount, total_incl, per_line_breakdowns).

    - When `vat_inclusive` is False (VAT-Exclusive):
        line raw = _q(qty * rate) is the VAT-exclusive net.
        Standard-rated lines attract `tax_rate`; zero-rated / exempt / out-of-scope
        lines attract 0.00.
        To stay 100% consistent with SlowBooks' document-level rounding on
        non-inclusive documents, document tax is rounded from the sum of
        standard-rated net amounts, and any 1-cent rounding diff is absorbed
        cleanly in the breakdown.
    - When `vat_inclusive` is True (VAT-Inclusive):
        line raw = _q(qty * rate) is the VAT-inclusive gross.
        For standard-rated lines, net = _q(gross / (1 + rate)) and vat = gross - net.
        For non-standard lines, net = gross and vat = 0.00.
    """
    rate_frac = Decimal(str(tax_rate or 0))
    lines_list = list(lines)
    breakdowns: list[LineVatBreakdown] = []

    if vat_inclusive and rate_frac > 0:
        divisor = Decimal("1") + rate_frac
        for ln in lines_list:
            code = effective_line_vat_code(ln, default_taxable=default_taxable)
            gross = _q(Decimal(str(ln.quantity)) * Decimal(str(ln.rate)))
            if code == VAT_CODE_STANDARD:
                net = _q(gross / divisor)
                vat = _q(gross - net)
            else:
                net = gross
                vat = Decimal("0.00")
            breakdowns.append(LineVatBreakdown(vat_code=code, net=net, vat=vat, gross=gross))
        subtotal = _q(sum((b.net for b in breakdowns), Decimal("0")))
        tax_amount = _q(sum((b.vat for b in breakdowns), Decimal("0")))
        total = _q(subtotal + tax_amount)
        return subtotal, tax_amount, total, breakdowns

    # VAT-Exclusive (or 0% rate)
    raw_nets: list[tuple[str, Decimal]] = []
    for ln in lines_list:
        code = effective_line_vat_code(ln, default_taxable=default_taxable)
        net = _q(Decimal(str(ln.quantity)) * Decimal(str(ln.rate)))
        raw_nets.append((code, net))

    taxable_sum = _q(
        sum((net for code, net in raw_nets if code == VAT_CODE_STANDARD), Decimal("0"))
    )
    doc_tax = _q(taxable_sum * rate_frac) if rate_frac > 0 else Decimal("0.00")

    for code, net in raw_nets:
        vat = _q(net * rate_frac) if (code == VAT_CODE_STANDARD and rate_frac > 0) else Decimal("0.00")
        breakdowns.append(LineVatBreakdown(vat_code=code, net=net, vat=vat, gross=_q(net + vat)))

    # Keep line VAT sum aligned with doc_tax if 1-cent rounding drift occurs
    if breakdowns and doc_tax != sum((b.vat for b in breakdowns), Decimal("0")):
        diff = doc_tax - sum((b.vat for b in breakdowns), Decimal("0"))
        for idx in range(len(breakdowns) - 1, -1, -1):
            b = breakdowns[idx]
            if b.vat_code == VAT_CODE_STANDARD and b.net != 0:
                new_vat = _q(b.vat + diff)
                breakdowns[idx] = LineVatBreakdown(
                    vat_code=b.vat_code,
                    net=b.net,
                    vat=new_vat,
                    gross=_q(b.net + new_vat),
                )
                break

    subtotal = _q(sum((b.net for b in breakdowns), Decimal("0")))
    total = _q(subtotal + doc_tax)
    return subtotal, doc_tax, total, breakdowns


def compute_expense_line_vat(
    amount: Decimal,
    vat_code: Optional[str],
    rate_frac: Decimal,
) -> tuple[Decimal, Decimal]:
    """For a paid expense (receipt total already paid from bank/card), extract
    (net_expense, input_vat) when vat_code == 'standard' and rate_frac > 0.
    Receipts paid at the till are VAT-inclusive, so net = gross / (1 + rate).
    """
    gross = _q(amount)
    if vat_code == VAT_CODE_STANDARD and rate_frac > 0:
        net = _q(gross / (Decimal("1") + rate_frac))
        vat = _q(gross - net)
        return net, vat
    return gross, Decimal("0.00")


def sync_sales_line_vat_flags(
    db: Session,
    lines_data,
    customer=None,
    exempt: bool = False,
) -> None:
    """Keep `is_taxable` and `vat_code` synchronized on sales lines (Invoices, Credit Memos)."""
    from app.routes.invoices.helpers import resolve_line_taxable

    # First run SlowBooks' standard resolution for any line without explicit vat_code
    for ln in lines_data:
        code = getattr(ln, "vat_code", None)
        if code in VAT_CODES:
            ln.is_taxable = code == VAT_CODE_STANDARD

    resolve_line_taxable(db, lines_data, customer, exempt)

    # If customer or document is exempt, override vat_code unless already zero_rated/exempt/out_of_scope
    cust_taxable = True if customer is None else (customer.is_taxable is not False)
    if exempt or not cust_taxable:
        for ln in lines_data:
            ln.is_taxable = False
            if getattr(ln, "vat_code", None) in (None, VAT_CODE_STANDARD):
                ln.vat_code = VAT_CODE_EXEMPT if exempt else VAT_CODE_OUT_OF_SCOPE
    elif is_vat_registered(db):
        for ln in lines_data:
            if getattr(ln, "vat_code", None) is None:
                ln.vat_code = VAT_CODE_STANDARD if ln.is_taxable else VAT_CODE_OUT_OF_SCOPE


def vat_period_presets(period_kind: str, ref_date: Optional[date] = None) -> list[dict]:
    """Return recent SA VAT filing period presets for the VAT201 UI."""
    today = ref_date or date.today()
    year = today.year
    presets: list[dict] = []

    def _span(y1: int, m1: int, y2: int, m2: int, label: str) -> dict:
        last_day = monthrange(y2, m2)[1]
        return {
            "label": label,
            "start_date": date(y1, m1, 1).isoformat(),
            "end_date": date(y2, m2, last_day).isoformat(),
        }

    if period_kind == "monthly":
        m = today.month
        y = year
        for _ in range(6):
            d = date(y, m, 1)
            presets.append(_span(y, m, y, m, d.strftime("%b %Y")))
            m -= 1
            if m == 0:
                m = 12
                y -= 1
    elif period_kind == "6-monthly":
        # Category D (farmers): Mar–Aug, Sep–Feb
        candidates = [
            (year, 3, year, 8, f"Mar–Aug {year}"),
            (year - 1, 9, year, 2, f"Sep {year - 1}–Feb {year}"),
            (year - 1, 3, year - 1, 8, f"Mar–Aug {year - 1}"),
        ]
        for y1, m1, y2, m2, lbl in candidates:
            if date(y1, m1, 1) <= today:
                presets.append(_span(y1, m1, y2, m2, lbl))
    elif period_kind == "bi-monthly-even":
        # Category B: Feb–Mar, Apr–May, Jun–Jul, Aug–Sep, Oct–Nov, Dec–Jan
        pairs = [
            (year, 12, year + 1, 1, f"Dec {year}–Jan {year + 1}"),
            (year, 10, year, 11, f"Oct–Nov {year}"),
            (year, 8, year, 9, f"Aug–Sep {year}"),
            (year, 6, year, 7, f"Jun–Jul {year}"),
            (year, 4, year, 5, f"Apr–May {year}"),
            (year, 2, year, 3, f"Feb–Mar {year}"),
            (year - 1, 12, year, 1, f"Dec {year - 1}–Jan {year}"),
        ]
        for y1, m1, y2, m2, lbl in pairs:
            if date(y1, m1, 1) <= today:
                presets.append(_span(y1, m1, y2, m2, lbl))
    else:
        # Category A (bi-monthly-odd): Jan–Feb, Mar–Apr, May–Jun, Jul–Aug, Sep–Oct, Nov–Dec
        pairs = [
            (year, 11, year, 12, f"Nov–Dec {year}"),
            (year, 9, year, 10, f"Sep–Oct {year}"),
            (year, 7, year, 8, f"Jul–Aug {year}"),
            (year, 5, year, 6, f"May–Jun {year}"),
            (year, 3, year, 4, f"Mar–Apr {year}"),
            (year, 1, year, 2, f"Jan–Feb {year}"),
            (year - 1, 11, year - 1, 12, f"Nov–Dec {year - 1}"),
        ]
        for y1, m1, y2, m2, lbl in pairs:
            if date(y1, m1, 1) <= today:
                presets.append(_span(y1, m1, y2, m2, lbl))

    return presets[:6]
