"""Tests for Tier 2 South African (ZAR) enhancements (#6-#10):
#6  SnapScan/Zapper QR code & Yoco/PayFast Pay Online link on Invoices/Proformas
#7  28 Feb Stock Take Sheet & Stock Valuation / Gross Margin PDFs
#8  Product Bundles / Recipe Costing (BOM) & production build
#9  Customer Price Tiers & Default Customer Discount %
#10 Supplier Remittance Advice PDF & SA Bank Batch EFT CSV export
"""

import io
from datetime import date
from decimal import Decimal

from PIL import Image

from app.models.bills import Bill, BillPayment, BillPaymentAllocation
from app.models.contacts import Customer, Vendor
from app.models.estimates import Estimate, EstimateLine
from app.models.invoices import Invoice, InvoiceLine
from app.models.items import Item, ItemType
from app.services.pdf_service import _render, render_estimate_html, render_invoice_html
from app.services.settings_service import get_all_settings, set_setting


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (32, 32), color=(27, 67, 50))
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_feature6_payment_qr_and_pay_link(client, db_session, seed_accounts):
    # Upload QR code
    png = _make_png_bytes()
    resp = client.post(
        "/api/uploads/payment-qr",
        files={"file": ("snapscan_qr.png", png, "image/png")},
    )
    assert resp.status_code == 200, resp.text
    qr_path = resp.json()["path"]
    assert qr_path.startswith("/api/uploads/payment-qr/")

    # Serve QR with sandbox CSP
    img_resp = client.get(qr_path)
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"] == "image/png"
    assert "sandbox" in img_resp.headers.get("content-security-policy", "")

    # Reject javascript: scheme on Pay Online link
    bad = client.put(
        "/api/settings",
        json={"invoice_pay_link_url": "javascript:alert(1)"},
    )
    assert bad.status_code == 422

    # Save valid HTTPS Pay Online link
    ok = client.put(
        "/api/settings",
        json={
            "invoice_pay_link_url": "https://pay.yoco.com/karoo-botanicals",
            "invoice_pay_link_label": "Pay Online (Yoco)",
            "invoice_payment_qr_label": "Scan with SnapScan",
        },
    )
    assert ok.status_code == 200, ok.text
    db_session.expire_all()
    settings = get_all_settings(db_session)

    # Create customer + invoice + proforma
    cust = Customer(name="Karoo Spa", email="spa@example.co.za")
    db_session.add(cust)
    db_session.flush()

    inv = Invoice(
        invoice_number="INV-2001",
        customer_id=cust.id,
        date=date(2026, 12, 1),
        due_date=date(2026, 12, 31),
        subtotal=Decimal("200.00"),
        tax_amount=Decimal("0.00"),
        total=Decimal("200.00"),
        balance_due=Decimal("200.00"),
    )
    inv.lines.append(
        InvoiceLine(
            description="Sample Oil",
            quantity=Decimal("2"),
            rate=Decimal("100.00"),
            amount=Decimal("200.00"),
        )
    )
    db_session.add(inv)

    pro = Estimate(
        estimate_number="PI-2001",
        doc_type="proforma",
        customer_id=cust.id,
        date=date(2026, 12, 1),
        subtotal=Decimal("200.00"),
        tax_amount=Decimal("0.00"),
        total=Decimal("200.00"),
    )
    pro.lines.append(
        EstimateLine(
            description="Sample Oil",
            quantity=Decimal("2"),
            rate=Decimal("100.00"),
            amount=Decimal("200.00"),
        )
    )
    db_session.add(pro)
    db_session.flush()

    inv_html = render_invoice_html(inv, settings)
    assert "data:image/png;base64," in inv_html
    assert "Scan with SnapScan" in inv_html
    assert "https://pay.yoco.com/karoo-botanicals" in inv_html

    pro_html = render_estimate_html(pro, settings)
    assert "data:image/png;base64," in pro_html
    assert "https://pay.yoco.com/karoo-botanicals" in pro_html

    # Delete QR
    del_resp = client.delete("/api/uploads/payment-qr")
    assert del_resp.status_code == 200
    assert client.get(qr_path).status_code == 404


def test_feature7_stock_valuation_and_take_sheet(client, db_session, seed_accounts):
    item = Item(
        name="Lavender Roller 10ml",
        code="LR-10",
        item_type=ItemType.PRODUCT,
        rate=Decimal("80.00"),
        cost=Decimal("30.00"),
        avg_cost=Decimal("32.00"),
        track_inventory=True,
        quantity_on_hand=Decimal("10"),
        is_active=True,
    )
    db_session.add(item)
    db_session.flush()
    db_session.commit()

    resp = client.get("/api/reports/stock-valuation?as_of=2027-02-28")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["summary"]["sku_count"] >= 1
    row = next(r for r in data["items"] if r["code"] == "LR-10")
    assert row["stock_value"] == 320.0
    assert row["retail_value"] == 800.0
    assert row["potential_margin"] == 480.0
    assert row["margin_pct"] == 60.0

    settings = get_all_settings(db_session)
    val_html = _render(
        "stock_valuation_pdf.html",
        settings,
        data=data,
        company_logo_data_uri="",
        paper_size="a4",
    )
    assert "STOCK VALUATION" in val_html
    assert "Lavender Roller 10ml" in val_html
    assert "Section 22" in val_html
    assert "SlowBooks" not in val_html

    sheet_html = _render(
        "stock_take_sheet_pdf.html",
        settings,
        data=data,
        include_system_qty=False,
        company_logo_data_uri="",
        paper_size="a4",
    )
    assert "Blind Count Clipboard Sheet" in sheet_html
    assert "System Qty" not in sheet_html
    assert "Counted By" in sheet_html


def test_feature8_bom_recipe_and_build(client, db_session, seed_accounts):
    oil = Item(
        name="Carrier Oil",
        code="RM-OIL",
        item_type=ItemType.MATERIAL,
        cost=Decimal("10.00"),
        avg_cost=Decimal("10.00"),
        rate=Decimal("0.00"),
        track_inventory=True,
        quantity_on_hand=Decimal("50"),
    )
    bottle = Item(
        name="Glass Roller Bottle",
        code="RM-BTL",
        item_type=ItemType.MATERIAL,
        cost=Decimal("5.00"),
        avg_cost=Decimal("5.00"),
        rate=Decimal("0.00"),
        track_inventory=True,
        quantity_on_hand=Decimal("20"),
    )
    finished = Item(
        name="Calm Roller 10ml",
        code="FG-CALM",
        item_type=ItemType.PRODUCT,
        cost=Decimal("0.00"),
        avg_cost=Decimal("0.00"),
        rate=Decimal("65.00"),
        track_inventory=True,
        quantity_on_hand=Decimal("0"),
    )
    db_session.add_all([oil, bottle, finished])
    db_session.commit()

    # Reject self-reference
    bad = client.put(
        f"/api/items/{finished.id}/bom",
        json={"components": [{"component_item_id": finished.id, "quantity": 1}]},
    )
    assert bad.status_code == 400

    # Save valid BOM and sync cost
    save = client.put(
        f"/api/items/{finished.id}/bom",
        json={
            "components": [
                {"component_item_id": oil.id, "quantity": 2, "notes": "2 units oil"},
                {"component_item_id": bottle.id, "quantity": 1, "notes": "1 bottle"},
            ],
            "sync_item_cost": True,
        },
    )
    assert save.status_code == 200, save.text
    bom = save.json()
    assert Decimal(str(bom["bom_unit_cost"])) == Decimal("25.00")
    assert Decimal(str(bom["gross_margin_amount"])) == Decimal("40.00")
    assert bom["max_buildable_units"] == 20  # bottle limits (20/1 vs 50/2=25)

    # Record production build of 4 units
    build = client.post(
        f"/api/items/{finished.id}/bom/build",
        json={"quantity": 4, "date": "2026-12-26", "memo": "Morning batch"},
    )
    assert build.status_code == 200, build.text
    res = build.json()
    assert res["quantity_built"] == 4.0
    assert res["unit_build_cost"] == 25.0
    assert res["total_build_cost"] == 100.0
    assert res["new_quantity_on_hand"] == 4.0

    db_session.refresh(oil)
    db_session.refresh(bottle)
    db_session.refresh(finished)
    assert Decimal(str(oil.quantity_on_hand)) == Decimal("42")
    assert Decimal(str(bottle.quantity_on_hand)) == Decimal("16")
    assert Decimal(str(finished.quantity_on_hand)) == Decimal("4")


def test_feature9_customer_price_tiers(client, db_session, seed_accounts):
    # Invalid discount rejected
    bad = client.post(
        "/api/customers",
        json={"name": "Bad Discount", "default_discount_pct": 120},
    )
    assert bad.status_code == 422

    bad_neg = client.post(
        "/api/customers",
        json={"name": "Neg Discount", "default_discount_pct": -5},
    )
    assert bad_neg.status_code == 422

    # Create with wholesale tier
    ok = client.post(
        "/api/customers",
        json={
            "name": "Karoo Wellness",
            "price_tier": "wholesale",
            "default_discount_pct": 20,
        },
    )
    assert ok.status_code == 201, ok.text
    body = ok.json()
    assert body["price_tier"] == "wholesale"
    assert Decimal(str(body["default_discount_pct"])) == Decimal("20.00")

    # Update tier & discount
    upd = client.put(
        f"/api/customers/{body['id']}",
        json={"price_tier": "trade", "default_discount_pct": 15},
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["price_tier"] == "trade"
    assert Decimal(str(upd.json()["default_discount_pct"])) == Decimal("15.00")


def test_feature10_remittance_pdf_and_batch_eft_csv(client, db_session, seed_accounts):
    vendor = Vendor(
        name="=HYPERLINK(\"http://evil\") Botanicals",
        company="Karoo Botanicals",
        email="ap@karoo.co.za",
        bank_name="FNB",
        bank_account_holder="Karoo Botanicals (Pty) Ltd",
        bank_account_number="62123456789",
        bank_branch_code="250655",
        bank_account_type="Cheque / Current",
    )
    db_session.add(vendor)
    db_session.flush()

    bill = Bill(
        bill_number="SUP-001",
        vendor_id=vendor.id,
        date=date(2026, 12, 10),
        due_date=date(2026, 12, 30),
        subtotal=Decimal("500.00"),
        total=Decimal("500.00"),
        amount_paid=Decimal("500.00"),
        balance_due=Decimal("0.00"),
    )
    db_session.add(bill)
    db_session.flush()

    pmt = BillPayment(
        vendor_id=vendor.id,
        date=date(2026, 12, 15),
        amount=Decimal("500.00"),
        method="eft",
        check_number="EFT-1001",
        notes="Invoice SUP-001 settlement",
    )
    db_session.add(pmt)
    db_session.flush()
    db_session.add(
        BillPaymentAllocation(
            bill_payment_id=pmt.id, bill_id=bill.id, amount=Decimal("500.00")
        )
    )
    db_session.commit()

    # Render remittance advice template directly
    set_setting(db_session, "home_currency", "ZAR")
    db_session.flush()
    settings = get_all_settings(db_session)
    html = _render(
        "remittance_advice_pdf.html",
        settings,
        remittance_number=f"REM-{pmt.id:05d}",
        payment=pmt,
        vendor=vendor,
        allocations=[
            {
                "bill_number": "SUP-001",
                "bill_date": bill.date,
                "bill_total": 500.0,
                "discount_amount": 0.0,
                "amount_applied": 500.0,
                "remaining_balance": 0.0,
            }
        ],
        allocated_total=500.0,
        discount_total=0.0,
        unapplied_amount=0.0,
        company_logo_data_uri="",
    )
    assert "REMITTANCE ADVICE" in html
    assert "SUP-001" in html
    assert "62123456789" in html
    assert "SlowBooks" not in html

    # Batch EFT export CSV (FNB + formula safety check)
    vendor.bank_account_holder = "=SUM(1,2) Evil"
    db_session.commit()

    csv_resp = client.get(
        f"/api/bill-payments/batch-eft/export?bank_format=fnb&ids={pmt.id}"
    )
    assert csv_resp.status_code == 200, csv_resp.text
    text = csv_resp.text
    assert "Recipient Name" in text
    assert "'=SUM(1,2) Evil" in text
    assert "62123456789" in text
    assert "500.00" in text

    # Unsupported bank format returns 400
    bad_fmt = client.get(
        f"/api/bill-payments/batch-eft/export?bank_format=invalid&ids={pmt.id}"
    )
    assert bad_fmt.status_code == 400
