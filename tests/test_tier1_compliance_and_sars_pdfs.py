"""Tests for Tier 1 Updates #4 & #5: SA Compliance Calendar widget,
SARS VAT201 PDF template, and SARS IRP6 PDF template."""

from datetime import date

from app.services.dashboard_widgets import sa_compliance_calendar
from app.services.pdf_service import _render
from app.services.settings_service import get_all_settings, set_setting


def test_sa_compliance_calendar_non_vat_and_vat(db_session, seed_accounts):
    set_setting(db_session, "vat_registered", "false")
    db_session.flush()
    res = sa_compliance_calendar(db_session)
    assert res["vat_registered"] is False
    items = res["items"]
    assert len(items) >= 4
    # Sorted by due_date ascending
    dates = [it["due_date"] for it in items]
    assert dates == sorted(dates)
    ids = {it["id"] for it in items}
    assert "irp6_1" in ids
    assert "irp6_2" in ids
    assert "ye_odometer" in ids
    assert "cipc_ar" in ids
    assert "vat201" not in ids

    # Now enable VAT and verify VAT201 deadline appears
    set_setting(db_session, "vat_registered", "true")
    db_session.flush()
    res_vat = sa_compliance_calendar(db_session)
    assert res_vat["vat_registered"] is True
    assert any(it["id"] == "vat201" for it in res_vat["items"])


def test_vat201_pdf_template_renders_html(db_session, seed_accounts):
    settings = get_all_settings(db_session)
    data = {
        "company_vat_number": "4123456789",
        "start_date": "2026-03-01",
        "end_date": "2026-04-30",
        "basis": "invoice",
        "fields": {
            "field_1_standard_supplies_incl": 11500.00,
            "field_2_zero_rated_supplies": 0.00,
            "field_3_exempt_supplies": 0.00,
            "field_4_output_vat": 1500.00,
            "field_14_capital_goods_input_vat": 0.00,
            "field_15_other_goods_input_vat": 300.00,
            "field_19_total_input_vat": 300.00,
            "field_20_net_vat": 1200.00,
        },
        "reconciliation": {
            "output_vat_ledger": 1500.00,
            "input_vat_ledger": 300.00,
            "net_vat_ledger": 1200.00,
            "variance": 0.00,
        },
        "transactions": [
            {
                "date": "2026-03-10",
                "type": "Invoice",
                "number": "INV-1001",
                "party": "Karoo Spa",
                "description": "Essential oils",
                "vat_code": "STD",
                "is_capital_goods": False,
                "excl_amount": 10000.00,
                "vat_amount": 1500.00,
                "incl_amount": 11500.00,
            }
        ],
    }
    html = _render("vat201_pdf.html", settings, data=data, generated_on=date(2026, 5, 1))
    assert "SARS VAT201 RETURN" in html
    assert "Field 1" in html
    assert "Field 4" in html
    assert "Field 19" in html
    assert "Field 20" in html
    assert "Karoo Spa" in html
    assert "SlowBooks" not in html


def test_irp6_pdf_template_renders_html(db_session, seed_accounts):
    settings = get_all_settings(db_session)
    data = {
        "tax_year": 2027,
        "fy_start": "2026-03-01",
        "fy_end": "2027-02-28",
        "as_of": "2026-08-31",
        "entity_profile": "sbc",
        "entity_profile_label": "Small Business Corporation (SBC)",
        "company_reg_number": "2025/123456/07",
        "company_tax_id": "9123456789",
        "period_1": {
            "start_date": "2026-03-01",
            "end_date": "2026-08-31",
            "due_date": "2026-08-31",
            "income": 150000.00,
            "cogs": 50000.00,
            "expenses": 40000.00,
            "actual_net_profit": 60000.00,
            "annualized_taxable_income": 120000.00,
            "estimated_annual_tax": 1470.00,
            "estimated_payment": 735.00,
        },
        "period_2": {
            "end_date": "2027-02-28",
            "due_date": "2027-02-28",
            "ytd_income": 300000.00,
            "ytd_cogs": 100000.00,
            "ytd_expenses": 80000.00,
            "ytd_net_profit": 120000.00,
            "projected_annual_taxable_income": 120000.00,
            "estimated_annual_tax": 1470.00,
            "first_payment_paid": 735.00,
            "estimated_payment": 735.00,
        },
        "disclaimer": "Estimate for planning and IRP6 preparation only.",
    }
    html = _render("irp6_pdf.html", settings, data=data, generated_on=date(2026, 8, 20))
    assert "PROVISIONAL TAX (IRP6)" in html
    assert "Estimated IRP6 Payment Due" in html
    assert "Small Business Corporation" in html
    assert "SlowBooks" not in html
