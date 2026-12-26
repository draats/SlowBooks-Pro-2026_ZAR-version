"""Tests for Tier 3 South African (ZAR) specialist modules (#11-#13):
#11 SA Payroll (PAYE, UIF, SDL, Payslips, EMP201/EMP501, SimplePay/Sage CSV Import)
#12 SARS Fixed Asset Wear-and-Tear Presets (Sec 12E SBC & Sec 11(e))
#13 Turnover Tax (Micro Business <= R1m), Dividends Tax (20% DWT / DTR01) & Director's Loan
"""

from datetime import date
from decimal import Decimal

from app.models.accounts import Account, AccountType
from app.models.fixed_assets import FixedAsset, FixedAssetType
from app.models.sa_payroll import SaPayrollLine, SaPayrollRun
from app.models.transactions import Transaction, TransactionLine
from app.routes.reports.sars_statutory import _calc_turnover_tax
from app.services.pdf_service import _render
from app.services.sa_payroll import calc_monthly_sa_payroll_line
from app.services.settings_service import get_all_settings, set_setting


def test_feature11_sa_payroll_calc_and_run_lifecycle(client, db_session, seed_accounts):
    # Below tax threshold -> R0 PAYE
    low = calc_monthly_sa_payroll_line(gross_salary=Decimal("7000"))
    assert low["paye"] == Decimal("0.00")
    assert low["uif_employee"] == Decimal("70.00")
    assert low["uif_employer"] == Decimal("70.00")
    assert low["sdl"] == Decimal("0.00")
    assert low["net_pay"] == Decimal("6930.00")

    # R30,000/mo with 2 medical dependants & SDL enabled -> UIF capped at R177.12
    hi = calc_monthly_sa_payroll_line(
        gross_salary=Decimal("30000"),
        medical_dependants=2,
        include_sdl=True,
    )
    assert hi["uif_employee"] == Decimal("177.12")
    assert hi["uif_employer"] == Decimal("177.12")
    assert hi["sdl"] == Decimal("300.00")
    assert hi["medical_credit"] == Decimal("728.00")
    assert hi["paye"] > Decimal("0")

    # Create draft run
    create = client.post(
        "/api/sa-payroll/runs",
        json={
            "pay_period": "2026-12",
            "pay_date": "2026-12-25",
            "include_sdl": True,
            "lines": [
                {
                    "employee_name": "=EVIL() Thabo Mokoena",
                    "id_number": "9001015009087",
                    "tax_number": "0123456789",
                    "age_band": "under_65",
                    "medical_dependants": 1,
                    "gross_salary": 25000,
                }
            ],
        },
    )
    assert create.status_code == 201, create.text
    run = create.json()
    assert run["status"] == "draft"
    assert run["total_sdl"] == 250.0

    # Post run to GL
    posted = client.post(f"/api/sa-payroll/runs/{run['id']}/post", json={})
    assert posted.status_code == 200, posted.text
    assert posted.json()["status"] == "posted"
    assert posted.json()["transaction_id"] is not None

    # Cannot delete posted run
    del_resp = client.delete(f"/api/sa-payroll/runs/{run['id']}")
    assert del_resp.status_code == 400

    # EMP201 summary
    e201 = client.get("/api/sa-payroll/emp201?period=2026-12")
    assert e201.status_code == 200, e201.text
    assert e201.json()["due_date"] == "2027-01-07"
    assert e201.json()["total_uif"] == 354.24

    # EMP501 + CSV formula safety
    e501_csv = client.get("/api/sa-payroll/emp501/csv?tax_year=2027&period=annual")
    assert e501_csv.status_code == 200, e501_csv.text
    assert "'=EVIL() Thabo Mokoena" in e501_csv.text

    # Render payslip & EMP201 HTML templates
    set_setting(db_session, "home_currency", "ZAR")
    db_session.flush()
    settings = get_all_settings(db_session)
    db_run = db_session.get(SaPayrollRun, run["id"])
    db_line = db_session.query(SaPayrollLine).filter_by(run_id=db_run.id).first()

    ps_html = _render("sa_payslip_pdf.html", settings, run=db_run, line=db_line, company_logo_data_uri="")
    assert "PAYSLIP" in ps_html
    assert "Thabo Mokoena" in ps_html
    assert "SlowBooks" not in ps_html

    e201_html = _render("sa_emp201_pdf.html", settings, data=e201.json(), company_logo_data_uri="")
    assert "SARS EMP201" in e201_html
    assert "SlowBooks" not in e201_html


def test_feature11_simplepay_sage_csv_import(client, db_session, seed_accounts):
    # Ensure we have two active accounts (use seeded accounts)
    exp = db_session.query(Account).filter(Account.account_type == AccountType.EXPENSE).first()
    bank = db_session.query(Account).filter(Account.account_type == AccountType.ASSET).first()
    assert exp and bank

    balanced_csv = (
        "Account Code,Account Name,Debit,Credit\n"
        f"{exp.account_number or ''},{exp.name},15000.00,0.00\n"
        f"{bank.account_number or ''},{bank.name},0.00,15000.00\n"
    )
    prev = client.post("/api/sa-payroll/import-journal/preview", json={"csv_text": balanced_csv})
    assert prev.status_code == 200, prev.text
    assert prev.json()["is_balanced"] is True
    assert prev.json()["unmatched_count"] == 0

    post = client.post(
        "/api/sa-payroll/import-journal/post",
        json={"csv_text": balanced_csv, "post_date": "2026-12-25", "memo": "SimplePay import"},
    )
    assert post.status_code == 200, post.text
    assert post.json()["total_debit"] == 15000.0

    # Unbalanced CSV rejected
    unbalanced_csv = (
        "Account Code,Account Name,Debit,Credit\n"
        f"{exp.account_number or ''},{exp.name},15000.00,0.00\n"
        f"{bank.account_number or ''},{bank.name},0.00,10000.00\n"
    )
    bad = client.post("/api/sa-payroll/import-journal/post", json={"csv_text": unbalanced_csv})
    assert bad.status_code == 400


def test_feature12_sars_fixed_asset_presets_and_schedule(client, db_session, seed_accounts):
    presets = client.get("/api/fixed-assets/sa-presets")
    assert presets.status_code == 200
    assert len(presets.json()) >= 8

    # First seed creates all presets; second seed is idempotent
    s1 = client.post("/api/fixed-assets/sa-presets/seed", json={})
    assert s1.status_code == 200, s1.text
    assert s1.json()["created_count"] >= 8

    s2 = client.post("/api/fixed-assets/sa-presets/seed", json={})
    assert s2.status_code == 200
    assert s2.json()["created_count"] == 0

    sbc_type = (
        db_session.query(FixedAssetType)
        .filter(FixedAssetType.name.like("%50/30/20%"))
        .first()
    )
    small_type = (
        db_session.query(FixedAssetType)
        .filter(FixedAssetType.name.like("%< R7,000%"))
        .first()
    )
    assert sbc_type and small_type

    db_session.add_all(
        [
            FixedAsset(
                asset_number="FA-0001",
                name="Commercial Bottler",
                asset_type_id=sbc_type.id,
                purchase_date=date(2026, 4, 1),
                purchase_price=Decimal("100000.00"),
            ),
            FixedAsset(
                asset_number="FA-0002",
                name="Barcode Scanner",
                asset_type_id=small_type.id,
                purchase_date=date(2026, 5, 1),
                purchase_price=Decimal("4500.00"),
            ),
        ]
    )
    db_session.commit()

    sched = client.get("/api/fixed-assets/sars-schedule")
    assert sched.status_code == 200, sched.text
    by_num = {a["asset_number"]: a for a in sched.json()["assets"]}

    assert by_num["FA-0001"]["year_1"] == 50000.0
    assert by_num["FA-0001"]["year_2"] == 30000.0
    assert by_num["FA-0001"]["year_3"] == 20000.0
    assert by_num["FA-0002"]["year_1"] == 4500.0
    assert by_num["FA-0002"]["year_2"] == 0.0


def test_feature13_turnover_tax_dwt_and_dla(client, db_session, seed_accounts):
    assert _calc_turnover_tax(Decimal("300000")) == (Decimal("0.00"), True)
    assert _calc_turnover_tax(Decimal("400000")) == (Decimal("650.00"), True)
    assert _calc_turnover_tax(Decimal("600000")) == (Decimal("3650.00"), True)
    assert _calc_turnover_tax(Decimal("900000")) == (Decimal("11150.00"), True)
    _, eligible_over = _calc_turnover_tax(Decimal("1200000"))
    assert eligible_over is False

    # IRP6 with turnover tax profile returns 4-way comparison
    irp6 = client.get("/api/reports/irp6?entity_profile=turnover")
    assert irp6.status_code == 200, irp6.text
    assert irp6.json()["entity_profile"] == "turnover"
    profiles = {c["profile"] for c in irp6.json()["comparison"]}
    assert profiles == {"sbc", "company", "individual", "turnover"}

    # Create Director's Loan Account with R50,000 debit balance (director owes company)
    dla_acc = Account(
        account_number="1450",
        name="Director's Loan Account",
        account_type=AccountType.ASSET,
        is_active=True,
    )
    bank = db_session.query(Account).filter(Account.account_type == AccountType.ASSET).first()
    db_session.add(dla_acc)
    db_session.flush()

    txn = Transaction(date=date(2026, 6, 15), description="Loan to director", reference="DLA-01")
    db_session.add(txn)
    db_session.flush()
    db_session.add_all(
        [
            TransactionLine(transaction_id=txn.id, account_id=dla_acc.id, debit=Decimal("50000.00"), credit=Decimal("0.00"), description="Advance"),
            TransactionLine(transaction_id=txn.id, account_id=bank.id, debit=Decimal("0.00"), credit=Decimal("50000.00"), description="Advance"),
        ]
    )
    db_session.commit()

    resp = client.get("/api/reports/dividends-and-dla?gross_dividend=100000&as_of=2026-12-26")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["dwt"]["dwt_tax"] == 20000.0
    assert data["dwt"]["net_dividend"] == 80000.0
    assert data["dwt"]["dtr01_due_date"] == "2027-01-31"
    assert data["dla"]["direction"] == "director_owes_company"
    assert data["dla"]["section_7c_warning"] is not None

    # Render DWT / DLA PDF template
    set_setting(db_session, "home_currency", "ZAR")
    db_session.flush()
    settings = get_all_settings(db_session)
    html = _render("dwt_dla_pdf.html", settings, data=data, company_logo_data_uri="")
    assert "DWT (DTR01)" in html
    assert "Director&#39;s Loan Account" in html
    assert "&amp;mdash;" not in html
    assert "SlowBooks" not in html
