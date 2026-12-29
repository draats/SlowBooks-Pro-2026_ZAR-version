# SlowBooks Pro 2026 — South African (ZAR) Edition Changelog

This log tracks every change made in the **South African (ZAR) Edition** (`za-localization` branch) relative to the original upstream SlowBooks Pro 2026 and across each ZAR Windows installer release (`zar-v*`).

> For the upstream SlowBooks Pro changelog, see [`CHANGELOG.md`](CHANGELOG.md).  
> Download the latest Windows `.exe` installer and offline Training Manual from **[GitHub Releases](https://github.com/draats/SlowBooks-Pro-2026_ZAR-version/releases)**.

---

## [zar-v2.34.0-r1] — 2026-12-29

### Changed & Upstream Sync (`v2.33.6` → `v2.34.0`)
- **Upstream Sync (`v2.34.0`):** Merged upstream SlowBooks Pro **`v2.34.0`** cleanly into `za-localization` (Alembic merge migration `266426c1ca4f`), bringing in upstream's unified customer/supplier balance & cash-basis SQL views (`#1843`), cost categories on invoices & estimates (`#1206`), whole-quantity enforcement (`#1885`), LedgerSync statement & check-image support, improved date entry & report drill-down routing, and updated remote-access/accountant guides.
- **Adopted Upstream Versions of Our 3 Contributed Features:** Retired the ZAR-only duplicates in favor of the official upstream implementations merged into `v2.34.0`:
  1. **Draggable, Resizable & Maximizable Modals (`#1835`):** Switched cleanly to upstream's `app/static/js/dialog_frame.js` (mouse drag/edge resize, fill-window toggle, and keyboard arrow-key move/resize controls).
  2. **Excel (`.xlsx`), Tab (`.tsv`), & Semicolon (`;`) Import + `.xlsx` Templates (`#1860` / `#1880`):** Switched cleanly to upstream's `app/routes/csv.py` and UI links (strict header-delimiter detection, first-sheet values-only `.xlsx` reading via `openpyxl`, and `.xlsx` template downloads) while keeping South African decimal-comma amount parsing (`R 48,00`) and the **Bulk Import / Export** label.
  3. **Windows Desktop Right-Click Spellcheck & Edit Menu (`#1861` / `#1879`):** Switched cleanly to upstream's strict allow-listed `install_win_context_menu()` in `desktop_launcher.py` across main and secondary windows.
- **Cash-Basis View Compatibility (`app/db_definitions.py`):** Extended `sbp_cash_ledger` to project ZAR's `vat_code` and `is_capital_goods` columns on `transaction_lines` so cash-basis reporting and discount/payment workflows work seamlessly with upstream `#1843`.
- **All Other South African (ZAR) Customizations Preserved:** Retains all Tier 1–3 SA enhancements (SA Payroll PAYE/UIF/SDL, SARS VAT201/IRP6/Turnover Tax/DWT PDFs, Wear-and-Tear presets, Travel & Km Logbook + receipt uploads, Per-Line Discounts, Delivery Notes, Payment Receipts, Remittance Advice & SA Bank Batch EFT CSV, WhatsApp sharing, SnapScan/Yoco QR & Pay Now links, Stock Take & BOM/Recipe costing, SA terminology & cheque removal, forest-green A4 PDFs, Weekly/Daily Revenue cards, and ZAR release notifications with upstream US auto-update disabled).

---

## [zar-v2.33.6-r1] — 2026-12-26

### Added — Tier 1 (Sales Documents, WhatsApp & SARS PDFs)
- **Standalone Payment Receipt / Proof of Payment PDF:** One-click forest-green A4 **Receipt PDF** on recorded payments (`#/payments`), showing receipt number, date, customer, amount received, method/reference, settled invoices, and remaining balance.
- **Delivery Notes / Packing Slips PDF (No Prices):** One-click forest-green A4 **Delivery Note** from **Invoices**, **Quotes**, and **Proforma Invoices**, listing items and quantities without prices/totals, delivery address, optional courier/waybill reference, and a *Received in Good Order — Name / Signature / Date* sign-off block.
- **One-Click WhatsApp Sharing (`wa.me`):** **WhatsApp** share buttons on Invoices, Quotes, Proformas, and Payment Receipts (auto-formats SA `082…` → `+2782…`, pre-fills document summary, total, due date, EFT banking details, and payment link).
- **SARS & CIPC Compliance Calendar (Dashboard Widget):** Recurring South African statutory date tracker for **IRP6 Provisional Tax**, **VAT201** (when VAT-registered), **CIPC Annual Return & Beneficial Ownership**, and **28 Feb Year-End** checks.
- **Print-Ready Forest-Green A4 PDFs for SARS VAT201 & IRP6:** Branded A4 PDF exports for **SARS VAT201** and **IRP6 Provisional Tax** worksheets for archiving or sending to your accountant.

### Added — Tier 2 (Payments, Inventory & Suppliers)
- **SnapScan / Zapper Payment QR Code & PayFast / Yoco "Pay Now" Links:** Upload a merchant QR code and save an online payment link under **Settings**, printed directly in the banking box on **Invoice** and **Proforma** PDFs and appended to WhatsApp shares.
- **28 Feb Stock Take Sheet, Bulk Stock Take Adjustment & Stock Valuation PDF:** Printable **Stock Take Count Sheet PDF** (with *Counted By / Verified By* sign-off), one-screen **Bulk Stock Take** modal posting changed counts directly to Inventory Adjustments, and forest-green A4 **Stock Valuation & Gross Margin PDF** (SARS Section 22 closing stock).
- **Product Bundles / Recipe Costing (Bill of Materials):** **`Recipe / BOM`** button on Items to define raw material components per finished product, roll up unit cost automatically, and run one-click balanced production builds that deduct tracked components and add finished stock.
- **Customer Price Tiers & Default Customer Discount %:** Assign `Retail`, `Wholesale`, `Trade`, or `VIP` price tiers and a default discount `%` on Customer records so **new** Invoices, Quotes, and Proformas auto-populate discounts cleanly without overwriting existing documents.
- **Supplier Banking Details, Remittance Advice PDF & SA Bank Batch EFT CSV Export:** Store supplier EFT banking details, print one-click forest-green A4 **Remittance Advice PDFs** on bill payments, and export **Batch EFT CSV** files formatted for **FNB**, **Standard Bank**, **Absa**, **Nedbank**, and **Capitec**.

### Added — Tier 3 (SA Payroll, Fixed Assets & Company / Micro Tax)
- **South African Payroll (`#/sa-payroll`):** Built-in SA payroll runs with **2026/2027 SARS PAYE** brackets/rebates/Section 6A medical credits, **1% + 1% UIF** (capped at R177.12/mo), optional **1% SDL**, forest-green A4 **Payslip PDFs**, monthly **EMP201 PDF**, bi-annual **EMP501 CSV**, plus **SimplePay / Sage Payroll CSV Journal Import**.
- **SARS Fixed Asset Wear-and-Tear Presets:** 8 pre-loaded SA tax depreciation presets covering **Section 12E SBC** (100% manufacturing & 50%/30%/20% non-manufacturing) and **Section 11(e)** straight-line + `< R7,000` small items, plus a **SARS Tax Depreciation Schedule**.
- **Turnover Tax (Micro Business ≤ R1m) & Dividends Tax (20% DWT / DTR01) + Director's Loan Helper:** Expanded **IRP6** into a 4-way entity comparison adding **SARS Turnover Tax**, and added a **Dividends Tax (20% DWT / DTR01) & Director's Loan Account** report and PDF with SARS **Section 7C** debit-balance warnings.

### Changed & Security
- **Upstream Sync (`v2.33.1` → `v2.33.6`):** Merged upstream SlowBooks Pro **`v2.33.6`** cleanly into `za-localization` (Alembic merge migration `ba7aa1f63832`), bringing in `Attn:` document contacts, report fill-window mode, payment/bill/inventory fixes, and union payroll models while preserving every South African (ZAR) customization. Upstream US in-app auto-updating remains disabled on the ZAR fork so ZAR installs are never overwritten by the US binary.
- **Security Hardening:** Replaced inline JS string interpolations with XSS-safe `data-*` event handlers, enforced CSV formula-injection guards (`_SafeWriter`), and passed full `ruff` and security/wiring `pytest` audits.
- **Updated Interactive Training Manual (`docs/SlowBooks_Training_Manual.html`):** Documented all Tier 1–3 South African enhancements in plain English (100% generic for any SA small business).

---

## [zar-v2.33.0-r1] — 2026-12-20

### Added
- **Draggable & Resizable Pop-Up Modals:**
  - Drag any pop-up modal (e.g. **New Invoice**, **Quotes & Proformas**, **Bills**, **Travel Logbook**) by its title bar to reposition it and see underlying data.
  - Resize modals from the left, right, bottom, or bottom corners, or click the **`□`** maximize/restore button (or double-click the title bar) to expand wide line-item tables comfortably.
- **Travel & Km Logbook — Tollgate & Parking Receipt Uploads:**
  - Attach one or more receipt photos or PDFs (`image/*`, `.pdf`) directly inside the **Log / Edit Trip** modal or via the trip list's **`📷`** / **`Receipts`** button (works on both unposted and posted trips).
  - View receipts in an in-app thumbnail gallery with full-size lightbox preview, download, and delete.
  - Receipts are stored inside the encrypted company database (included automatically in local & Google Drive backups) and are automatically copied onto the generated **Expense** when you click **Post Travel Claim**.
  - Added a **`Receipts`** count column to the Travel Logbook CSV export.
- **South African (`en-ZA`) Spellcheck & Right-Click Spelling Suggestions (Windows Desktop):**
  - Configured the Windows WebView2 runtime to use the **`en-ZA`** dictionary (`<html lang="en-ZA">`, `spellcheck="true"`), reducing false red underlines on South African/British spellings.
  - Enabled a clean right-click context menu on editable text inputs/textareas so right-clicking a red-underlined word offers spelling corrections, **Add to dictionary**, and Cut/Copy/Paste without exposing browser navigation clutter.
- **Dashboard Cards — Weekly Revenue & Daily Revenue:**
  - Added **Weekly Revenue** (last 12 weeks, Mon–Sun) and **Daily Revenue** (last 14 days) bar-chart cards alongside Monthly Revenue, available via **Dashboard → Customize → `+ Add a card`**.

### Changed
- **Upstream Sync (`v2.33.0`):** Merged upstream SlowBooks Pro **`v2.33.0`** cleanly into `za-localization` (including Alembic merge migration `8e83c3cbbbe8`), bringing in all upstream improvements (contacts, billable job costs, simplified sidebar with `Bulk Import / Export` under `System`, attachments on payments, optional backup-at-close, etc.) while preserving every South African (ZAR) customization.
- **Updated Interactive Training Manual (`docs/SlowBooks_Training_Manual.html`):** Documented draggable/resizable pop-up modals, Travel Logbook tollgate & parking receipt uploads, South African (`en-ZA`) spellcheck & right-click suggestions, and Weekly/Daily Revenue dashboard cards.

---

## [zar-v2.32.4-r3] — 2026-12-18

### Added
- **Per-Line Product Discounts (Internal + Optional Customer PDF Visibility):**
  - Added a per-line **`Disc %`** field on **Invoices**, **Quotes**, and **Proforma Invoices** that automatically deducts from your system asking price while keeping accounting/GL, VAT, and A/R exact on net revenue.
  - Your screen always tracks the original asking price (`Asking: R64.00 (-10%)`) and total **Internal Discount Given**.
  - Added a **`Show product discounts on customer PDF`** checkbox (default off = clean net prices; tick to display a `Disc` column and green **Total Discount** row on the customer PDF).
  - Discounts and PDF visibility settings carry through automatically on **Quote → Proforma → Invoice** conversion and duplication.
- **Bulk Import / Export — Native Excel (`.xlsx`), Tab (`.tsv`), & Semicolon (`;`) Support:**
  - Added **Download Excel Template (`.xlsx`)** buttons for **Customers**, **Suppliers**, **Items / Products**, **Chart of Accounts**, and **Invoices** (forest-green formatted workbooks with `Province` and `Postal Code` headers so every column opens in its own cell on South African Excel).
  - Direct upload support for **`.xlsx`**, **tab-delimited (`.tsv`/`.txt`)**, **South African Excel semicolon (`;`)** (including `sep=;`), and standard comma (`,`) CSV files.
  - Automatic parsing of South African decimal commas in prices and costs (e.g. `R 48,00` and `R 1 250,50`).
  - Renamed the sidebar link and page from *CSV Import/Export* to **`Bulk Import / Export`**.
- **Automatic ZAR Release Update Notifications:**
  - Desktop installs now check this repository's GitHub Releases (`draats/SlowBooks-Pro-2026_ZAR-version`) instead of the US server.
  - Sidebar displays `v2.32.4 · ZAR r3`, and whenever a newer `zar-v*` release is published, users see a **`ZAR Update ... Download installer →`** banner with a direct `.exe` download button and safe in-place upgrade instructions.

### Changed
- **Removed Discontinued Paper Cheques in South African (ZA) Mode:**
  - Replaced all remaining cheque references with **`EFT / Payment Ref`** and **`Payment Reference`**.
  - Hidden *Print Check* / *Print Checks* buttons and removed *Cheque* from payment method dropdowns across Bills, Banking, Expenses, Payments, Sales Receipts, Deposits, and Tax (preserving historical records if opened).
- **Generic Interactive Training Manual (`docs/SlowBooks_Training_Manual.html`):**
  - Updated with Per-Line Discounts, Bulk Import / Export (`.xlsx`), Proof of Payment (`PAID` PDF stamp), Cheque Removal, and Automatic ZAR Update Notifications, and removed all single-business examples so it applies to any South African small business.
- **Upstream Sync:** Merged latest upstream SlowBooks Pro improvements cleanly into `za-localization`.

---

## [zar-v2.32.4-r2] — 2026-12-14

### Added
- **SARS Travel & Km Logbook (`#/travel-logbook`):**
  - Vehicle setup with SARS-compliant annual **1 March opening** and **28/29 February closing** odometer bookends (per-trip start/end odometer optional).
  - Trip logging with automatic **2026/2027 SARS prescribed rate (`R4.95/km`)** calculation.
  - Optional **Tolls / Parking (R)** pass-through field per trip (tax-free reimbursement on top of `R4.95/km` under SARS s8(1)(b)), with a **Yearly Tolls & Parking** KPI card (Posted vs Unposted).
  - One-click **Post Travel Claim** posting a balanced `0% VAT` Expense (with optional split **Tolls & Parking** expense line) to your Business Bank Account or Director's Loan Account.
  - Live **Prescribed Rate vs Actual Vehicle Costs × Business %** comparison box.
  - Forest-green A4 **SARS Travel Logbook PDF** (with Section 29 declaration), CSV export, and automatic inclusion (`07_SARS_Travel_Logbook.csv`) inside the **8-file SARS 5-Year Audit ZIP**.
- **2026/2027 SARS Entity Structure Tax Comparison (Reports → IRP6 Provisional Tax):**
  - Updated IRP6 brackets to **2026/2027 SARS** rates (`R99,000` SBC threshold, `R17,820` individual primary rebate).
  - Interactive **`(Pty) Ltd` (SBC) vs Standard `(Pty) Ltd` (27%) vs Sole Proprietor** tax comparison calculator pre-filled from live projected annual profit.

---

## [zar-v2.32.4] — 2026-12-13 (Initial ZAR Windows Installer Release)

### Core South African (ZAR) Localization
- **ZAR Currency & A4 Print Defaults:** South African Rand (`R` / `ZAR`) formatting across UI, charts, imports, and A4 PDFs (`en-ZA` dates), plus Company settings for `Province`, `Postal Code`, `Registration No. (CIPC)`, `Tax Ref No.`, and **EFT Banking Details**.
- **Quotes & Proforma Invoices:** Unified `QT-` / `PI-` workflow with one-click conversion (`Quote → Proforma → Invoice`) and automatic EFT banking details on Proforma PDFs.
- **Opt-In SARS 15% VAT Engine:** Non-VAT-registered by default (`INVOICE`, no VAT); opt-in 15% VAT with SARS Section 20/21 **TAX INVOICE** & **TAX CREDIT NOTE** PDFs, **VAT201** return report & CSV export, and end-to-end **Exclusive / Inclusive of VAT** line pricing toggle.
- **SA Financial Year & Statutory Compliance:** Default **March–February** tax year, one-click **SA IFRS Chart of Accounts** preset, **IRP6 Provisional Tax** helper, **SARS 5-Year Audit Export (ZIP)**, and US-only screens (US Payroll, 1099s, US Sales Tax) hidden in ZA mode.
- **SA Terminology Pack:** Swaps US terms to South African English (*Supplier*, *Supplier Credit*, *Credit Note*, EFT-first payment methods).
- **7 South African Bank CSV Import Presets:** Auto-detection for **FNB**, **Standard Bank**, **Absa**, **Nedbank**, **Capitec**, **Investec**, and **TymeBank**.
- **Forest-Green A4 PDFs:** Consistent `#1b4332` branding across Invoices, Sales Receipts, Quotes, Proforma Invoices, Credit Notes, Customer Statements, Purchase Orders, and Supplier Bills.
- **Windows Desktop Polish:** Whole-number quantity spinners (`step="1"`), custom forest-green icon (`assets/slowbooks-zar.ico`), native Windows receipt & PDF OCR support, automated Windows `.exe` installer CI, and an interactive offline Training Manual (`docs/SlowBooks_Training_Manual.html`).
