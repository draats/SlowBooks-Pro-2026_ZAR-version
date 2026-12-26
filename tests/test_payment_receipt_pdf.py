"""Tests for standalone forest-green A4 Payment Receipt / Proof of Payment PDF."""

from datetime import date
from decimal import Decimal

from app.models.contacts import Customer
from app.models.invoices import Invoice, InvoiceStatus


def _create_customer_and_invoice(db_session, suffix="1"):
    customer = Customer(
        name=f"Receipt Test Customer {suffix}",
        company=f"Receipt Co {suffix} (Pty) Ltd",
        email=f"billing{suffix}@example.co.za",
        phone="012 555 0100",
        bill_address1="10 Church Street",
        bill_city="Pretoria",
        bill_state="Gauteng",
        bill_zip="0001",
        vat_number="4123456789",
        is_active=True,
    )
    db_session.add(customer)
    db_session.flush()
    inv = Invoice(
        invoice_number=f"RCPT-INV-{suffix}",
        customer_id=customer.id,
        date=date(2026, 7, 1),
        status=InvoiceStatus.SENT,
        subtotal=Decimal("500.00"),
        tax_rate=Decimal("0"),
        tax_amount=Decimal("0"),
        total=Decimal("500.00"),
        amount_paid=Decimal("0"),
        balance_due=Decimal("500.00"),
    )
    db_session.add(inv)
    db_session.commit()
    return customer, inv


def test_payment_receipt_pdf_allocated_and_download(client, db_session, seed_accounts):
    customer, inv = _create_customer_and_invoice(db_session, "ALLOC")
    pay = client.post(
        "/api/payments",
        json={
            "customer_id": customer.id,
            "date": "2026-07-05",
            "amount": 500.00,
            "method": "EFT",
            "reference": "EFT-9001",
            "notes": "Settled in full",
            "allocations": [{"invoice_id": inv.id, "amount": 500.00}],
        },
    )
    assert pay.status_code == 201, pay.text
    pid = pay.json()["id"]

    r_inline = client.get(f"/api/payments/{pid}/receipt/pdf")
    assert r_inline.status_code == 200
    assert r_inline.headers["content-type"] == "application/pdf"
    assert r_inline.content.startswith(b"%PDF-")
    assert "inline" in r_inline.headers.get("content-disposition", "")
    assert f"RCPT-{pid:05d}" in r_inline.headers.get("content-disposition", "")

    r_dl = client.get(f"/api/payments/{pid}/receipt/pdf?download=true")
    assert r_dl.status_code == 200
    assert "attachment" in r_dl.headers.get("content-disposition", "")
    assert r_dl.content.startswith(b"%PDF-")


def test_payment_receipt_pdf_unapplied_and_voided(client, db_session, seed_accounts):
    customer, _ = _create_customer_and_invoice(db_session, "UNAPP")
    pay = client.post(
        "/api/payments",
        json={
            "customer_id": customer.id,
            "date": "2026-07-06",
            "amount": 250.00,
            "method": "EFT",
            "reference": "DEP-250",
            "allocations": [],
        },
    )
    assert pay.status_code == 201, pay.text
    pid = pay.json()["id"]

    r_unapp = client.get(f"/api/payments/{pid}/receipt/pdf")
    assert r_unapp.status_code == 200
    assert r_unapp.headers["content-type"] == "application/pdf"
    assert r_unapp.content.startswith(b"%PDF-")

    void_r = client.post(f"/api/payments/{pid}/void")
    assert void_r.status_code == 200, void_r.text

    r_void = client.get(f"/api/payments/{pid}/receipt/pdf")
    assert r_void.status_code == 200
    assert r_void.headers["content-type"] == "application/pdf"
    assert r_void.content.startswith(b"%PDF-")


def test_payment_receipt_template_renders_html(db_session, seed_accounts):
    """Runs even when WeasyPrint's native Pango/Cairo DLLs are absent."""
    from app.models.payments import Payment
    from app.services.pdf_service import _render
    from app.services.settings_service import get_all_settings

    customer, inv = _create_customer_and_invoice(db_session, "HTML")
    settings = get_all_settings(db_session)
    payment = Payment(
        id=42,
        customer_id=customer.id,
        date=date(2026, 7, 10),
        amount=Decimal("500.00"),
        method="EFT",
        reference="EFT-42",
        notes="Thank you",
        is_voided=False,
    )
    html = _render(
        "payment_receipt_pdf.html",
        settings,
        payment=payment,
        customer=customer,
        receipt_number="RCPT-00042",
        allocations=[
            {
                "invoice_number": inv.invoice_number,
                "invoice_date": inv.date,
                "invoice_total": inv.total,
                "applied_amount": Decimal("500.00"),
                "balance_due": Decimal("0.00"),
            }
        ],
        discounts=[],
        applied_total=Decimal("500.00"),
        unapplied=Decimal("0.00"),
        deposited_in="Business Bank Account",
        customer_balance_due=Decimal("0.00"),
    )
    assert "PAYMENT RECEIPT" in html
    assert "RCPT-00042" in html
    assert "Receipt Test Customer HTML" in html
    assert "RCPT-INV-HTML" in html
    assert "Settled in Full" in html
    assert "4123456789" in html
    assert "SlowBooks" not in html

    payment.is_voided = True
    html_void = _render(
        "payment_receipt_pdf.html",
        settings,
        payment=payment,
        customer=customer,
        receipt_number="RCPT-00042",
        allocations=[],
        discounts=[],
        applied_total=Decimal("0.00"),
        unapplied=Decimal("250.00"),
        deposited_in=None,
        customer_balance_due=Decimal("500.00"),
    )
    assert "VOID" in html_void
    assert "Unapplied Credit" not in html_void


def test_payment_receipt_pdf_missing_returns_404(client):
    r = client.get("/api/payments/999999/receipt/pdf")
    assert r.status_code == 404
    assert r.json()["detail"] == "Payment not found"
