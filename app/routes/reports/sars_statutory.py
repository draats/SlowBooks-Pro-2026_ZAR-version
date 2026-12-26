"""South African Statutory Compliance Reports:
1. Provisional Tax (IRP6) Helper — GET /api/reports/irp6
2. SARS 5-Year Audit Export ZIP  — GET /api/reports/sars-audit-export
   (Tax Administration Act 28 of 2011 — 5-year record retention)
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from fastapi import Depends, Query
from fastapi.responses import Response
from sqlalchemy import func as sqlfunc
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models.accounts import Account, AccountType
from app.models.audit import AuditLog
from app.models.bills import Bill
from app.models.credit_memos import CreditMemo
from app.models.invoices import Invoice
from app.models.transactions import Transaction, TransactionLine
from app.models.vendor_credits import VendorCredit
from app.routes.reports._router import router
from app.routes.reports.vat201 import vat201_csv
from app.services.accounting import _q
from app.services.csv_export import _SafeWriter
from app.services.fiscal_year import fiscal_year_bounds, start_month
from app.services.request_utils import content_disposition
from app.services.settings_service import get_all_settings


# ---------------------------------------------------------------------------
# South African Income Tax Calculators (SARS 2026/2027 tables)
# ---------------------------------------------------------------------------

def _calc_sbc_tax(taxable_income: Decimal) -> Decimal:
    """Small Business Corporation (Section 12E) progressive tax table (2026/2027)."""
    inc = max(Decimal("0"), _q(taxable_income))
    if inc <= Decimal("99000"):
        return Decimal("0.00")
    if inc <= Decimal("365000"):
        return _q((inc - Decimal("99000")) * Decimal("0.07"))
    if inc <= Decimal("550000"):
        return _q(Decimal("18620") + (inc - Decimal("365000")) * Decimal("0.21"))
    return _q(Decimal("57470") + (inc - Decimal("550000")) * Decimal("0.27"))


def _calc_company_tax(taxable_income: Decimal) -> Decimal:
    """Standard South African Corporate Income Tax (27%)."""
    inc = max(Decimal("0"), _q(taxable_income))
    return _q(inc * Decimal("0.27"))


def _calc_individual_tax(taxable_income: Decimal) -> Decimal:
    """South African Individual / Sole Proprietor brackets (2026/2027, less R17,820 rebate)."""
    inc = max(Decimal("0"), _q(taxable_income))
    if inc <= Decimal("245100"):
        gross = inc * Decimal("0.18")
    elif inc <= Decimal("383100"):
        gross = Decimal("44118") + (inc - Decimal("245100")) * Decimal("0.26")
    elif inc <= Decimal("530200"):
        gross = Decimal("79998") + (inc - Decimal("383100")) * Decimal("0.31")
    elif inc <= Decimal("695800"):
        gross = Decimal("125599") + (inc - Decimal("530200")) * Decimal("0.36")
    elif inc <= Decimal("887000"):
        gross = Decimal("185215") + (inc - Decimal("695800")) * Decimal("0.39")
    elif inc <= Decimal("1878600"):
        gross = Decimal("259783") + (inc - Decimal("887000")) * Decimal("0.41")
    else:
        gross = Decimal("666339") + (inc - Decimal("1878600")) * Decimal("0.45")
    primary_rebate = Decimal("17820")
    return _q(max(Decimal("0"), gross - primary_rebate))


def _calc_turnover_tax(qualifying_turnover: Decimal) -> tuple[Decimal, bool]:
    """SARS Turnover Tax table for micro businesses (qualifying turnover <= R1,000,000).

    Returns (tax_amount, eligible).
    """
    t = max(Decimal("0"), _q(qualifying_turnover))
    eligible = t <= Decimal("1000000")
    if t <= Decimal("335000"):
        return Decimal("0.00"), eligible
    if t <= Decimal("500000"):
        return _q((t - Decimal("335000")) * Decimal("0.01")), eligible
    if t <= Decimal("750000"):
        return _q(Decimal("1650") + (t - Decimal("500000")) * Decimal("0.02")), eligible
    return _q(Decimal("6650") + (t - Decimal("750000")) * Decimal("0.03")), eligible


def _estimate_sa_tax(taxable_income: Decimal, profile: str) -> tuple[Decimal, str]:
    if profile == "company":
        return _calc_company_tax(taxable_income), "Standard Company (27% flat rate)"
    if profile == "individual":
        return (
            _calc_individual_tax(taxable_income),
            "Sole Proprietor / Individual (2026/2027 18%–45% brackets less R17,820 primary rebate)",
        )
    if profile == "turnover":
        tax, eligible = _calc_turnover_tax(taxable_income)
        suffix = "" if eligible else " — exceeds R1m limit"
        return tax, f"Turnover Tax — Micro Business (≤ R1m: 0% / 1% / 2% / 3%{suffix})"
    return (
        _calc_sbc_tax(taxable_income),
        "Small Business Corporation — SBC (2026/2027 0% / 7% / 21% / 27%)",
    )


def _pl_totals(db: Session, start_date: date, end_date: date) -> dict:
    """Compute Income, COGS, Expenses, and Net Profit from the GL for a date range."""
    rows = (
        db.query(
            Account.account_type,
            sqlfunc.coalesce(sqlfunc.sum(TransactionLine.debit), 0),
            sqlfunc.coalesce(sqlfunc.sum(TransactionLine.credit), 0),
        )
        .join(TransactionLine, TransactionLine.account_id == Account.id)
        .join(Transaction, Transaction.id == TransactionLine.transaction_id)
        .filter(
            Transaction.date >= start_date,
            Transaction.date <= end_date,
            Account.account_type.in_(
                [AccountType.INCOME, AccountType.COGS, AccountType.EXPENSE]
            ),
        )
        .group_by(Account.account_type)
        .all()
    )
    income = Decimal("0.00")
    cogs = Decimal("0.00")
    expenses = Decimal("0.00")
    for atype, dr, cr in rows:
        dr_d, cr_d = Decimal(str(dr or 0)), Decimal(str(cr or 0))
        if atype == AccountType.INCOME:
            income += cr_d - dr_d
        elif atype == AccountType.COGS:
            cogs += dr_d - cr_d
        elif atype == AccountType.EXPENSE:
            expenses += dr_d - cr_d
    income, cogs, expenses = _q(income), _q(cogs), _q(expenses)
    net_profit = _q(income - cogs - expenses)
    return {
        "income": income,
        "cogs": cogs,
        "expenses": expenses,
        "net_profit": net_profit,
    }


def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    return date(y, m, 1)


@router.get("/irp6")
def irp6_provisional_tax_report(
    tax_year: Optional[int] = Query(default=None),
    entity_profile: str = Query(default="sbc"),
    first_payment_paid: Decimal = Query(default=Decimal("0")),
    db: Session = Depends(get_db),
):
    """South African Provisional Tax (IRP6) helper report.

    Splits the company's financial year into 1st Provisional Period (first 6
    months, e.g. Mar–Aug) and 2nd Provisional Period (full 12 months, e.g.
    Mar–Feb), estimates taxable income and tax under SBC, Standard Company
    (27%), or Individual/Sole Proprietor brackets.
    """
    profile = entity_profile if entity_profile in ("sbc", "company", "individual", "turnover") else "sbc"
    fy_start_m = start_month(db)
    today = date.today()
    cur_start, cur_end = fiscal_year_bounds(db, today)
    if tax_year:
        fy_end_year = int(tax_year)
        fy_start = (
            date(fy_end_year, 1, 1)
            if fy_start_m == 1
            else date(fy_end_year - 1, fy_start_m, 1)
        )
        fy_end = _add_months(fy_start, 12) - timedelta(days=1)
    else:
        fy_start, fy_end = cur_start, cur_end

    p1_start = fy_start
    p1_end = _add_months(fy_start, 6) - timedelta(days=1)
    p2_start = _add_months(fy_start, 6)
    p2_end = fy_end

    p1_pl = _pl_totals(db, p1_start, p1_end)
    full_ytd_end = min(today, fy_end) if today >= fy_start else fy_end
    full_pl = _pl_totals(db, fy_start, full_ytd_end)

    # Annualize 1st-period taxable income (x2) for the 1st IRP6 estimate
    p1_base = p1_pl["income"] if profile == "turnover" else p1_pl["net_profit"]
    p1_annualized_income = _q(max(Decimal("0"), p1_base * Decimal("2")))
    p1_annual_tax, profile_label = _estimate_sa_tax(p1_annualized_income, profile)
    p1_payable = _q(p1_annual_tax / Decimal("2"))

    # Full-year estimate (from actual YTD; annualized if mid-year and > 30 days elapsed)
    days_total = max(1, (fy_end - fy_start).days + 1)
    days_elapsed = max(1, min(days_total, (full_ytd_end - fy_start).days + 1))
    full_base = full_pl["income"] if profile == "turnover" else full_pl["net_profit"]
    if full_ytd_end < fy_end and days_elapsed >= 30 and full_base > 0:
        projected_annual_income = _q(
            full_base * Decimal(days_total) / Decimal(days_elapsed)
        )
    else:
        projected_annual_income = _q(max(Decimal("0"), full_base))

    # Project both turnover and profit for the 4-way comparison
    if full_ytd_end < fy_end and days_elapsed >= 30:
        proj_turnover = _q(max(Decimal("0"), full_pl["income"] * Decimal(days_total) / Decimal(days_elapsed)))
        proj_profit = _q(max(Decimal("0"), full_pl["net_profit"] * Decimal(days_total) / Decimal(days_elapsed)))
    else:
        proj_turnover = _q(max(Decimal("0"), full_pl["income"]))
        proj_profit = _q(max(Decimal("0"), full_pl["net_profit"]))

    tt_tax, tt_eligible = _calc_turnover_tax(proj_turnover)
    comparison = [
        {"profile": "sbc", "label": "SBC (Pty) Ltd", "base_label": "Taxable Profit", "base": float(proj_profit), "estimated_tax": float(_calc_sbc_tax(proj_profit)), "eligible": True},
        {"profile": "company", "label": "Standard Company (27%)", "base_label": "Taxable Profit", "base": float(proj_profit), "estimated_tax": float(_calc_company_tax(proj_profit)), "eligible": True},
        {"profile": "individual", "label": "Sole Proprietor", "base_label": "Taxable Profit", "base": float(proj_profit), "estimated_tax": float(_calc_individual_tax(proj_profit)), "eligible": True},
        {"profile": "turnover", "label": "Turnover Tax (≤ R1m)", "base_label": "Qualifying Turnover", "base": float(proj_turnover), "estimated_tax": float(tt_tax), "eligible": tt_eligible},
    ]

    p2_annual_tax, _ = _estimate_sa_tax(projected_annual_income, profile)
    paid_p1 = _q(max(Decimal("0"), first_payment_paid))
    p2_payable = _q(max(Decimal("0"), p2_annual_tax - paid_p1))

    settings = get_all_settings(db)
    return {
        "tax_year": fy_end.year,
        "fy_start": fy_start.isoformat(),
        "fy_end": fy_end.isoformat(),
        "as_of": full_ytd_end.isoformat(),
        "entity_profile": profile,
        "entity_profile_label": profile_label,
        "company_name": settings.get("company_name") or "",
        "company_tax_id": settings.get("company_tax_id") or "",
        "company_reg_number": settings.get("company_reg_number") or "",
        "turnover_tax_eligible": tt_eligible,
        "comparison": comparison,
        "period_1": {
            "label": f"1st Provisional Period ({p1_start.strftime('%d %b %Y')} – {p1_end.strftime('%d %b %Y')})",
            "start_date": p1_start.isoformat(),
            "end_date": p1_end.isoformat(),
            "due_date": p1_end.isoformat(),
            "income": float(p1_pl["income"]),
            "cogs": float(p1_pl["cogs"]),
            "expenses": float(p1_pl["expenses"]),
            "actual_net_profit": float(p1_pl["net_profit"]),
            "annualized_taxable_income": float(p1_annualized_income),
            "estimated_annual_tax": float(p1_annual_tax),
            "estimated_payment": float(p1_payable),
        },
        "period_2": {
            "label": f"2nd Provisional Period ({p2_start.strftime('%d %b %Y')} – {p2_end.strftime('%d %b %Y')})",
            "start_date": p2_start.isoformat(),
            "end_date": p2_end.isoformat(),
            "due_date": p2_end.isoformat(),
            "ytd_income": float(full_pl["income"]),
            "ytd_cogs": float(full_pl["cogs"]),
            "ytd_expenses": float(full_pl["expenses"]),
            "ytd_net_profit": float(full_pl["net_profit"]),
            "projected_annual_taxable_income": float(projected_annual_income),
            "estimated_annual_tax": float(p2_annual_tax),
            "first_payment_paid": float(paid_p1),
            "estimated_payment": float(p2_payable),
        },
        "disclaimer": (
            "Estimate for planning and IRP6 preparation only (based on SARS 2025/2026–2026/2027 "
            "tables). Adjust for non-deductible expenses, wear-and-tear allowances, assessed "
            "losses, and Section 12E eligibility with your registered tax practitioner."
        ),
    }


@router.get("/irp6/pdf")
def irp6_pdf(
    tax_year: Optional[int] = Query(default=None),
    entity_profile: str = Query(default="sbc"),
    first_payment_paid: Decimal = Query(default=Decimal("0")),
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    """Render a print-ready forest-green A4 SARS IRP6 Provisional Tax PDF."""
    from app.services.pdf_service import _render, render_pdf

    data = irp6_provisional_tax_report(
        tax_year=tax_year,
        entity_profile=entity_profile,
        first_payment_paid=first_payment_paid,
        db=db,
    )
    settings = get_all_settings(db)
    html = _render(
        "irp6_pdf.html",
        settings,
        data=data,
        generated_on=date.today(),
    )
    pdf_bytes = render_pdf(html)
    filename = f"SARS_IRP6_FY{data['tax_year']}.pdf"
    disposition = "attachment" if download else "inline"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": content_disposition(filename, disposition)},
    )


# ---------------------------------------------------------------------------
# SARS 5-Year Audit Export Bundle (ZIP)
# ---------------------------------------------------------------------------

def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", text or "").strip("-") or "company"


def _trial_balance_csv(db: Session, start_date: date, end_date: date) -> str:
    rows = (
        db.query(
            Account.account_number,
            Account.name,
            Account.account_type,
            sqlfunc.coalesce(sqlfunc.sum(TransactionLine.debit), 0),
            sqlfunc.coalesce(sqlfunc.sum(TransactionLine.credit), 0),
        )
        .join(TransactionLine, TransactionLine.account_id == Account.id)
        .join(Transaction, Transaction.id == TransactionLine.transaction_id)
        .filter(Transaction.date >= start_date, Transaction.date <= end_date)
        .group_by(Account.id)
        .order_by(Account.account_number, Account.name)
        .all()
    )
    buf = io.StringIO()
    w = _SafeWriter(buf)
    w.writerow(["Account Number", "Account Name", "Type", "Total Debits (ZAR)", "Total Credits (ZAR)", "Net Balance (ZAR)"])
    tot_dr, tot_cr = Decimal("0"), Decimal("0")
    for num, name, atype, dr, cr in rows:
        dr_d, cr_d = _q(dr), _q(cr)
        tot_dr += dr_d
        tot_cr += cr_d
        net = _q(dr_d - cr_d)
        w.writerow([num or "", name, atype.value if hasattr(atype, "value") else str(atype), f"{dr_d:.2f}", f"{cr_d:.2f}", f"{net:.2f}"])
    w.writerow(["", "TOTAL", "", f"{tot_dr:.2f}", f"{tot_cr:.2f}", f"{_q(tot_dr - tot_cr):.2f}"])
    return buf.getvalue()


def _general_ledger_csv(db: Session, start_date: date, end_date: date) -> str:
    lines = (
        db.query(TransactionLine, Transaction, Account)
        .join(Transaction, Transaction.id == TransactionLine.transaction_id)
        .join(Account, Account.id == TransactionLine.account_id)
        .filter(Transaction.date >= start_date, Transaction.date <= end_date)
        .order_by(Transaction.date, Transaction.id, TransactionLine.id)
        .all()
    )
    buf = io.StringIO()
    w = _SafeWriter(buf)
    w.writerow(["Date", "Txn ID", "Source", "Reference", "Account Number", "Account Name", "Description", "VAT Code", "Debit (ZAR)", "Credit (ZAR)"])
    for tl, txn, acct in lines:
        w.writerow([
            txn.date.isoformat(),
            txn.id,
            txn.source_type or "",
            txn.reference or "",
            acct.account_number or "",
            acct.name,
            tl.description or txn.description or "",
            tl.vat_code or "",
            f"{_q(tl.debit):.2f}",
            f"{_q(tl.credit):.2f}",
        ])
    return buf.getvalue()


def _sales_csv(db: Session, start_date: date, end_date: date) -> str:
    invoices = (
        db.query(Invoice)
        .options(joinedload(Invoice.customer))
        .filter(Invoice.date >= start_date, Invoice.date <= end_date)
        .order_by(Invoice.date, Invoice.id)
        .all()
    )
    memos = (
        db.query(CreditMemo)
        .options(joinedload(CreditMemo.customer))
        .filter(CreditMemo.date >= start_date, CreditMemo.date <= end_date)
        .order_by(CreditMemo.date, CreditMemo.id)
        .all()
    )
    buf = io.StringIO()
    w = _SafeWriter(buf)
    w.writerow(["Type", "Date", "Number", "Status", "Customer", "Customer VAT No.", "Currency", "Subtotal Excl.", "VAT / Tax", "Total Incl.", "Balance Due"])
    for inv in invoices:
        w.writerow([
            "Tax Invoice" if inv.tax_amount and inv.tax_amount > 0 else "Invoice",
            inv.date.isoformat(),
            inv.invoice_number,
            inv.status.value if hasattr(inv.status, "value") else str(inv.status),
            inv.customer.name if inv.customer else "",
            inv.customer.vat_number if inv.customer and inv.customer.vat_number else "",
            inv.currency or "ZAR",
            f"{_q(inv.subtotal):.2f}",
            f"{_q(inv.tax_amount):.2f}",
            f"{_q(inv.total):.2f}",
            f"{_q(inv.balance_due):.2f}",
        ])
    for cm in memos:
        w.writerow([
            "Credit Note",
            cm.date.isoformat(),
            cm.memo_number,
            cm.status.value if hasattr(cm.status, "value") else str(cm.status),
            cm.customer.name if cm.customer else "",
            cm.customer.vat_number if cm.customer and cm.customer.vat_number else "",
            "ZAR",
            f"{-_q(cm.subtotal):.2f}",
            f"{-_q(cm.tax_amount):.2f}",
            f"{-_q(cm.total):.2f}",
            f"{-_q(cm.balance_remaining):.2f}",
        ])
    return buf.getvalue()


def _purchases_csv(db: Session, start_date: date, end_date: date) -> str:
    bills = (
        db.query(Bill)
        .options(joinedload(Bill.vendor))
        .filter(Bill.date >= start_date, Bill.date <= end_date)
        .order_by(Bill.date, Bill.id)
        .all()
    )
    vcredits = (
        db.query(VendorCredit)
        .options(joinedload(VendorCredit.vendor))
        .filter(VendorCredit.date >= start_date, VendorCredit.date <= end_date)
        .order_by(VendorCredit.date, VendorCredit.id)
        .all()
    )
    buf = io.StringIO()
    w = _SafeWriter(buf)
    w.writerow(["Type", "Date", "Number", "Status", "Supplier", "Supplier VAT No.", "Currency", "Subtotal Excl.", "Input VAT / Tax", "Total Incl.", "Balance Due"])
    for b in bills:
        w.writerow([
            "Supplier Bill",
            b.date.isoformat(),
            b.bill_number,
            b.status.value if hasattr(b.status, "value") else str(b.status),
            b.vendor.name if b.vendor else "",
            b.vendor.vat_number if b.vendor and b.vendor.vat_number else "",
            b.currency or "ZAR",
            f"{_q(b.subtotal):.2f}",
            f"{_q(b.tax_amount):.2f}",
            f"{_q(b.total):.2f}",
            f"{_q(b.balance_due):.2f}",
        ])
    for vc in vcredits:
        w.writerow([
            "Supplier Credit Note",
            vc.date.isoformat(),
            vc.credit_number,
            vc.status.value if hasattr(vc.status, "value") else str(vc.status),
            vc.vendor.name if vc.vendor else "",
            vc.vendor.vat_number if vc.vendor and vc.vendor.vat_number else "",
            "ZAR",
            f"{-_q(vc.subtotal):.2f}",
            f"{-_q(vc.tax_amount):.2f}",
            f"{-_q(vc.total):.2f}",
            f"{-_q(vc.balance_remaining):.2f}",
        ])
    return buf.getvalue()


def _audit_log_csv(db: Session, start_date: date, end_date: date) -> str:
    start_dt = datetime(start_date.year, start_date.month, start_date.day, tzinfo=timezone.utc)
    end_dt = datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59, tzinfo=timezone.utc)
    rows = (
        db.query(AuditLog)
        .filter(AuditLog.timestamp >= start_dt, AuditLog.timestamp <= end_dt)
        .order_by(AuditLog.timestamp, AuditLog.id)
        .all()
    )
    buf = io.StringIO()
    w = _SafeWriter(buf)
    w.writerow(["Timestamp (UTC)", "User", "Action", "Table", "Record ID"])
    for r in rows:
        w.writerow([
            r.timestamp.isoformat() if r.timestamp else "",
            r.username or "",
            r.action or "",
            r.table_name or "",
            r.record_id or "",
        ])
    return buf.getvalue()


@router.get("/sars-audit-export")
def sars_audit_export_zip(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Download a SARS 5-Year Record Retention Audit Pack ZIP (Trial Balance,
    General Ledger, VAT201 Return, Sales Invoices/Credit Notes, Supplier
    Bills/Vendor Credits, and Audit Trail)."""
    if not start_date or not end_date:
        fy_start, fy_end = fiscal_year_bounds(db, date.today())
        start_date = start_date or fy_start
        end_date = end_date or fy_end

    settings = get_all_settings(db)
    company = settings.get("company_name") or "Company"
    vat_csv_resp = vat201_csv(start_date=start_date, end_date=end_date, basis=None, db=db)

    readme = "\n".join([
        "SARS AUDIT & RECORD RETENTION EXPORT PACK",
        "=========================================",
        f"Company:          {company}",
        f"CIPC Reg. No.:    {settings.get('company_reg_number') or '(not set)'}",
        f"Income Tax Ref.:  {settings.get('company_tax_id') or '(not set)'}",
        f"VAT Reg. No.:     {settings.get('company_vat_number') or '(not VAT registered)'}",
        f"Period Covered:   {start_date.isoformat()} to {end_date.isoformat()}",
        f"Generated (UTC):  {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}",
        "",
        "Statutory Retention Note (Tax Administration Act 28 of 2011, Section 29):",
        "South African taxpayers must retain accounting records, invoices, ledgers,",
        "and supporting schedules for at least 5 years from the date of submission",
        "of the relevant return.",
        "",
        "Files Included:",
        "  01_Trial_Balance.csv                     - Period trial balance by account",
        "  02_General_Ledger.csv                    - Complete double-entry ledger lines",
        "  03_VAT201_Return.csv                     - SARS VAT201 summary & VAT detail",
        "  04_Sales_Invoices_and_Credit_Notes.csv   - Sales subledger register",
        "  05_Supplier_Bills_and_Vendor_Credits.csv - Purchases subledger register",
        "  06_Audit_Log.csv                         - Immutable system audit trail",
        "  07_SARS_Travel_Logbook.csv               - SARS business travel & km logbook",
    ])

    from app.routes.travel_logbook import build_travel_logbook_csv

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("00_README_SARS_Audit_Pack.txt", readme.encode("utf-8"))
        zf.writestr("01_Trial_Balance.csv", _trial_balance_csv(db, start_date, end_date).encode("utf-8-sig"))
        zf.writestr("02_General_Ledger.csv", _general_ledger_csv(db, start_date, end_date).encode("utf-8-sig"))
        zf.writestr("03_VAT201_Return.csv", vat_csv_resp.body)
        zf.writestr("04_Sales_Invoices_and_Credit_Notes.csv", _sales_csv(db, start_date, end_date).encode("utf-8-sig"))
        zf.writestr("05_Supplier_Bills_and_Vendor_Credits.csv", _purchases_csv(db, start_date, end_date).encode("utf-8-sig"))
        zf.writestr("06_Audit_Log.csv", _audit_log_csv(db, start_date, end_date).encode("utf-8-sig"))
        zf.writestr(
            "07_SARS_Travel_Logbook.csv",
            build_travel_logbook_csv(db, start_date=start_date, end_date=end_date).encode("utf-8-sig"),
        )

    filename = f"SARS_Audit_Export_{_slug(company)}_{start_date.isoformat()}_{end_date.isoformat()}.zip"
    return Response(
        content=zbuf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": content_disposition(filename)},
    )


# ---------------------------------------------------------------------------
# ZAR Tier 3 (#13): Dividends Tax (20% DWT / DTR01) & Director's Loan Helper
# ---------------------------------------------------------------------------

DWT_RATE = Decimal("0.20")
OFFICIAL_RATE_SECTION_7C = Decimal("0.0875")  # 8.75% p.a. benchmark estimate


def _last_day_of_next_month(d: date) -> str:
    import calendar

    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return date(y, m, calendar.monthrange(y, m)[1]).isoformat()


@router.get("/dividends-and-dla")
def dividends_and_dla_report(
    gross_dividend: Decimal = Query(default=Decimal("0"), ge=0),
    account_id: Optional[int] = Query(default=None),
    as_of: Optional[date] = Query(default=None),
    db: Session = Depends(get_db),
):
    report_date = as_of or date.today()
    gross = _q(max(Decimal("0"), gross_dividend))
    dwt_tax = _q(gross * DWT_RATE)
    net_div = _q(gross - dwt_tax)

    all_accounts = db.query(Account).filter(Account.is_active.is_(True)).order_by(Account.account_number, Account.name).all()
    dla_candidates = [
        a for a in all_accounts
        if (
            any(k in a.name.lower() for k in ("director", "shareholder", "member"))
            and "loan" in a.name.lower()
        )
    ]
    selected = None
    if account_id is not None:
        selected = next((a for a in all_accounts if a.id == account_id), None)
    elif dla_candidates:
        selected = dla_candidates[0]

    balance_net = Decimal("0.00")
    movements = []
    if selected is not None:
        dr_sum, cr_sum = (
            db.query(
                sqlfunc.coalesce(sqlfunc.sum(TransactionLine.debit), 0),
                sqlfunc.coalesce(sqlfunc.sum(TransactionLine.credit), 0),
            )
            .join(Transaction, Transaction.id == TransactionLine.transaction_id)
            .filter(TransactionLine.account_id == selected.id, Transaction.date <= report_date)
            .one()
        )
        balance_net = _q(Decimal(str(dr_sum or 0)) - Decimal(str(cr_sum or 0)))

        recent = (
            db.query(TransactionLine, Transaction)
            .join(Transaction, Transaction.id == TransactionLine.transaction_id)
            .filter(TransactionLine.account_id == selected.id, Transaction.date <= report_date)
            .order_by(Transaction.date.desc(), TransactionLine.id.desc())
            .limit(25)
            .all()
        )
        for tl, txn in recent:
            movements.append(
                {
                    "date": txn.date.isoformat(),
                    "reference": txn.reference or "",
                    "description": tl.description or txn.description or "",
                    "debit": float(_q(tl.debit)),
                    "credit": float(_q(tl.credit)),
                }
            )

    if balance_net > 0:
        direction = "director_owes_company"
        annual_7c_interest = _q(balance_net * OFFICIAL_RATE_SECTION_7C)
        sec_7c_warning = (
            f"Director owes the company R{balance_net:,.2f}. Under SARS rules (Section 7C / "
            f"Section 64E(4) deemed dividend), an interest-free or low-interest loan to a "
            f"shareholder/director triggers a deemed dividend or annual interest imputation "
            f"(~R{annual_7c_interest:,.2f}/yr at {float(OFFICIAL_RATE_SECTION_7C * 100):.2f}% benchmark rate)."
        )
    elif balance_net < 0:
        direction = "company_owes_director"
        annual_7c_interest = Decimal("0.00")
        sec_7c_warning = None
    else:
        direction = "balanced"
        annual_7c_interest = Decimal("0.00")
        sec_7c_warning = None

    return {
        "as_of": report_date.isoformat(),
        "dwt": {
            "gross_dividend": float(gross),
            "dwt_rate_pct": 20.0,
            "dwt_tax": float(dwt_tax),
            "net_dividend": float(net_div),
            "dtr01_due_date": _last_day_of_next_month(report_date),
        },
        "dla": {
            "account_id": selected.id if selected else None,
            "account_name": (
                f"{selected.account_number} - {selected.name}" if selected and selected.account_number else (selected.name if selected else None)
            ),
            "net_balance": float(balance_net),
            "abs_balance": float(abs(balance_net)),
            "direction": direction,
            "annual_interest_estimate": float(annual_7c_interest),
            "official_rate_pct": float(OFFICIAL_RATE_SECTION_7C * 100),
            "section_7c_warning": sec_7c_warning,
            "movements": movements,
            "candidate_accounts": [
                {"id": a.id, "label": f"{a.account_number} - {a.name}" if a.account_number else a.name}
                for a in dla_candidates
            ],
        },
    }


@router.get("/dividends-and-dla/pdf")
def dividends_and_dla_pdf(
    gross_dividend: Decimal = Query(default=Decimal("0"), ge=0),
    account_id: Optional[int] = Query(default=None),
    as_of: Optional[date] = Query(default=None),
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    from app.services.pdf_service import _company_logo_data_uri, _render, render_pdf

    data = dividends_and_dla_report(
        gross_dividend=gross_dividend,
        account_id=account_id,
        as_of=as_of,
        db=db,
    )
    settings = get_all_settings(db)
    html = _render(
        "dwt_dla_pdf.html",
        settings,
        data=data,
        company_logo_data_uri=(
            _company_logo_data_uri(settings) if settings.get("invoice_show_logo", "true") != "false" else ""
        ),
    )
    pdf_bytes = render_pdf(html)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": content_disposition(
                f"DWT_DTR01_DLA_{data['as_of']}.pdf",
                disposition="attachment" if download else "inline",
            )
        },
    )
