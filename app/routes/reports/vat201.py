"""SARS VAT201 Return Report (South Africa — Value-Added Tax Act 89 of 1991).

Endpoints:
- GET /api/reports/vat201      — JSON summary (Fields 1–4, 14–15, 19–20), ledger
                                  reconciliation, SA period presets, and source
                                  transaction drill-down.
- GET /api/reports/vat201/csv  — CSV export of the VAT201 summary and detail rows.
"""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import Depends, Query
from fastapi.responses import Response
from sqlalchemy import func as sqlfunc
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import get_db
from app.models.accounts import Account
from app.models.bills import Bill, BillPayment, BillPaymentAllocation, BillStatus
from app.models.credit_memos import CreditMemo, CreditMemoStatus
from app.models.invoices import Invoice, InvoiceStatus
from app.models.payments import Payment, PaymentAllocation
from app.models.transactions import Transaction, TransactionLine
from app.models.vendor_credits import VendorCredit, VendorCreditStatus
from app.routes.reports._router import router
from app.services.accounting import _q
from app.services.csv_export import _SafeWriter
from app.services.currency import to_home
from app.services.request_utils import content_disposition
from app.services.settings_service import get_all_settings
from app.services.vat_service import (
    INPUT_VAT_ACCOUNT_NAME,
    INPUT_VAT_ACCOUNT_NUMBER,
    OUTPUT_VAT_ACCOUNT_NUMBER,
    VAT_CODE_EXEMPT,
    VAT_CODE_STANDARD,
    VAT_CODE_ZERO_RATED,
    compute_vat_line_totals,
    find_input_vat_account,
    is_vat_registered,
    vat_basis as company_vat_basis,
    vat_period_presets,
)


def _default_vat_dates(settings: dict) -> tuple[date, date]:
    presets = vat_period_presets(settings.get("vat_period") or "bi-monthly-odd")
    if presets:
        return (
            date.fromisoformat(presets[0]["start_date"]),
            date.fromisoformat(presets[0]["end_date"]),
        )
    today = date.today()
    return date(today.year, today.month, 1), today


def _ledger_vat_reconciliation(
    db: Session,
    start_date: date,
    end_date: date,
    output_vat: Decimal,
    input_vat: Decimal,
) -> dict:
    """Compare VAT201 figures against GL accounts 2200 (Output VAT) and 2215 (Input VAT)."""
    out_acct = (
        db.query(Account)
        .filter(Account.account_number == OUTPUT_VAT_ACCOUNT_NUMBER)
        .first()
    )
    in_acct = find_input_vat_account(db)

    def _period_net(acct: Optional[Account], credit_normal: bool) -> Decimal:
        if acct is None:
            return Decimal("0.00")
        dr, cr = (
            db.query(
                sqlfunc.coalesce(sqlfunc.sum(TransactionLine.debit), 0),
                sqlfunc.coalesce(sqlfunc.sum(TransactionLine.credit), 0),
            )
            .join(Transaction, Transaction.id == TransactionLine.transaction_id)
            .filter(
                TransactionLine.account_id == acct.id,
                Transaction.date >= start_date,
                Transaction.date <= end_date,
            )
            .first()
        )
        dr_d, cr_d = Decimal(str(dr or 0)), Decimal(str(cr or 0))
        return _q(cr_d - dr_d) if credit_normal else _q(dr_d - cr_d)

    gl_output = _period_net(out_acct, credit_normal=True)
    gl_input = _period_net(in_acct, credit_normal=False)
    gl_net = _q(gl_output - gl_input)
    report_net = _q(output_vat - input_vat)
    return {
        "output_account": (
            f"{out_acct.account_number} {out_acct.name}" if out_acct else "2200 Output VAT"
        ),
        "input_account": (
            f"{in_acct.account_number} {in_acct.name}"
            if in_acct
            else f"{INPUT_VAT_ACCOUNT_NUMBER} {INPUT_VAT_ACCOUNT_NAME}"
        ),
        "ledger_output_vat": float(gl_output),
        "ledger_input_vat": float(gl_input),
        "ledger_net_vat": float(gl_net),
        "difference": float(_q(report_net - gl_net)),
    }


def _build_vat201(
    db: Session,
    start_date: Optional[date],
    end_date: Optional[date],
    basis: Optional[str],
) -> dict:
    settings = get_all_settings(db)
    if not start_date or not end_date:
        def_start, def_end = _default_vat_dates(settings)
        start_date = start_date or def_start
        end_date = end_date or def_end

    eff_basis = (
        basis.strip().lower()
        if isinstance(basis, str) and basis.strip().lower() in ("invoice", "payments")
        else company_vat_basis(settings)
    )

    # SARS VAT201 accumulators
    field_1_standard_incl = Decimal("0.00")  # Standard-rated supplies (Incl. VAT)
    field_2_zero_rated = Decimal("0.00")  # Zero-rated supplies
    field_3_exempt = Decimal("0.00")  # Exempt supplies
    field_4_output_vat = Decimal("0.00")  # Output Tax
    out_of_scope_sales = Decimal("0.00")

    field_14_capital_input_vat = Decimal("0.00")  # Input tax: Capital goods
    field_15_other_input_vat = Decimal("0.00")  # Input tax: Other goods & services
    capital_purchases_excl = Decimal("0.00")
    other_purchases_excl = Decimal("0.00")

    txns: list[dict] = []

    def _record_sale_doc(
        doc_type: str,
        doc_id: int,
        doc_date: date,
        number: str,
        party: str,
        lines,
        tax_rate,
        vat_inclusive: bool,
        fx: Decimal,
        scale: Decimal,
        sign: Decimal,
    ):
        nonlocal field_1_standard_incl, field_2_zero_rated, field_3_exempt
        nonlocal field_4_output_vat, out_of_scope_sales

        _, _, _, breakdowns = compute_vat_line_totals(
            lines, tax_rate, vat_inclusive=vat_inclusive, default_taxable=True
        )
        for ln, b in zip(lines, breakdowns):
            net = _q(to_home(b.net, fx) * scale * sign)
            vat = _q(to_home(b.vat, fx) * scale * sign)
            gross = _q(net + vat)
            if net == 0 and vat == 0:
                continue
            code = b.vat_code
            if code == VAT_CODE_STANDARD and (vat != 0 or Decimal(str(tax_rate or 0)) > 0):
                field_1_standard_incl += gross
                field_4_output_vat += vat
                vfield = "Field 1 / 4"
            elif code == VAT_CODE_ZERO_RATED:
                field_2_zero_rated += net
                vfield = "Field 2"
            elif code == VAT_CODE_EXEMPT:
                field_3_exempt += net
                vfield = "Field 3"
            else:
                out_of_scope_sales += net
                vfield = "Out of Scope"

            txns.append(
                {
                    "date": doc_date.isoformat(),
                    "type": doc_type,
                    "doc_id": doc_id,
                    "number": number,
                    "party": party,
                    "description": getattr(ln, "description", "") or "",
                    "vat_code": code,
                    "is_capital_goods": False,
                    "vat201_field": vfield,
                    "excl_amount": float(net),
                    "vat_amount": float(vat),
                    "incl_amount": float(gross),
                }
            )

    def _record_purchase_doc(
        doc_type: str,
        doc_id: int,
        doc_date: date,
        number: str,
        party: str,
        lines,
        tax_rate,
        vat_inclusive: bool,
        fx: Decimal,
        scale: Decimal,
        sign: Decimal,
    ):
        nonlocal field_14_capital_input_vat, field_15_other_input_vat
        nonlocal capital_purchases_excl, other_purchases_excl

        _, _, _, breakdowns = compute_vat_line_totals(
            lines, tax_rate, vat_inclusive=vat_inclusive, default_taxable=True
        )
        for ln, b in zip(lines, breakdowns):
            net = _q(to_home(b.net, fx) * scale * sign)
            vat = _q(to_home(b.vat, fx) * scale * sign)
            gross = _q(net + vat)
            if net == 0 and vat == 0:
                continue
            cap = bool(getattr(ln, "is_capital_goods", False))
            if vat != 0:
                if cap:
                    field_14_capital_input_vat += vat
                    capital_purchases_excl += net
                    vfield = "Field 14"
                else:
                    field_15_other_input_vat += vat
                    other_purchases_excl += net
                    vfield = "Field 15"
            else:
                vfield = "No Input VAT"

            txns.append(
                {
                    "date": doc_date.isoformat(),
                    "type": doc_type,
                    "doc_id": doc_id,
                    "number": number,
                    "party": party,
                    "description": getattr(ln, "description", "") or "",
                    "vat_code": b.vat_code,
                    "is_capital_goods": cap,
                    "vat201_field": vfield,
                    "excl_amount": float(net),
                    "vat_amount": float(vat),
                    "incl_amount": float(gross),
                }
            )

    if eff_basis == "invoice":
        # 1. Invoices
        invoices = (
            db.query(Invoice)
            .options(joinedload(Invoice.customer), selectinload(Invoice.lines))
            .filter(
                Invoice.date >= start_date,
                Invoice.date <= end_date,
                Invoice.status != InvoiceStatus.VOID,
            )
            .all()
        )
        for inv in invoices:
            _record_sale_doc(
                "invoice",
                inv.id,
                inv.date,
                inv.invoice_number,
                inv.customer.name if inv.customer else "",
                inv.lines,
                inv.tax_rate,
                bool(getattr(inv, "vat_inclusive", False)),
                Decimal(str(inv.exchange_rate or 1)),
                Decimal("1"),
                Decimal("1"),
            )

        # 2. Credit Notes (excluding write-offs and early-pay discounts)
        memos = (
            db.query(CreditMemo)
            .options(joinedload(CreditMemo.customer), selectinload(CreditMemo.lines))
            .filter(
                CreditMemo.date >= start_date,
                CreditMemo.date <= end_date,
                CreditMemo.status != CreditMemoStatus.VOID,
                CreditMemo.is_write_off.isnot(True),
                CreditMemo.discount_payment_id.is_(None),
            )
            .all()
        )
        for cm in memos:
            _record_sale_doc(
                "credit_memo",
                cm.id,
                cm.date,
                cm.memo_number,
                cm.customer.name if cm.customer else "",
                cm.lines,
                cm.tax_rate,
                bool(getattr(cm, "vat_inclusive", False)),
                Decimal("1"),
                Decimal("1"),
                Decimal("-1"),
            )

        # 3. Supplier Bills
        bills = (
            db.query(Bill)
            .options(joinedload(Bill.vendor), selectinload(Bill.lines))
            .filter(
                Bill.date >= start_date,
                Bill.date <= end_date,
                Bill.status != BillStatus.VOID,
            )
            .all()
        )
        for bill in bills:
            _record_purchase_doc(
                "bill",
                bill.id,
                bill.date,
                bill.bill_number,
                bill.vendor.name if bill.vendor else "",
                bill.lines,
                bill.tax_rate,
                bool(getattr(bill, "vat_inclusive", False)),
                Decimal(str(bill.exchange_rate or 1)),
                Decimal("1"),
                Decimal("1"),
            )

        # 4. Supplier Credit Notes (Vendor Credits)
        vcredits = (
            db.query(VendorCredit)
            .options(joinedload(VendorCredit.vendor), selectinload(VendorCredit.lines))
            .filter(
                VendorCredit.date >= start_date,
                VendorCredit.date <= end_date,
                VendorCredit.status != VendorCreditStatus.VOID,
                VendorCredit.discount_bill_payment_id.is_(None),
            )
            .all()
        )
        for vc in vcredits:
            _record_purchase_doc(
                "vendor_credit",
                vc.id,
                vc.date,
                vc.credit_number,
                vc.vendor.name if vc.vendor else "",
                vc.lines,
                vc.tax_rate,
                bool(getattr(vc, "vat_inclusive", False)),
                Decimal("1"),
                Decimal("1"),
                Decimal("-1"),
            )
    else:
        # Payments (Cash) basis: scale invoices by customer payments received in period
        payments = (
            db.query(Payment)
            .options(
                selectinload(Payment.allocations)
                .joinedload(PaymentAllocation.invoice)
                .options(joinedload(Invoice.customer), selectinload(Invoice.lines))
            )
            .filter(
                Payment.date >= start_date,
                Payment.date <= end_date,
                Payment.is_voided.isnot(True),
            )
            .all()
        )
        for pay in payments:
            for alloc in pay.allocations:
                inv = alloc.invoice
                if inv is None or inv.status == InvoiceStatus.VOID:
                    continue
                inv_total = Decimal(str(inv.total or 0))
                if inv_total <= 0:
                    continue
                scale = Decimal(str(alloc.amount or 0)) / inv_total
                _record_sale_doc(
                    "invoice",
                    inv.id,
                    pay.date,
                    inv.invoice_number,
                    inv.customer.name if inv.customer else "",
                    inv.lines,
                    inv.tax_rate,
                    bool(getattr(inv, "vat_inclusive", False)),
                    Decimal(str(inv.exchange_rate or 1)),
                    scale,
                    Decimal("1"),
                )

        # Scale bills by bill payments made in period
        bpayments = (
            db.query(BillPayment)
            .options(
                selectinload(BillPayment.allocations)
                .joinedload(BillPaymentAllocation.bill)
                .options(joinedload(Bill.vendor), selectinload(Bill.lines))
            )
            .filter(
                BillPayment.date >= start_date,
                BillPayment.date <= end_date,
                BillPayment.is_voided.isnot(True),
            )
            .all()
        )
        for bp in bpayments:
            for alloc in bp.allocations:
                bill = alloc.bill
                if bill is None or bill.status == BillStatus.VOID:
                    continue
                bill_total = Decimal(str(bill.total or 0))
                if bill_total <= 0:
                    continue
                scale = Decimal(str(alloc.amount or 0)) / bill_total
                _record_purchase_doc(
                    "bill",
                    bill.id,
                    bp.date,
                    bill.bill_number,
                    bill.vendor.name if bill.vendor else "",
                    bill.lines,
                    bill.tax_rate,
                    bool(getattr(bill, "vat_inclusive", False)),
                    Decimal(str(bill.exchange_rate or 1)),
                    scale,
                    Decimal("1"),
                )

    # 5. Paid Expenses (both invoice & payments bases — paid at time of receipt)
    in_vat_acct = find_input_vat_account(db)
    if in_vat_acct is not None:
        voided_exp_ids = {
            r[0]
            for r in db.query(Transaction.source_id)
            .filter(Transaction.source_type == "expense_void")
            .all()
            if r[0] is not None
        }
        exp_txns = (
            db.query(Transaction)
            .options(selectinload(Transaction.lines))
            .filter(
                Transaction.source_type == "expense",
                Transaction.date >= start_date,
                Transaction.date <= end_date,
            )
            .all()
        )
        for txn in exp_txns:
            if txn.id in voided_exp_ids:
                continue
            vat_lines = [
                ln
                for ln in txn.lines
                if ln.account_id == in_vat_acct.id and ln.debit > 0
            ]
            if not vat_lines:
                continue
            exp_lines = [
                ln
                for ln in txn.lines
                if ln.account_id != in_vat_acct.id and ln.debit > 0
            ]
            party = (txn.description or "").removeprefix("Expense: ").strip()
            for idx, vln in enumerate(vat_lines):
                vat_amt = _q(vln.debit)
                cap = bool(getattr(vln, "is_capital_goods", False))
                net_amt = _q(exp_lines[idx].debit) if idx < len(exp_lines) else Decimal("0.00")
                if cap:
                    field_14_capital_input_vat += vat_amt
                    capital_purchases_excl += net_amt
                    vfield = "Field 14"
                else:
                    field_15_other_input_vat += vat_amt
                    other_purchases_excl += net_amt
                    vfield = "Field 15"
                txns.append(
                    {
                        "date": txn.date.isoformat(),
                        "type": "expense",
                        "doc_id": txn.id,
                        "number": txn.reference or f"EXP-{txn.id}",
                        "party": party,
                        "description": vln.description or "",
                        "vat_code": VAT_CODE_STANDARD,
                        "is_capital_goods": cap,
                        "vat201_field": vfield,
                        "excl_amount": float(net_amt),
                        "vat_amount": float(vat_amt),
                        "incl_amount": float(_q(net_amt + vat_amt)),
                    }
                )

    txns.sort(key=lambda r: (r["date"], r["type"], r["number"]))

    field_19_total_input_vat = _q(field_14_capital_input_vat + field_15_other_input_vat)
    field_20_net_vat = _q(field_4_output_vat - field_19_total_input_vat)

    return {
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "basis": eff_basis,
        "vat_registered": is_vat_registered(settings),
        "company_vat_number": settings.get("company_vat_number") or "",
        "vat_period": settings.get("vat_period") or "bi-monthly-odd",
        "vat_standard_rate": float(settings.get("vat_standard_rate") or 15.0),
        "presets": vat_period_presets(settings.get("vat_period") or "bi-monthly-odd"),
        "fields": {
            "field_1_standard_supplies_incl": float(_q(field_1_standard_incl)),
            "field_2_zero_rated_supplies": float(_q(field_2_zero_rated)),
            "field_3_exempt_supplies": float(_q(field_3_exempt)),
            "field_4_output_vat": float(_q(field_4_output_vat)),
            "out_of_scope_sales": float(_q(out_of_scope_sales)),
            "field_14_capital_goods_input_vat": float(_q(field_14_capital_input_vat)),
            "field_15_other_goods_input_vat": float(_q(field_15_other_input_vat)),
            "field_19_total_input_vat": float(field_19_total_input_vat),
            "field_20_net_vat": float(field_20_net_vat),
            "capital_purchases_excl": float(_q(capital_purchases_excl)),
            "other_purchases_excl": float(_q(other_purchases_excl)),
        },
        "ledger": _ledger_vat_reconciliation(
            db, start_date, end_date, field_4_output_vat, field_19_total_input_vat
        ),
        "transactions": txns,
    }


@router.get("/vat201")
def vat201_report(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    basis: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """SARS VAT201 Return report for South African VAT-registered businesses."""
    return _build_vat201(db, start_date, end_date, basis)


@router.get("/vat201/csv")
def vat201_csv(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    basis: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    """Download SARS VAT201 Summary and Transaction Detail as CSV."""
    data = _build_vat201(db, start_date, end_date, basis)
    f = data["fields"]
    buf = io.StringIO()
    writer = _SafeWriter(buf)
    writer.writerow(["SARS VAT201 Return Summary"])
    writer.writerow(["VAT Registration No.", data["company_vat_number"]])
    writer.writerow(["Period", f"{data['start_date']} to {data['end_date']}"])
    writer.writerow(["Accounting Basis", data["basis"].title()])
    writer.writerow([])
    writer.writerow(["VAT201 Field", "Description", "Amount (ZAR)"])
    writer.writerow(["Field 1", "Standard-rated supplies (Incl. VAT)", f"{f['field_1_standard_supplies_incl']:.2f}"])
    writer.writerow(["Field 2", "Zero-rated supplies", f"{f['field_2_zero_rated_supplies']:.2f}"])
    writer.writerow(["Field 3", "Exempt supplies", f"{f['field_3_exempt_supplies']:.2f}"])
    writer.writerow(["Field 4", "Output Tax", f"{f['field_4_output_vat']:.2f}"])
    writer.writerow(["Field 14", "Input Tax — Capital Goods", f"{f['field_14_capital_goods_input_vat']:.2f}"])
    writer.writerow(["Field 15", "Input Tax — Other Goods & Services", f"{f['field_15_other_goods_input_vat']:.2f}"])
    writer.writerow(["Field 19", "Total Input Tax", f"{f['field_19_total_input_vat']:.2f}"])
    writer.writerow([
        "Field 20",
        "Net VAT Payable to SARS" if f["field_20_net_vat"] >= 0 else "Net VAT Refundable from SARS",
        f"{f['field_20_net_vat']:.2f}",
    ])
    writer.writerow([])
    writer.writerow(["Source Transactions"])
    writer.writerow([
        "Date",
        "Type",
        "Number",
        "Customer / Supplier",
        "Description",
        "VAT Code",
        "Capital Goods",
        "VAT201 Field",
        "Excl. VAT",
        "VAT",
        "Incl. VAT",
    ])
    for row in data["transactions"]:
        writer.writerow([
            row["date"],
            row["type"],
            row["number"],
            row["party"],
            row["description"],
            row["vat_code"],
            "Yes" if row["is_capital_goods"] else "No",
            row["vat201_field"],
            f"{row['excl_amount']:.2f}",
            f"{row['vat_amount']:.2f}",
            f"{row['incl_amount']:.2f}",
        ])

    filename = f"SARS_VAT201_{data['start_date']}_{data['end_date']}.csv"
    return Response(
        content=buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": content_disposition(filename)},
    )


@router.get("/vat201/pdf")
def vat201_pdf(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    basis: Optional[str] = Query(default=None),
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    """Render a print-ready forest-green A4 SARS VAT201 Return PDF."""
    from app.services.pdf_service import _render, render_pdf

    data = _build_vat201(db, start_date, end_date, basis)
    settings = get_all_settings(db)
    html = _render(
        "vat201_pdf.html",
        settings,
        data=data,
        generated_on=date.today(),
    )
    pdf_bytes = render_pdf(html)
    filename = f"SARS_VAT201_{data['start_date']}_to_{data['end_date']}.pdf"
    disposition = "attachment" if download else "inline"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": content_disposition(filename, disposition)},
    )
