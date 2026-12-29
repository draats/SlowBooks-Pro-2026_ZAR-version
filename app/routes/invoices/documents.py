from app.routes._print import print_html
from typing import Optional as _Optional

from pydantic import Field

from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import Response
from app.schemas.common import StrictModel
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import get_db
from app.models.invoices import Invoice
from app.services.pdf_service import generate_invoice_pdf, render_invoice_html
from app.services.settings_service import get_all_settings as get_settings
from app.services.request_utils import content_disposition
from app.services.terminology import AsWritten, said, terms_for, terms_from_db
from app.services.donor_documents import invoice_doc_kind, invoice_name
from app.services.draft_invoices import refuse_if_draft

from app.routes.invoices._router import router


class _EmailInvoiceRequest(StrictModel):
    recipient: _Optional[str] = None
    subject: _Optional[str] = None
    # The Email Invoice dialog has always posted `message`, and this model
    # is a StrictModel — so every send from the interface was rejected 422
    # before it reached any of the code below. The box was not merely
    # ignored; it broke the button it sat on (issue #140, mdornich).
    message: _Optional[str] = None
    # Copies on this send (#611): comma-separated addresses, or none. Bounded
    # so a pasted novel cannot reach the log columns.
    cc: _Optional[str] = Field(default=None, max_length=2000)
    bcc: _Optional[str] = Field(default=None, max_length=2000)


@router.get("/{invoice_id}/pdf")
def invoice_pdf(invoice_id: int, db: Session = Depends(get_db)):
    """Generate the invoice PDF."""
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    company = get_settings(db)
    pdf_bytes = generate_invoice_pdf(inv, company)
    doc_kind = invoice_doc_kind(inv, terms_for(company))
    file_prefix = (
        "Tax_Invoice"
        if doc_kind == "Invoice" and company.get("vat_registered") == "true"
        else doc_kind
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": content_disposition(
                f"{file_prefix}_{inv.invoice_number}.pdf"
            )
        },
    )


@router.get("/{invoice_id}/delivery-note/pdf")
def invoice_delivery_note_pdf(
    invoice_id: int,
    courier: str = Query(default=""),
    waybill: str = Query(default=""),
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    """Generate a forest-green A4 Delivery Note / Packing Slip PDF (no prices)."""
    from decimal import Decimal
    from app.models.invoices import InvoiceLine
    from app.services.pdf_service import _render, render_pdf

    inv = (
        db.query(Invoice)
        .options(
            joinedload(Invoice.customer),
            selectinload(Invoice.lines).joinedload(InvoiceLine.item),
        )
        .filter(Invoice.id == invoice_id)
        .first()
    )
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")

    def _fmt_qty(val: Decimal) -> str:
        if val == val.to_integral_value():
            return str(int(val))
        return f"{val.normalize():f}"

    customer = inv.customer
    ship_lines: list[str] = []
    if customer:
        if customer.ship_address1 or customer.ship_city or customer.ship_zip:
            a1, a2, city, st, zp = (
                customer.ship_address1,
                customer.ship_address2,
                customer.ship_city,
                customer.ship_state,
                customer.ship_zip,
            )
        else:
            a1, a2, city, st, zp = (
                inv.bill_address1 or customer.bill_address1,
                inv.bill_address2 or customer.bill_address2,
                inv.bill_city or customer.bill_city,
                inv.bill_state or customer.bill_state,
                inv.bill_zip or customer.bill_zip,
            )
        if a1:
            ship_lines.append(a1)
        if a2:
            ship_lines.append(a2)
        loc = ", ".join(p for p in (city, st) if p)
        if zp:
            loc = f"{loc} {zp}".strip()
        if loc:
            ship_lines.append(loc)

    dn_lines = []
    total_units = Decimal("0")
    for ln in inv.lines:
        qty = Decimal(str(ln.quantity or 0))
        total_units += qty
        item = getattr(ln, "item", None)
        code = (getattr(item, "sku", None) or getattr(item, "code", None) or "") if item else ""
        dn_lines.append(
            {
                "code": code,
                "description": ln.description or (item.name if item else ""),
                "quantity_label": _fmt_qty(qty),
                "unit": getattr(ln, "unit", None) or "",
            }
        )

    company = get_settings(db)
    dn_number = f"DN-{inv.invoice_number}"
    html = _render(
        "delivery_note_pdf.html",
        company,
        dn_number=dn_number,
        source_label=invoice_doc_kind(inv, terms_for(company)),
        doc_number=inv.invoice_number,
        doc_date=inv.date,
        po_number=inv.po_number or "",
        customer=customer,
        ship_lines=ship_lines,
        courier=courier.strip(),
        waybill=waybill.strip(),
        lines=dn_lines,
        total_units_label=_fmt_qty(total_units),
        notes=inv.notes or "",
    )
    pdf_bytes = render_pdf(html)
    disposition = "attachment" if download else "inline"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": content_disposition(
                f"Delivery_Note_{inv.invoice_number}.pdf", disposition
            )
        },
    )


@router.get("/{invoice_id}/print-preview")
def invoice_print_preview(invoice_id: int, db: Session = Depends(get_db)):
    """Render invoice as HTML page for browser print dialog (window.print())"""
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    company = get_settings(db)
    from fastapi.responses import HTMLResponse

    # The PDF's own renderer, so the printed page and the saved PDF share
    # one set of filters and helpers, and the same logo preference.
    html_str = render_invoice_html(inv, company)
    # Wrap with auto-print script
    html_str = print_html(html_str)
    return HTMLResponse(content=html_str)


def _email_recipient(db: Session, inv: Invoice, data: _EmailInvoiceRequest) -> str:
    """The typed address, else the customer's email on file, else the
    customer's first contact that receives invoices (#1231), else ""."""
    from app.services.contacts import send_to

    return (data.recipient or "").strip() or send_to(db, inv.customer, "invoice")


@router.post("/{invoice_id}/email-preview")
def email_invoice_preview(
    invoice_id: int,
    data: _EmailInvoiceRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Exactly what the send would produce, without sending it.

    Read-only: no mail, no EmailLog row, no PDF rendered. It exists because
    an operator editing the `invoice_email` template had no way to see the
    result short of mailing a real customer — and for four releases the
    template they were editing was not used at all.
    """
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    company = get_settings(db)

    from app.services.email_service import render_invoice_email_parts
    from app.services.payments import invoice_pay_url

    pay_url = invoice_pay_url(db, request.base_url, inv)

    subject, html_body = render_invoice_email_parts(
        inv, company, pay_url=pay_url, note=data.message, db=db, subject=data.subject
    )
    # The address the send would use: typed, else the customer's (#496).
    recipient = _email_recipient(db, inv, data) or None
    return {"recipient": recipient, "subject": subject, "html_body": html_body}


@router.post("/{invoice_id}/email")
def email_invoice(
    invoice_id: int,
    data: _EmailInvoiceRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Email invoice as PDF attachment — Feature 8. A draft is posted
    first: it is not an invoice the customer owes yet."""
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    refuse_if_draft(db, inv, "be emailed")
    # Stripe emailed it, or is about to (#1692): one invoice, one email
    from app.services.stripe_invoicing import refuse_if_held

    refuse_if_held(db, inv, "emailed")
    # Settle the recipient before anything is logged: the typed address, else
    # the customer's email on file. EmailLog.recipient is NOT NULL, so an
    # empty recipient would crash send_email() on its own log row — and the
    # outer except would crash again logging the same None — instead of a
    # clean bounce (#496).
    recipient = _email_recipient(db, inv, data)
    if not recipient:
        raise HTTPException(
            status_code=400,
            # the document by its own name (a program-fee invoice is no pledge)
            detail=said(
                "This {} has no email address to send to. Add one to the "
                "customer or type one here.",
                invoice_name(inv, terms_from_db(db)).lower(),
            ),
        )
    # The copies: as the request names them, or, when it names none, the
    # customer's contacts that receive invoices (#1231).
    from app.services.contacts import copies_for

    cc = copies_for(db, inv.customer, "invoice", data, recipient)
    # An entry that is not an address, too many copies, or one too long is a
    # 400 with the reason before anything is rendered or sent.
    from app.services.email_service import bad_addresses, clean_addresses

    rejected = bad_addresses(cc) + bad_addresses(data.bcc)
    if rejected:
        raise HTTPException(
            status_code=400,
            # what was typed, shown as it was typed
            detail=AsWritten("Not an email address: " + ", ".join(rejected[:5]) + "."),
        )
    # The caps count the always-copy settings too: forty-nine typed plus two
    # in Settings is fifty-one, refused here in the limit's own words rather
    # than as a failed send blamed on the SMTP settings (W-52).
    from app.services.email_service import _get_smtp_settings, copy_lists

    try:
        copy_lists(_get_smtp_settings(db), cc, data.bcc)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    company = get_settings(db)
    # read by the failure log below even when the PDF fails first (a local
    # template refused, #1235), before the subject is worked out
    subject = None
    try:
        from app.services.email_service import send_email, render_invoice_email_parts
        from app.models.email_log import EmailLog

        pdf_bytes = generate_invoice_pdf(inv, company)

        # The pay link, when the invoice offers one (a provider enabled,
        # Online Payments shown, not kept off online payment)
        from app.services.payments import invoice_pay_url

        pay_url = invoice_pay_url(db, request.base_url, inv)

        # One renderer for the preview and the send, so what an operator is
        # shown is what a customer receives. `db` is what makes the saved
        # `invoice_email` template load at all — it never did before (#140).
        subject, html_body = render_invoice_email_parts(
            inv,
            company,
            pay_url=pay_url,
            note=data.message,
            db=db,
            subject=data.subject,
        )
        # send_email() writes its own EmailLog row on every path (sent,
        # failed, and SMTP-not-configured), so the route must not log again
        # or every send produces two rows.
        sent = send_email(
            db=db,
            to_email=recipient,
            subject=subject,
            html_body=html_body,
            attachment_bytes=pdf_bytes,
            attachment_name=(
                f"{invoice_doc_kind(inv, terms_for(company))}_{inv.invoice_number}.pdf"
            ),
            entity_type="invoice",
            entity_id=inv.id,
            cc=cc,
            bcc=data.bcc,
        )
        # It returns False rather than raising when SMTP is unconfigured or
        # the send fails; reporting "sent" regardless would be a lie.
        if not sent:
            from app.routes._roles import reads_mail_server_words
            from app.services.email_errors import send_failed_detail

            raise HTTPException(
                status_code=502,
                detail=send_failed_detail(
                    db, "invoice", inv.id, reads_mail_server_words(request)
                ),
            )
        from app.services.email_errors import sent_answer

        # with a note when the server refused a copy
        return sent_answer(db, "invoice", inv.id)
    except HTTPException:
        raise
    except Exception as e:
        # A failure before send_email() ran (rendering, the payment URL)
        # has no EmailLog row yet; write one, with the same sanitised text
        # the response gets — SMTP and provider errors carry hostnames.
        from app.models.email_log import EmailLog
        from app.services.email_errors import stored_text
        from app.services.local_templates import LocalTemplateError
        from app.services.safe_errors import safe_message

        if isinstance(e, LocalTemplateError):
            # safe_message logs only the sentence; the path and the error
            # behind a refused local template (#1235) belong in the log
            import logging

            logging.getLogger(__name__).warning("%s", e, exc_info=True)
        message = safe_message(e, "invoice email")
        log = EmailLog(
            entity_type="invoice",
            entity_id=inv.id,
            recipient=recipient,
            cc=", ".join(clean_addresses(cc)) or None,
            bcc=", ".join(clean_addresses(data.bcc)) or None,
            subject=subject,
            status="failed",
            error_message=stored_text(message),
        )
        db.add(log)
        db.commit()
        raise HTTPException(status_code=500, detail=f"Email failed: {message}")
