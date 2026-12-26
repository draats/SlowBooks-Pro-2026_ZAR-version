"""South African Payroll routes (PAYE, UIF, SDL, Payslips, EMP201/EMP501,
and SimplePay / Sage Payroll CSV Journal Import)."""

from __future__ import annotations

import calendar
import io
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import Field
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models.accounts import Account, AccountType
from app.models.sa_payroll import SaPayrollLine, SaPayrollRun
from app.schemas.common import StrictModel
from app.services.accounting import _q, create_journal_entry, get_checking_account_id
from app.services.closing_date import check_closing_date
from app.services.csv_export import _SafeWriter
from app.services.request_utils import content_disposition
from app.services.sa_payroll import calc_monthly_sa_payroll_line, parse_payroll_journal_csv
from app.services.settings_service import get_all_settings

router = APIRouter(prefix="/api/sa-payroll", tags=["sa_payroll"])


class SaPayrollLineInput(StrictModel):
    employee_id: Optional[int] = None
    employee_name: str = Field(..., min_length=1, max_length=200)
    id_number: Optional[str] = Field(None, max_length=40)
    tax_number: Optional[str] = Field(None, max_length=40)
    age_band: Literal["under_65", "65_to_74", "75_plus"] = "under_65"
    medical_dependants: int = Field(0, ge=0, le=30)
    gross_salary: Decimal = Field(..., ge=0)
    other_allowances: Decimal = Field(Decimal("0"), ge=0)
    other_deductions: Decimal = Field(Decimal("0"), ge=0)
    notes: Optional[str] = Field(None, max_length=250)


class SaPayrollPreviewRequest(StrictModel):
    include_sdl: bool = False
    lines: list[SaPayrollLineInput] = Field(default_factory=list, max_length=200)


class SaPayrollRunCreate(StrictModel):
    pay_period: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    pay_date: date
    include_sdl: bool = False
    notes: Optional[str] = Field(None, max_length=1000)
    lines: list[SaPayrollLineInput] = Field(..., min_length=1, max_length=200)


class SaPayrollPostRequest(StrictModel):
    bank_account_id: Optional[int] = None


class SaJournalImportRequest(StrictModel):
    csv_text: str = Field(..., min_length=1, max_length=500000)
    post_date: Optional[date] = None
    memo: Optional[str] = Field(None, max_length=300)


def _line_to_dict(ln: SaPayrollLine) -> dict:
    return {
        "id": ln.id,
        "run_id": ln.run_id,
        "employee_id": ln.employee_id,
        "employee_name": ln.employee_name,
        "id_number": ln.id_number or "",
        "tax_number": ln.tax_number or "",
        "age_band": ln.age_band,
        "medical_dependants": ln.medical_dependants,
        "gross_salary": float(ln.gross_salary or 0),
        "other_allowances": float(ln.other_allowances or 0),
        "paye": float(ln.paye or 0),
        "uif_employee": float(ln.uif_employee or 0),
        "uif_employer": float(ln.uif_employer or 0),
        "sdl": float(ln.sdl or 0),
        "other_deductions": float(ln.other_deductions or 0),
        "net_pay": float(ln.net_pay or 0),
        "notes": ln.notes or "",
    }


def _run_to_dict(run: SaPayrollRun) -> dict:
    return {
        "id": run.id,
        "pay_period": run.pay_period,
        "pay_date": run.pay_date.isoformat() if run.pay_date else None,
        "include_sdl": bool(run.include_sdl),
        "status": run.status,
        "total_gross": float(run.total_gross or 0),
        "total_paye": float(run.total_paye or 0),
        "total_uif_employee": float(run.total_uif_employee or 0),
        "total_uif_employer": float(run.total_uif_employer or 0),
        "total_sdl": float(run.total_sdl or 0),
        "total_net": float(run.total_net or 0),
        "total_cost_to_company": float(run.total_cost_to_company or 0),
        "transaction_id": run.transaction_id,
        "notes": run.notes or "",
        "lines": [_line_to_dict(ln) for ln in (run.lines or [])],
    }


def _resolve_payroll_accounts(db: Session, bank_account_id: Optional[int]) -> tuple[int, int, int]:
    wages = db.query(Account).filter(Account.account_number == "6200").first()
    if not wages:
        wages = (
            db.query(Account)
            .filter(Account.account_type == AccountType.EXPENSE, Account.is_active.is_(True))
            .order_by(Account.account_number)
            .all()
        )
        wages = next(
            (a for a in wages if any(k in a.name.lower() for k in ("payroll", "salary", "salaries", "wage"))),
            wages[0] if wages else None,
        )

    liab = db.query(Account).filter(Account.account_number == "2300").first()
    if not liab:
        liabs = (
            db.query(Account)
            .filter(Account.account_type == AccountType.LIABILITY, Account.is_active.is_(True))
            .order_by(Account.account_number)
            .all()
        )
        liab = next(
            (a for a in liabs if any(k in a.name.lower() for k in ("payroll", "paye", "tax", "statutory"))),
            liabs[0] if liabs else None,
        )

    bank_id = bank_account_id or get_checking_account_id(db)
    if not wages or not liab or not bank_id:
        raise HTTPException(
            status_code=400,
            detail="Chart of Accounts is missing a Wages expense account, Payroll Liabilities account, or Bank account.",
        )
    return wages.id, liab.id, bank_id


def _emp201_due_date(period: str) -> str:
    try:
        y, m = int(period[:4]), int(period[5:7])
        if m == 12:
            return date(y + 1, 1, 7).isoformat()
        return date(y, m + 1, 7).isoformat()
    except Exception:
        return ""


@router.post("/preview")
def preview_sa_payroll(data: SaPayrollPreviewRequest):
    results = []
    tot_gross = tot_paye = tot_uif_emp = tot_uif_er = tot_sdl = tot_net = tot_ctc = Decimal("0")
    for ln in data.lines:
        c = calc_monthly_sa_payroll_line(
            gross_salary=ln.gross_salary,
            other_allowances=ln.other_allowances,
            age_band=ln.age_band,
            medical_dependants=ln.medical_dependants,
            other_deductions=ln.other_deductions,
            include_sdl=data.include_sdl,
        )
        tot_gross += c["remuneration"]
        tot_paye += c["paye"]
        tot_uif_emp += c["uif_employee"]
        tot_uif_er += c["uif_employer"]
        tot_sdl += c["sdl"]
        tot_net += c["net_pay"]
        tot_ctc += c["cost_to_company"]
        results.append(
            {
                "employee_name": ln.employee_name,
                **{k: (float(v) if isinstance(v, Decimal) else v) for k, v in c.items()},
            }
        )
    return {
        "lines": results,
        "total_gross": float(_q(tot_gross)),
        "total_paye": float(_q(tot_paye)),
        "total_uif_employee": float(_q(tot_uif_emp)),
        "total_uif_employer": float(_q(tot_uif_er)),
        "total_sdl": float(_q(tot_sdl)),
        "total_net": float(_q(tot_net)),
        "total_cost_to_company": float(_q(tot_ctc)),
    }


@router.get("/runs")
def list_sa_payroll_runs(db: Session = Depends(get_db)):
    runs = (
        db.query(SaPayrollRun)
        .options(selectinload(SaPayrollRun.lines))
        .order_by(SaPayrollRun.pay_period.desc(), SaPayrollRun.id.desc())
        .all()
    )
    return [_run_to_dict(r) for r in runs]


@router.post("/runs", status_code=201)
def create_sa_payroll_run(data: SaPayrollRunCreate, db: Session = Depends(get_db)):
    run = SaPayrollRun(
        pay_period=data.pay_period,
        pay_date=data.pay_date,
        include_sdl=data.include_sdl,
        status="draft",
        notes=(data.notes or "").strip() or None,
    )
    db.add(run)
    db.flush()

    tot_gross = tot_paye = tot_uif_emp = tot_uif_er = tot_sdl = tot_net = tot_ctc = Decimal("0")
    for ln in data.lines:
        c = calc_monthly_sa_payroll_line(
            gross_salary=ln.gross_salary,
            other_allowances=ln.other_allowances,
            age_band=ln.age_band,
            medical_dependants=ln.medical_dependants,
            other_deductions=ln.other_deductions,
            include_sdl=data.include_sdl,
        )
        db.add(
            SaPayrollLine(
                run_id=run.id,
                employee_id=ln.employee_id,
                employee_name=ln.employee_name.strip(),
                id_number=(ln.id_number or "").strip() or None,
                tax_number=(ln.tax_number or "").strip() or None,
                age_band=c["age_band"],
                medical_dependants=c["medical_dependants"],
                gross_salary=c["gross_salary"],
                other_allowances=c["other_allowances"],
                paye=c["paye"],
                uif_employee=c["uif_employee"],
                uif_employer=c["uif_employer"],
                sdl=c["sdl"],
                other_deductions=c["other_deductions"],
                net_pay=c["net_pay"],
                notes=(ln.notes or "").strip() or None,
            )
        )
        tot_gross += c["remuneration"]
        tot_paye += c["paye"]
        tot_uif_emp += c["uif_employee"]
        tot_uif_er += c["uif_employer"]
        tot_sdl += c["sdl"]
        tot_net += c["net_pay"]
        tot_ctc += c["cost_to_company"]

    run.total_gross = _q(tot_gross)
    run.total_paye = _q(tot_paye)
    run.total_uif_employee = _q(tot_uif_emp)
    run.total_uif_employer = _q(tot_uif_er)
    run.total_sdl = _q(tot_sdl)
    run.total_net = _q(tot_net)
    run.total_cost_to_company = _q(tot_ctc)

    db.commit()
    db.refresh(run)
    return _run_to_dict(run)


@router.post("/runs/{run_id}/post")
def post_sa_payroll_run(
    run_id: int,
    data: Optional[SaPayrollPostRequest] = None,
    db: Session = Depends(get_db),
):
    run = (
        db.query(SaPayrollRun)
        .options(selectinload(SaPayrollRun.lines))
        .filter(SaPayrollRun.id == run_id)
        .first()
    )
    if not run:
        raise HTTPException(status_code=404, detail="SA payroll run not found")
    if run.status == "posted":
        raise HTTPException(status_code=400, detail="This SA payroll run is already posted.")

    check_closing_date(db, run.pay_date)
    wages_id, liab_id, bank_id = _resolve_payroll_accounts(
        db, data.bank_account_id if data else None
    )

    gross = _q(Decimal(str(run.total_gross or 0)))
    er_contrib = _q(Decimal(str(run.total_uif_employer or 0)) + Decimal(str(run.total_sdl or 0)))
    net = _q(Decimal(str(run.total_net or 0)))
    other_ded = _q(sum((Decimal(str(ln.other_deductions or 0)) for ln in run.lines), Decimal("0")))
    stat_liab = _q(
        Decimal(str(run.total_paye or 0))
        + Decimal(str(run.total_uif_employee or 0))
        + Decimal(str(run.total_uif_employer or 0))
        + Decimal(str(run.total_sdl or 0))
        + other_ded
    )

    je_lines = []
    if gross > 0:
        je_lines.append({"account_id": wages_id, "debit": gross, "credit": Decimal("0"), "description": f"SA Salaries & Wages ({run.pay_period})"})
    if er_contrib > 0:
        je_lines.append({"account_id": wages_id, "debit": er_contrib, "credit": Decimal("0"), "description": f"Employer UIF & SDL ({run.pay_period})"})
    if net > 0:
        je_lines.append({"account_id": bank_id, "debit": Decimal("0"), "credit": net, "description": f"Net salaries paid ({run.pay_period})"})
    if stat_liab > 0:
        je_lines.append({"account_id": liab_id, "debit": Decimal("0"), "credit": stat_liab, "description": f"SARS PAYE / UIF / SDL payable ({run.pay_period})"})

    if not je_lines:
        raise HTTPException(status_code=400, detail="Payroll run totals are zero; nothing to post.")

    txn = create_journal_entry(
        db,
        run.pay_date,
        f"SA Payroll Run {run.pay_period}",
        je_lines,
        source_type="sa_payroll",
        source_id=run.id,
    )
    run.status = "posted"
    run.transaction_id = txn.id
    db.commit()
    db.refresh(run)
    return _run_to_dict(run)


@router.delete("/runs/{run_id}")
def delete_sa_payroll_run(run_id: int, db: Session = Depends(get_db)):
    run = db.get(SaPayrollRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="SA payroll run not found")
    if run.status == "posted":
        raise HTTPException(status_code=400, detail="Cannot delete a posted SA payroll run.")
    db.delete(run)
    db.commit()
    return {"deleted": True}


@router.get("/runs/{run_id}/lines/{line_id}/payslip/pdf")
def sa_payslip_pdf(
    run_id: int,
    line_id: int,
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    from app.services.pdf_service import _company_logo_data_uri, _render, render_pdf

    run = db.get(SaPayrollRun, run_id)
    line = db.query(SaPayrollLine).filter(SaPayrollLine.id == line_id, SaPayrollLine.run_id == run_id).first()
    if not run or not line:
        raise HTTPException(status_code=404, detail="Payslip not found")
    settings = get_all_settings(db)
    html = _render(
        "sa_payslip_pdf.html",
        settings,
        run=run,
        line=line,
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
                f"Payslip_{run.pay_period}_{line.id}.pdf",
                disposition="attachment" if download else "inline",
            )
        },
    )


@router.get("/emp201")
def sa_emp201_summary(
    period: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
):
    runs = (
        db.query(SaPayrollRun)
        .options(selectinload(SaPayrollRun.lines))
        .filter(SaPayrollRun.pay_period == period)
        .all()
    )
    paye = sum((Decimal(str(r.total_paye or 0)) for r in runs), Decimal("0"))
    uif_emp = sum((Decimal(str(r.total_uif_employee or 0)) for r in runs), Decimal("0"))
    uif_er = sum((Decimal(str(r.total_uif_employer or 0)) for r in runs), Decimal("0"))
    sdl = sum((Decimal(str(r.total_sdl or 0)) for r in runs), Decimal("0"))
    gross = sum((Decimal(str(r.total_gross or 0)) for r in runs), Decimal("0"))
    uif_tot = _q(uif_emp + uif_er)
    total_due = _q(paye + uif_tot + sdl)
    lines = [_line_to_dict(ln) for r in runs for ln in (r.lines or [])]
    return {
        "period": period,
        "due_date": _emp201_due_date(period),
        "run_count": len(runs),
        "total_gross": float(_q(gross)),
        "paye": float(_q(paye)),
        "uif_employee": float(_q(uif_emp)),
        "uif_employer": float(_q(uif_er)),
        "total_uif": float(uif_tot),
        "sdl": float(_q(sdl)),
        "total_payable": float(total_due),
        "employees": lines,
    }


@router.get("/emp201/pdf")
def sa_emp201_pdf(
    period: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    from app.services.pdf_service import _company_logo_data_uri, _render, render_pdf

    data = sa_emp201_summary(period=period, db=db)
    settings = get_all_settings(db)
    html = _render(
        "sa_emp201_pdf.html",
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
                f"SARS_EMP201_{period}.pdf",
                disposition="attachment" if download else "inline",
            )
        },
    )


@router.get("/emp501")
def sa_emp501_summary(
    tax_year: int = Query(default=2027, ge=2020, le=2050),
    period: Literal["interim", "annual"] = Query(default="annual"),
    db: Session = Depends(get_db),
):
    start_ym = f"{tax_year - 1}-03"
    end_ym = f"{tax_year - 1}-08" if period == "interim" else f"{tax_year}-02"
    runs = (
        db.query(SaPayrollRun)
        .options(selectinload(SaPayrollRun.lines))
        .filter(SaPayrollRun.pay_period >= start_ym, SaPayrollRun.pay_period <= end_ym)
        .all()
    )
    by_emp: dict[str, dict] = {}
    for r in runs:
        for ln in r.lines or []:
            key = (ln.id_number or ln.employee_name).strip().lower()
            entry = by_emp.setdefault(
                key,
                {
                    "employee_name": ln.employee_name,
                    "id_number": ln.id_number or "",
                    "tax_number": ln.tax_number or "",
                    "months": 0,
                    "gross_remuneration": Decimal("0"),
                    "paye": Decimal("0"),
                    "uif_employee": Decimal("0"),
                    "uif_employer": Decimal("0"),
                    "sdl": Decimal("0"),
                },
            )
            entry["months"] += 1
            entry["gross_remuneration"] += Decimal(str(ln.gross_salary or 0)) + Decimal(str(ln.other_allowances or 0))
            entry["paye"] += Decimal(str(ln.paye or 0))
            entry["uif_employee"] += Decimal(str(ln.uif_employee or 0))
            entry["uif_employer"] += Decimal(str(ln.uif_employer or 0))
            entry["sdl"] += Decimal(str(ln.sdl or 0))

    emp_rows = []
    tot_paye = tot_uif = tot_sdl = tot_gross = Decimal("0")
    for e in sorted(by_emp.values(), key=lambda x: x["employee_name"].lower()):
        tot_gross += e["gross_remuneration"]
        tot_paye += e["paye"]
        tot_uif += e["uif_employee"] + e["uif_employer"]
        tot_sdl += e["sdl"]
        emp_rows.append(
            {
                "employee_name": e["employee_name"],
                "id_number": e["id_number"],
                "tax_number": e["tax_number"],
                "months": e["months"],
                "gross_remuneration": float(_q(e["gross_remuneration"])),
                "paye": float(_q(e["paye"])),
                "uif_employee": float(_q(e["uif_employee"])),
                "uif_employer": float(_q(e["uif_employer"])),
                "sdl": float(_q(e["sdl"])),
            }
        )
    return {
        "tax_year": tax_year,
        "period": period,
        "start_period": start_ym,
        "end_period": end_ym,
        "employees": emp_rows,
        "total_gross": float(_q(tot_gross)),
        "total_paye": float(_q(tot_paye)),
        "total_uif": float(_q(tot_uif)),
        "total_sdl": float(_q(tot_sdl)),
        "total_statutory": float(_q(tot_paye + tot_uif + tot_sdl)),
    }


@router.get("/emp501/csv")
def sa_emp501_csv(
    tax_year: int = Query(default=2027, ge=2020, le=2050),
    period: Literal["interim", "annual"] = Query(default="annual"),
    db: Session = Depends(get_db),
):
    data = sa_emp501_summary(tax_year=tax_year, period=period, db=db)
    buf = io.StringIO()
    w = _SafeWriter(buf)
    w.writerow(["Employee Name", "ID Number", "Tax Number", "Months", "Gross Remuneration", "PAYE", "UIF Employee", "UIF Employer", "SDL"])
    for e in data["employees"]:
        w.writerow([
            e["employee_name"],
            e["id_number"],
            e["tax_number"],
            e["months"],
            f"{e['gross_remuneration']:.2f}",
            f"{e['paye']:.2f}",
            f"{e['uif_employee']:.2f}",
            f"{e['uif_employer']:.2f}",
            f"{e['sdl']:.2f}",
        ])
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": content_disposition(f"SARS_EMP501_{tax_year}_{period}.csv")},
    )


@router.post("/import-journal/preview")
def preview_payroll_journal_import(data: SaJournalImportRequest, db: Session = Depends(get_db)):
    return parse_payroll_journal_csv(db, data.csv_text)


@router.post("/import-journal/post")
def post_payroll_journal_import(data: SaJournalImportRequest, db: Session = Depends(get_db)):
    parsed = parse_payroll_journal_csv(db, data.csv_text)
    if not parsed["rows"]:
        raise HTTPException(status_code=400, detail="No valid journal rows found in CSV.")
    if parsed["unmatched_count"] > 0:
        raise HTTPException(
            status_code=400,
            detail=f"{parsed['unmatched_count']} row(s) could not be matched to an active GL account.",
        )
    if not parsed["is_balanced"]:
        raise HTTPException(
            status_code=400,
            detail=f"Payroll journal is unbalanced (Debits {parsed['total_debit']:.2f} vs Credits {parsed['total_credit']:.2f}).",
        )
    post_date = data.post_date or date.today()
    check_closing_date(db, post_date)
    je_lines = [
        {
            "account_id": r["matched_account_id"],
            "debit": _q(Decimal(str(r["debit"]))),
            "credit": _q(Decimal(str(r["credit"]))),
            "description": r["memo"] or r["account_name"],
        }
        for r in parsed["rows"]
    ]
    txn = create_journal_entry(
        db,
        post_date,
        (data.memo or f"Imported SA Payroll Journal ({post_date.isoformat()})").strip(),
        je_lines,
        source_type="sa_payroll_import",
        source_id=None,
    )
    db.commit()
    return {
        "transaction_id": txn.id,
        "date": post_date.isoformat(),
        "total_debit": parsed["total_debit"],
        "total_credit": parsed["total_credit"],
        "line_count": len(je_lines),
    }


def _last_day_next_month(d: date) -> str:
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return date(y, m, calendar.monthrange(y, m)[1]).isoformat()
