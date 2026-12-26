"""Tests for forest-green A4 Delivery Note / Packing Slip PDF (no prices)."""

from datetime import date

from app.models.contacts import Customer
from app.services.pdf_service import _render
from app.services.settings_service import get_all_settings


def test_delivery_note_template_hides_prices_and_shows_signoff(db_session, seed_accounts):
    customer = Customer(
        name="Coastal Spa",
        company="Coastal Spa (Pty) Ltd",
        mobile="082 555 0199",
        bill_address1="12 Main Road",
        bill_city="Durban",
        bill_state="KwaZulu-Natal",
        bill_zip="4001",
        is_active=True,
    )
    db_session.add(customer)
    db_session.flush()
    settings = get_all_settings(db_session)

    html = _render(
        "delivery_note_pdf.html",
        settings,
        dn_number="DN-INV-1001",
        source_label="Tax Invoice",
        doc_number="INV-1001",
        doc_date=date(2026, 7, 15),
        po_number="PO-77",
        customer=customer,
        ship_lines=["12 Main Road", "Durban, KwaZulu-Natal 4001"],
        courier="The Courier Guy",
        waybill="TCG-8899",
        lines=[
            {
                "code": "EO-10",
                "description": "Lavender Oil 10ml",
                "quantity_label": "6",
                "unit": "",
            },
            {
                "code": "ROL-10",
                "description": "Calm Roller 10ml",
                "quantity_label": "4",
                "unit": "",
            },
        ],
        total_units_label="10",
        notes="Leave at reception.",
    )
    assert "DELIVERY NOTE" in html
    assert "DN-INV-1001" in html
    assert "Coastal Spa" in html
    assert "12 Main Road" in html
    assert "The Courier Guy" in html
    assert "TCG-8899" in html
    assert "Lavender Oil 10ml" in html
    assert "Calm Roller 10ml" in html
    assert "Received in Good Order" in html
    assert "Leave at reception." in html
    # Strictly no prices/totals/SlowBooks branding
    assert "999.99" not in html
    assert "Unit Price" not in html
    assert "Subtotal" not in html
    assert "SlowBooks" not in html


def test_invoice_delivery_note_missing_returns_404(client):
    r = client.get("/api/invoices/999999/delivery-note/pdf")
    assert r.status_code == 404
    assert r.json()["detail"] == "Invoice not found"


def test_estimate_delivery_note_missing_returns_404(client):
    r = client.get("/api/estimates/999999/delivery-note/pdf")
    assert r.status_code == 404
    assert r.json()["detail"] == "Estimate not found"
