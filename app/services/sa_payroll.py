"""South African Payroll calculations (SARS 2026/2027 PAYE, UIF, SDL)
and SimplePay / Sage Payroll journal CSV parser."""

from __future__ import annotations

import csv
import io
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.models.accounts import Account
from app.services.accounting import _q

UIF_MONTHLY_CAP = Decimal("177.12")  # 1% of R17,712 monthly ceiling
UIF_RATE = Decimal("0.01")
SDL_RATE = Decimal("0.01")

PRIMARY_REBATE = Decimal("17820")
SECONDARY_REBATE = Decimal("9765")  # age 65–74
TERTIARY_REBATE = Decimal("3249")  # age 75+

MED_MAIN_CREDIT = Decimal("364")  # per month (Section 6A)
MED_FIRST_DEP_CREDIT = Decimal("364")
MED_EXTRA_DEP_CREDIT = Decimal("246")


def _annual_paye_before_rebate(annual_income: Decimal) -> Decimal:
    inc = max(Decimal("0"), annual_income)
    if inc <= Decimal("245100"):
        return inc * Decimal("0.18")
    if inc <= Decimal("383100"):
        return Decimal("44118") + (inc - Decimal("245100")) * Decimal("0.26")
    if inc <= Decimal("530200"):
        return Decimal("79998") + (inc - Decimal("383100")) * Decimal("0.31")
    if inc <= Decimal("695800"):
        return Decimal("125599") + (inc - Decimal("530200")) * Decimal("0.36")
    if inc <= Decimal("887000"):
        return Decimal("185215") + (inc - Decimal("695800")) * Decimal("0.39")
    if inc <= Decimal("1878600"):
        return Decimal("259783") + (inc - Decimal("887000")) * Decimal("0.41")
    return Decimal("666339") + (inc - Decimal("1878600")) * Decimal("0.45")


def _annual_rebate(age_band: str) -> Decimal:
    if age_band == "75_plus":
        return PRIMARY_REBATE + SECONDARY_REBATE + TERTIARY_REBATE
    if age_band == "65_to_74":
        return PRIMARY_REBATE + SECONDARY_REBATE
    return PRIMARY_REBATE


def _monthly_medical_credit(dependants: int) -> Decimal:
    deps = max(0, int(dependants or 0))
    if deps == 0:
        return Decimal("0.00")
    if deps == 1:
        return MED_MAIN_CREDIT
    if deps == 2:
        return MED_MAIN_CREDIT + MED_FIRST_DEP_CREDIT
    return MED_MAIN_CREDIT + MED_FIRST_DEP_CREDIT + (deps - 2) * MED_EXTRA_DEP_CREDIT


def calc_monthly_sa_payroll_line(
    gross_salary: Decimal | float | str,
    other_allowances: Decimal | float | str = 0,
    age_band: str = "under_65",
    medical_dependants: int = 0,
    other_deductions: Decimal | float | str = 0,
    include_sdl: bool = False,
) -> dict:
    """Compute statutory monthly SA PAYE, UIF (1%+1% capped), SDL (1%), net pay."""
    gross = _q(max(Decimal("0"), Decimal(str(gross_salary or 0))))
    allow = _q(max(Decimal("0"), Decimal(str(other_allowances or 0))))
    other_ded = _q(max(Decimal("0"), Decimal(str(other_deductions or 0))))
    band = age_band if age_band in ("under_65", "65_to_74", "75_plus") else "under_65"

    remuneration = _q(gross + allow)
    annual_income = remuneration * Decimal("12")
    annual_gross_tax = _annual_paye_before_rebate(annual_income)
    annual_net_tax = max(Decimal("0"), annual_gross_tax - _annual_rebate(band))
    med_credit = _monthly_medical_credit(medical_dependants)
    paye = _q(max(Decimal("0"), (annual_net_tax / Decimal("12")) - med_credit))

    uif_emp = _q(min(remuneration * UIF_RATE, UIF_MONTHLY_CAP))
    uif_er = uif_emp
    sdl = _q(remuneration * SDL_RATE) if include_sdl else Decimal("0.00")

    net_pay = _q(remuneration - paye - uif_emp - other_ded)
    ctc = _q(remuneration + uif_er + sdl)

    return {
        "gross_salary": gross,
        "other_allowances": allow,
        "remuneration": remuneration,
        "age_band": band,
        "medical_dependants": max(0, int(medical_dependants or 0)),
        "medical_credit": _q(med_credit),
        "paye": paye,
        "uif_employee": uif_emp,
        "uif_employer": uif_er,
        "sdl": sdl,
        "other_deductions": other_ded,
        "net_pay": net_pay,
        "cost_to_company": ctc,
    }


def _clean_decimal(raw: Optional[str]) -> Decimal:
    s = (raw or "").strip()
    if not s:
        return Decimal("0.00")
    s = s.replace("R", "").replace(" ", "").replace(",", "")
    try:
        return _q(Decimal(s))
    except Exception:
        return Decimal("0.00")


def _find_col(headers: list[str], aliases: tuple[str, ...]) -> Optional[str]:
    norm = {h.strip().lower(): h for h in headers if h}
    for alias in aliases:
        if alias in norm:
            return norm[alias]
    return None


def parse_payroll_journal_csv(db: Session, csv_text: str) -> dict:
    """Parse SimplePay / Sage Payroll CSV journal exports and match GL accounts."""
    text = (csv_text or "").lstrip("\ufeff").strip()
    if not text:
        return {
            "rows": [],
            "total_debit": 0.0,
            "total_credit": 0.0,
            "is_balanced": False,
            "unmatched_count": 0,
        }

    reader = csv.DictReader(io.StringIO(text))
    headers = list(reader.fieldnames or [])
    code_col = _find_col(headers, ("account code", "code", "account number", "gl code", "number"))
    name_col = _find_col(headers, ("account name", "account", "description", "line item", "name"))
    memo_col = _find_col(headers, ("memo", "reference", "notes", "narrative"))
    dr_col = _find_col(headers, ("debit", "dr", "debit (zar)"))
    cr_col = _find_col(headers, ("credit", "cr", "credit (zar)"))
    amt_col = _find_col(headers, ("amount", "value", "total"))

    accounts = db.query(Account).filter(Account.is_active.is_(True)).all()
    by_num = {(a.account_number or "").strip().lower(): a for a in accounts if a.account_number}
    by_name = {(a.name or "").strip().lower(): a for a in accounts if a.name}

    rows = []
    total_dr = Decimal("0.00")
    total_cr = Decimal("0.00")
    unmatched = 0

    for raw in reader:
        code = (raw.get(code_col) or "").strip() if code_col else ""
        name = (raw.get(name_col) or "").strip() if name_col else ""
        memo = (raw.get(memo_col) or "").strip() if memo_col else ""

        if dr_col or cr_col:
            dr = _clean_decimal(raw.get(dr_col)) if dr_col else Decimal("0.00")
            cr = _clean_decimal(raw.get(cr_col)) if cr_col else Decimal("0.00")
        elif amt_col:
            amt = _clean_decimal(raw.get(amt_col))
            dr = amt if amt > 0 else Decimal("0.00")
            cr = -amt if amt < 0 else Decimal("0.00")
        else:
            dr, cr = Decimal("0.00"), Decimal("0.00")

        if dr == 0 and cr == 0 and not code and not name:
            continue

        acct = None
        if code:
            acct = by_num.get(code.lower())
        if acct is None and name:
            acct = by_name.get(name.lower())
        if acct is None and name:
            # Soft substring fallback on account name
            nl = name.lower()
            acct = next((a for a in accounts if nl in a.name.lower() or a.name.lower() in nl), None)

        if acct is None:
            unmatched += 1

        total_dr += dr
        total_cr += cr
        rows.append(
            {
                "account_code": code,
                "account_name": name or (acct.name if acct else ""),
                "memo": memo or name,
                "debit": float(dr),
                "credit": float(cr),
                "matched_account_id": acct.id if acct else None,
                "matched_account_label": (
                    f"{acct.account_number} - {acct.name}" if acct and acct.account_number else (acct.name if acct else None)
                ),
            }
        )

    total_dr = _q(total_dr)
    total_cr = _q(total_cr)
    return {
        "rows": rows,
        "total_debit": float(total_dr),
        "total_credit": float(total_cr),
        "is_balanced": bool(rows) and total_dr == total_cr and total_dr > 0,
        "unmatched_count": unmatched,
    }
