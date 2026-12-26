/**
 * SARS Travel & Km Logbook (South Africa ZAR Edition)
 *
 * Tracks vehicles (mandatory 1 March opening & 28 Feb closing odometer per tax year),
 * business trips (Date, From -> To, Purpose, Distance km, optional Start/End Odometer),
 * one-click GL posting of reimbursive travel claims (0% VAT) into SlowBooks Expenses,
 * SARS Prescribed Rate (R4.95/km) vs Actual Vehicle Cost comparison,
 * and SARS-compliant A4 PDF & CSV exports.
 */
const TravelLogbookPage = {
    _vehicles: [],
    _trips: [],
    _summary: null,
    _selectedVehicleId: '',
    _statusFilter: 'all',
    _selectedTripIds: new Set(),
    _pendingReceiptPreviews: {}, // pending_id -> objectURL for instant thumbnail preview

    _today() {
        const d = new Date();
        const pad = n => String(n).padStart(2, '0');
        return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
    },

    _defaultTaxYear() {
        const d = new Date();
        const startY = (d.getMonth() + 1) >= 3 ? d.getFullYear() : d.getFullYear() - 1;
        const endY = startY + 1;
        const febLast = (endY % 4 === 0 && (endY % 100 !== 0 || endY % 400 === 0)) ? 29 : 28;
        return {
            label: `${startY}/${endY}`,
            start: `${startY}-03-01`,
            end: `${endY}-02-${febLast}`,
        };
    },

    _exportQuery() {
        const params = new URLSearchParams();
        if (this._selectedVehicleId) params.set('vehicle_id', this._selectedVehicleId);
        const qs = params.toString();
        return qs ? `?${qs}` : '';
    },

    async _reload() {
        const html = await this.render();
        const host = document.getElementById('page-content');
        if (host) host.innerHTML = html;
    },

    async render() {
        const vehicles = await API.get('/travel-logbook/vehicles');
        this._vehicles = vehicles;

        // Default to the first active vehicle when available and none selected yet
        if (!this._selectedVehicleId && vehicles.length === 1) {
            this._selectedVehicleId = String(vehicles[0].id);
        } else if (
            this._selectedVehicleId
            && !vehicles.some(v => String(v.id) === String(this._selectedVehicleId))
        ) {
            this._selectedVehicleId = vehicles.length ? String(vehicles[0].id) : '';
        }

        const qs = new URLSearchParams();
        if (this._selectedVehicleId) qs.set('vehicle_id', this._selectedVehicleId);
        const summaryQs = qs.toString() ? `?${qs.toString()}` : '';

        if (this._statusFilter && this._statusFilter !== 'all') {
            qs.set('status', this._statusFilter);
        }
        const tripsQs = qs.toString() ? `?${qs.toString()}` : '';

        const [summary, trips] = await Promise.all([
            API.get(`/travel-logbook/summary${summaryQs}`),
            API.get(`/travel-logbook/trips${tripsQs}`),
        ]);
        this._summary = summary;
        this._trips = trips;

        // Keep only still-visible unposted selections
        const unpostedIds = new Set(trips.filter(t => !t.posted_transaction_id).map(t => t.id));
        this._selectedTripIds = new Set([...this._selectedTripIds].filter(id => unpostedIds.has(id)));

        const unpostedCount = summary.unposted_count || 0;
        const unpostedCombined = summary.unposted_combined_total !== undefined
            ? summary.unposted_combined_total
            : summary.unposted_claim_total;
        const postBtnLabel = unpostedCount > 0
            ? `Post Travel Claim (${formatCurrency(unpostedCombined)})`
            : 'Post Travel Claim';

        let html = `
            <div class="page-header" style="flex-wrap:wrap; gap:10px;">
                <div style="display:flex; align-items:center; gap:8px;">
                    <h2>Travel &amp; Km Logbook</h2>
                    ${typeof hint === 'function' ? hint('SARS-compliant business travel logbook. Record annual 1 March & 28 Feb odometer readings and log business trips to claim R4.95/km (2026/2027) or compare against actual vehicle costs.', 'Travel Logbook') : ''}
                </div>
                <div style="display:flex; flex-wrap:wrap; gap:8px; align-items:center;">
                    <button type="button" class="btn btn-primary" data-write onclick="TravelLogbookPage.showTripModal()">+ Log Trip</button>
                    <button type="button" class="btn btn-secondary" data-write ${unpostedCount === 0 ? 'disabled title="No unposted trips to claim"' : ''} onclick="TravelLogbookPage.showPostClaimModal()">${postBtnLabel}</button>
                    <button type="button" class="btn btn-secondary" onclick="TravelLogbookPage.showVehiclesModal()">Vehicles &amp; Odometer</button>
                    <a class="btn btn-secondary" href="/api/travel-logbook/export.pdf${this._exportQuery()}" target="_blank" rel="noopener">SARS PDF</a>
                    <a class="btn btn-secondary" href="/api/travel-logbook/export.csv${this._exportQuery()}">CSV</a>
                </div>
            </div>`;

        if (vehicles.length === 0) {
            html += `
                <div class="card" style="padding:24px; text-align:center; max-width:680px; margin:20px auto;">
                    <h3 style="margin-top:0;">Set Up Your First Vehicle (SARS Logbook)</h3>
                    <p style="color:var(--text-muted, #9ca3af); line-height:1.55;">
                        SARS requires your vehicle's <strong>1 March opening odometer</strong> and <strong>28 February closing odometer</strong> each tax year, plus a log of business trips (Date, From &rarr; To, Business Purpose, and Kilometres).<br>
                        For the <strong>2026/2027</strong> tax year, a <strong>(Pty) Ltd</strong> can reimburse personal vehicle business travel tax-free at <strong>R4.95/km</strong>.
                    </p>
                    <button type="button" class="btn btn-primary" data-write onclick="TravelLogbookPage.showVehicleForm()">+ Add Vehicle (R4.95/km)</button>
                </div>`;
            return html;
        }

        // Filter bar
        const vehicleOpts = [
            `<option value="">All Vehicles</option>`,
            ...vehicles.map(v => `<option value="${v.id}"${String(v.id) === String(this._selectedVehicleId) ? ' selected' : ''}>${escapeHtml(v.name)}${v.registration ? ` (${escapeHtml(v.registration)})` : ''} · ${escapeHtml(v.tax_year_label)}</option>`),
        ].join('');

        html += `
            <div style="display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-bottom:14px;">
                <label style="font-size:12px; color:var(--text-muted, #9ca3af);">Vehicle:
                    <select id="tl-vehicle-filter" onchange="TravelLogbookPage.onFilterChange()" style="margin-left:6px; width:auto; min-width:220px;">${vehicleOpts}</select>
                </label>
                <label style="font-size:12px; color:var(--text-muted, #9ca3af);">Trips:
                    <select id="tl-status-filter" onchange="TravelLogbookPage.onFilterChange()" style="margin-left:6px; width:auto;">
                        <option value="all"${this._statusFilter === 'all' ? ' selected' : ''}>All Trips</option>
                        <option value="unposted"${this._statusFilter === 'unposted' ? ' selected' : ''}>Unposted Only</option>
                        <option value="posted"${this._statusFilter === 'posted' ? ' selected' : ''}>Posted to Expenses</option>
                    </select>
                </label>
                <span style="margin-left:auto; font-size:12px; color:var(--text-muted, #9ca3af);">
                    Tax Year: <strong>${escapeHtml(summary.tax_year_label)}</strong> (${escapeHtml(summary.period_start)} to ${escapeHtml(summary.period_end)})
                </span>
            </div>`;

        // KPI Summary Cards
        const checks = summary.audit_checks || {};
        const missing = [];
        if (this._selectedVehicleId && !checks.has_opening_odometer) missing.push('1 Mar opening odometer');
        if (this._selectedVehicleId && !checks.has_closing_odometer) missing.push('28 Feb closing odometer');
        if (!checks.has_trips) missing.push('at least 1 trip');

        const auditOk = missing.length === 0;
        const auditText = auditOk ? 'SARS Ready' : `Needs: ${missing.join(', ')}`;
        const auditColor = auditOk ? '#2d6a4f' : '#d97706';

        html += `
            <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(210px, 1fr)); gap:12px; margin-bottom:16px;">
                <div class="card" style="padding:14px; border-top:3px solid #1b4332;">
                    <div style="font-size:11px; text-transform:uppercase; letter-spacing:0.05em; color:var(--text-muted, #9ca3af); font-weight:700;">Business Distance</div>
                    <div style="font-size:22px; font-weight:700; margin-top:4px;">${Number(summary.business_km || 0).toFixed(1)} km</div>
                    <div style="font-size:12px; color:var(--text-muted, #9ca3af); margin-top:2px;">
                        ${summary.trip_count} trip${summary.trip_count === 1 ? '' : 's'}${summary.business_pct !== null ? ` · <strong>${Number(summary.business_pct).toFixed(1)}%</strong> business use` : ''}
                    </div>
                </div>
                <div class="card" style="padding:14px; border-top:3px solid #2d6a4f;">
                    <div style="font-size:11px; text-transform:uppercase; letter-spacing:0.05em; color:var(--text-muted, #9ca3af); font-weight:700;">SARS Rate Claim (${formatCurrency(summary.rate_per_km)}/km)</div>
                    <div style="font-size:22px; font-weight:700; margin-top:4px;">${formatCurrency(summary.prescribed_claim_total)}</div>
                    <div style="font-size:12px; color:var(--text-muted, #9ca3af); margin-top:2px;">
                        Posted: ${formatCurrency(summary.posted_claim_total)} · Unposted: <strong>${formatCurrency(summary.unposted_claim_total)}</strong>
                    </div>
                </div>
                <div class="card" style="padding:14px; border-top:3px solid #52b788;">
                    <div style="font-size:11px; text-transform:uppercase; letter-spacing:0.05em; color:var(--text-muted, #9ca3af); font-weight:700;">Yearly Tolls &amp; Parking</div>
                    <div style="font-size:22px; font-weight:700; margin-top:4px;">${formatCurrency(summary.tolls_parking_total || 0)}</div>
                    <div style="font-size:12px; color:var(--text-muted, #9ca3af); margin-top:2px;">
                        Posted: ${formatCurrency(summary.posted_tolls_parking || 0)} · Unposted: <strong>${formatCurrency(summary.unposted_tolls_parking || 0)}</strong>
                    </div>
                </div>
                <div class="card" style="padding:14px; border-top:3px solid #40916c;">
                    <div style="font-size:11px; text-transform:uppercase; letter-spacing:0.05em; color:var(--text-muted, #9ca3af); font-weight:700;">Annual Odometer Bookends</div>
                    <div style="font-size:15px; font-weight:700; margin-top:6px;">
                        ${summary.opening_odometer !== null ? `${Number(summary.opening_odometer).toFixed(0)} km` : '<em>1 Mar not set</em>'}
                        &rarr;
                        ${summary.closing_odometer !== null ? `${Number(summary.closing_odometer).toFixed(0)} km` : '<em>28 Feb not set</em>'}
                    </div>
                    <div style="font-size:12px; color:var(--text-muted, #9ca3af); margin-top:4px;">
                        ${summary.total_annual_km !== null ? `Total: ${Number(summary.total_annual_km).toFixed(1)} km · Private: ${Number(summary.private_km).toFixed(1)} km` : 'Set in Vehicles & Odometer for Business %'}
                    </div>
                </div>
                <div class="card" style="padding:14px; border-top:3px solid ${auditColor};">
                    <div style="font-size:11px; text-transform:uppercase; letter-spacing:0.05em; color:var(--text-muted, #9ca3af); font-weight:700;">SARS Audit Readiness</div>
                    <div style="font-size:15px; font-weight:700; margin-top:6px; color:${auditColor};">${escapeHtml(auditText)}</div>
                    <div style="font-size:12px; color:var(--text-muted, #9ca3af); margin-top:4px;">
                        ${summary.ownership_type === 'personal' ? 'Personal car (reimbursive · 0% VAT)' : 'Company-owned vehicle (fringe benefit applies)'}
                    </div>
                </div>
            </div>`;

        // Method Comparison Box (Prescribed Rate vs Actual Vehicle Expenses)
        const actualExp = Number(summary.actual_vehicle_expenses || 0);
        const actualEst = summary.actual_deductible_estimate;
        const acctsNote = (summary.actual_vehicle_accounts || []).length
            ? `Matched accounts: ${summary.actual_vehicle_accounts.map(escapeHtml).join(', ')}`
            : 'No Motor/Fuel/Vehicle expense accounts found in ledger yet';

        html += `
            <div class="card" style="padding:12px 16px; margin-bottom:16px; display:flex; flex-wrap:wrap; gap:16px; align-items:center; justify-content:space-between;">
                <div style="flex:1; min-width:260px;">
                    <div style="font-size:12px; font-weight:700; margin-bottom:3px;">SARS Deduction Method Comparison</div>
                    <div style="font-size:12px; color:var(--text-muted, #9ca3af); line-height:1.45;">
                        <strong>Prescribed Rate (${formatCurrency(summary.rate_per_km)}/km):</strong> <strong>${formatCurrency(summary.prescribed_claim_total)}</strong>
                        &nbsp;|&nbsp;
                        <strong>Actual Vehicle Costs in Ledger:</strong> ${formatCurrency(actualExp)}${actualEst !== null ? ` &times; ${Number(summary.business_pct).toFixed(1)}% = <strong>${formatCurrency(actualEst)}</strong>` : ' <em>(enter 1 Mar &amp; 28 Feb odometer to compute Business %)</em>'}
                        <div style="font-size:11px; opacity:0.85; margin-top:2px;">
                            ${acctsNote}. For a <strong>(Pty) Ltd</strong> reimbursing a personal car, pay up to <strong>R4.95/km</strong> tax-free (0% VAT, no PAYE) and do not also claim personal petrol slips.
                        </div>
                    </div>
                </div>
                ${actualEst !== null ? `<span class="badge" style="background:#1b4332; color:#fff; padding:5px 10px; border-radius:999px; font-size:11px; white-space:nowrap;">Higher Method: ${summary.recommended_method === 'actual' ? 'Actual Cost %' : 'Prescribed Rate'}</span>` : ''}
            </div>`;

        // Trips table
        if (trips.length === 0) {
            html += `<div class="empty-state"><p>No business trips logged yet. Click <strong>+ Log Trip</strong> to record deliveries, stockist visits, supplier pickups, or market travel.</p></div>`;
        } else {
            const allUnpostedChecked = unpostedIds.size > 0 && [...unpostedIds].every(id => this._selectedTripIds.has(id));
            html += `
                <div class="table-container">
                    <table>
                        <thead>
                            <tr>
                                <th style="width:32px; text-align:center;">
                                    <input type="checkbox" title="Select all unposted trips" ${allUnpostedChecked ? 'checked' : ''} ${unpostedIds.size === 0 ? 'disabled' : ''} onchange="TravelLogbookPage.toggleSelectAll(this.checked)">
                                </th>
                                <th scope="col">Date</th>
                                <th scope="col">Vehicle</th>
                                <th scope="col">From &rarr; To</th>
                                <th scope="col">Business Purpose</th>
                                <th scope="col" class="amount">Odometer</th>
                                <th scope="col" class="amount">Km</th>
                                <th scope="col" class="amount">Km Claim</th>
                                <th scope="col" class="amount">Tolls/Park</th>
                                <th scope="col" class="amount">Total</th>
                                <th scope="col">Status</th>
                                <th scope="col"></th>
                            </tr>
                        </thead>
                        <tbody>`;
            for (const t of trips) {
                const isPosted = !!t.posted_transaction_id;
                const checked = this._selectedTripIds.has(t.id);
                const odoText = (t.start_odometer !== null && t.end_odometer !== null)
                    ? `${Number(t.start_odometer).toFixed(0)}–${Number(t.end_odometer).toFixed(0)}`
                    : '—';
                const statusHtml = isPosted
                    ? `<a href="#/expenses/${t.posted_transaction_id}" class="badge badge-paid" style="text-decoration:none;" title="View posted Expense #${t.posted_transaction_id}">Posted #${t.posted_transaction_id}</a>`
                    : `<span class="badge badge-draft">Unposted</span>`;

                html += `
                    <tr>
                        <td style="text-align:center;">
                            ${isPosted ? '' : `<input type="checkbox" ${checked ? 'checked' : ''} onchange="TravelLogbookPage.toggleTrip(${t.id}, this.checked)">`}
                        </td>
                        <td style="white-space:nowrap;">${formatDate(t.trip_date)}</td>
                        <td>${escapeHtml(t.vehicle_name)}</td>
                        <td>${escapeHtml(t.from_location)} &rarr; ${escapeHtml(t.to_location)}</td>
                        <td>
                            ${escapeHtml(t.purpose)}
                            ${t.customer_name ? `<div style="font-size:11px; color:var(--text-muted, #9ca3af);">Client: ${escapeHtml(t.customer_name)}</div>` : ''}
                        </td>
                        <td class="amount" style="white-space:nowrap;">${odoText}</td>
                        <td class="amount">${Number(t.distance_km).toFixed(1)}</td>
                        <td class="amount">${formatCurrency(t.claim_amount)}</td>
                        <td class="amount">
                            ${Number(t.tolls_parking_amount || 0) > 0 ? formatCurrency(t.tolls_parking_amount) : '—'}
                            ${Number(t.receipt_count || 0) > 0
                                ? `<button type="button" class="btn btn-sm" onclick="TravelLogbookPage.showReceiptsModal(${t.id})" title="View or upload tollgate &amp; parking receipt photos (${t.receipt_count})" style="margin-left:5px; padding:1px 6px; font-size:11px; background:rgba(45,106,79,0.18); border:1px solid rgba(45,106,79,0.45); color:inherit; border-radius:999px; cursor:pointer;">&#128247; ${t.receipt_count}</button>`
                                : ''}
                        </td>
                        <td class="amount"><strong>${formatCurrency(t.total_claim_amount !== undefined ? t.total_claim_amount : (Number(t.claim_amount || 0) + Number(t.tolls_parking_amount || 0)))}</strong></td>
                        <td>${statusHtml}</td>
                        <td class="actions">
                            <button type="button" class="btn btn-sm btn-secondary" onclick="TravelLogbookPage.showReceiptsModal(${t.id})" title="Attach or view tollgate &amp; parking receipt pictures">${Number(t.receipt_count || 0) > 0 ? `Receipts (${t.receipt_count})` : '+ Receipt'}</button>
                            ${isPosted ? '' : `
                                <button type="button" class="btn btn-sm btn-secondary" data-write onclick="TravelLogbookPage.showTripModal(${t.id})">Edit</button>
                                <button type="button" class="btn btn-sm btn-danger" data-destructive onclick="TravelLogbookPage.deleteTrip(${t.id})">Delete</button>
                            `}
                        </td>
                    </tr>`;
            }
            html += `</tbody></table></div>`;
        }

        return html;
    },

    async onFilterChange() {
        const vSel = document.getElementById('tl-vehicle-filter');
        const sSel = document.getElementById('tl-status-filter');
        if (vSel) this._selectedVehicleId = vSel.value;
        if (sSel) this._statusFilter = sSel.value;
        this._selectedTripIds.clear();
        await this._reload();
    },

    toggleTrip(id, checked) {
        if (checked) this._selectedTripIds.add(id);
        else this._selectedTripIds.delete(id);
    },

    toggleSelectAll(checked) {
        this._selectedTripIds.clear();
        if (checked) {
            for (const t of this._trips) {
                if (!t.posted_transaction_id) this._selectedTripIds.add(t.id);
            }
        }
        this._reload();
    },

    // -----------------------------------------------------------------------
    // Add / Edit Trip Modal
    // -----------------------------------------------------------------------

    async showTripModal(tripId = null) {
        if (!this._vehicles.length) {
            this.showVehicleForm();
            return;
        }
        const trip = tripId ? this._trips.find(t => t.id === tripId) : null;
        let customers = [];
        try { customers = await API.get('/customers?active_only=true'); } catch (e) { customers = []; }

        const defaultVehicleId = trip
            ? trip.vehicle_id
            : (this._selectedVehicleId ? Number(this._selectedVehicleId) : this._vehicles[0].id);
        const defaultVehicle = this._vehicles.find(v => v.id === defaultVehicleId) || this._vehicles[0];
        const defaultRate = trip ? trip.rate_per_km : (defaultVehicle ? defaultVehicle.rate_per_km : 4.95);

        const vehicleOpts = this._vehicles.map(v =>
            `<option value="${v.id}" data-rate="${v.rate_per_km}"${v.id === defaultVehicleId ? ' selected' : ''}>${escapeHtml(v.name)}${v.registration ? ` (${escapeHtml(v.registration)})` : ''}</option>`
        ).join('');
        const custOpts = [
            `<option value="">— None —</option>`,
            ...customers.map(c => `<option value="${c.id}"${trip && trip.customer_id === c.id ? ' selected' : ''}>${escapeHtml(c.name)}</option>`),
        ].join('');

        if (!trip) {
            this._clearPendingReceiptPreviews();
            if (typeof PendingFiles !== 'undefined') PendingFiles.reset();
        }
        let existingReceipts = [];
        if (trip) {
            try { existingReceipts = await API.get(`/attachments/travel_trip/${trip.id}`); } catch (e) { existingReceipts = []; }
        }

        openModal(trip ? 'Edit Business Trip' : 'Log Business Trip', `
            <form id="tl-trip-form" onsubmit="TravelLogbookPage.saveTrip(event, ${trip ? trip.id : 'null'})">
                <div style="display:grid; grid-template-columns:1fr 1fr; gap:10px;">
                    <div class="form-group">
                        <label>Date *</label>
                        <input type="date" name="trip_date" required value="${trip ? escapeHtml(trip.trip_date) : this._today()}">
                    </div>
                    <div class="form-group">
                        <label>Vehicle *</label>
                        <select name="vehicle_id" required onchange="TravelLogbookPage._syncTripRate(this)">${vehicleOpts}</select>
                    </div>
                </div>
                <div style="display:grid; grid-template-columns:1fr 1fr; gap:10px;">
                    <div class="form-group">
                        <label>From *</label>
                        <input type="text" name="from_location" required placeholder="e.g. Pretoria Office" value="${trip ? escapeHtml(trip.from_location) : ''}">
                    </div>
                    <div class="form-group">
                        <label>To (Destination) *</label>
                        <input type="text" name="to_location" required placeholder="e.g. Centurion / Client Office" value="${trip ? escapeHtml(trip.to_location) : ''}">
                    </div>
                </div>
                <div class="form-group">
                    <label>Business Purpose * <span style="font-weight:400; color:var(--text-muted,#9ca3af);">(required by SARS)</span></label>
                    <input type="text" name="purpose" required placeholder="e.g. Deliver client order, supplier pickup, client meeting" value="${trip ? escapeHtml(trip.purpose) : ''}">
                </div>
                <div class="form-group">
                    <label>Customer / Client (optional)</label>
                    <select name="customer_id">${custOpts}</select>
                </div>
                <div style="display:grid; grid-template-columns:1fr 1fr 1fr 1fr; gap:10px;">
                    <div class="form-group">
                        <label>Start Odo <span style="font-weight:400; font-size:11px;">(opt)</span></label>
                        <input type="number" step="0.1" min="0" name="start_odometer" placeholder="e.g. 45120" value="${trip && trip.start_odometer !== null ? trip.start_odometer : ''}" oninput="TravelLogbookPage._recalcTripPreview()">
                    </div>
                    <div class="form-group">
                        <label>End Odo <span style="font-weight:400; font-size:11px;">(opt)</span></label>
                        <input type="number" step="0.1" min="0" name="end_odometer" placeholder="e.g. 45158" value="${trip && trip.end_odometer !== null ? trip.end_odometer : ''}" oninput="TravelLogbookPage._recalcTripPreview()">
                    </div>
                    <div class="form-group">
                        <label>Distance (km) *</label>
                        <input type="number" step="0.1" min="0.1" name="distance_km" required placeholder="e.g. 38" value="${trip ? trip.distance_km : ''}" oninput="TravelLogbookPage._recalcTripPreview(true)">
                    </div>
                    <div class="form-group">
                        <label>Rate (R/km)</label>
                        <input type="number" step="0.01" min="0.01" name="rate_per_km" required value="${Number(defaultRate).toFixed(2)}" oninput="TravelLogbookPage._recalcTripPreview(true)">
                    </div>
                </div>
                <div style="display:grid; grid-template-columns:1fr 1.6fr; gap:10px;">
                    <div class="form-group">
                        <label>Tolls / Parking (R) <span style="font-weight:400; font-size:11px;">(opt)</span></label>
                        <input type="number" step="0.01" min="0" name="tolls_parking_amount" placeholder="0.00" value="${trip && Number(trip.tolls_parking_amount || 0) > 0 ? Number(trip.tolls_parking_amount).toFixed(2) : ''}" oninput="TravelLogbookPage._recalcTripPreview(true)">
                    </div>
                    <div class="form-group">
                        <label>Notes (optional)</label>
                        <input type="text" name="notes" placeholder="e.g. N1 toll slip + mall parking" value="${trip ? escapeHtml(trip.notes || '') : ''}">
                    </div>
                </div>
                <div class="form-group" style="margin-top:4px; padding:10px 12px; border:1px dashed var(--border-color, #475569); border-radius:6px;">
                    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:6px;">
                        <label style="margin:0; font-size:12px;">Tollgate &amp; Parking Receipt Photos / PDF <span style="font-weight:400; color:var(--text-muted,#9ca3af);">(proof for SARS)</span></label>
                        <label class="btn btn-sm btn-secondary" style="margin:0; cursor:pointer;">
                            &#128247; Upload Picture / PDF
                            <input type="file" id="tl-trip-receipt-input" accept="image/*,.pdf" multiple style="display:none;" onchange="TravelLogbookPage.uploadTripReceipts(this, ${trip ? trip.id : 'null'}, 'tl-trip-receipts-list')">
                        </label>
                    </div>
                    <div id="tl-trip-receipts-list" style="display:flex; flex-wrap:wrap; gap:8px; font-size:11.5px;">
                        ${trip ? this._renderSavedReceiptsHtml(existingReceipts, trip.id, 'tl-trip-receipts-list') : this._renderPendingReceiptsHtml()}
                    </div>
                </div>
                <div id="tl-claim-preview" style="padding:8px 12px; border-radius:6px; background:rgba(45,106,79,0.12); border:1px solid rgba(45,106,79,0.35); font-size:13px; margin-bottom:12px;">
                    Estimated SARS Claim: <strong>${trip ? formatCurrency(trip.total_claim_amount !== undefined ? trip.total_claim_amount : trip.claim_amount) : formatCurrency(0)}</strong>${trip && Number(trip.tolls_parking_amount || 0) > 0 ? ` (${formatCurrency(trip.claim_amount)} km + ${formatCurrency(trip.tolls_parking_amount)} tolls/parking)` : ''}
                </div>
                <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:12px;">
                    <button type="button" class="btn btn-secondary" onclick="closeModal()">Cancel</button>
                    <button type="submit" class="btn btn-primary">${trip ? 'Save Changes' : 'Save Trip'}</button>
                </div>
            </form>
        `);
    },

    _syncTripRate(sel) {
        const opt = sel.options[sel.selectedIndex];
        const rate = opt && opt.dataset.rate;
        const form = document.getElementById('tl-trip-form');
        if (rate && form && form.rate_per_km) {
            form.rate_per_km.value = Number(rate).toFixed(2);
            this._recalcTripPreview(true);
        }
    },

    _recalcTripPreview(manualDistance = false) {
        const form = document.getElementById('tl-trip-form');
        if (!form) return;
        const start = parseFloat(form.start_odometer.value);
        const end = parseFloat(form.end_odometer.value);
        if (!manualDistance && !Number.isNaN(start) && !Number.isNaN(end) && end > start) {
            form.distance_km.value = (end - start).toFixed(1);
        }
        const dist = parseFloat(form.distance_km.value) || 0;
        const rate = parseFloat(form.rate_per_km.value) || 0;
        const tolls = Math.max(0, parseFloat(form.tolls_parking_amount && form.tolls_parking_amount.value) || 0);
        const kmClaim = Math.max(0, dist * rate);
        const total = kmClaim + tolls;
        const box = document.getElementById('tl-claim-preview');
        if (box) {
            box.innerHTML = tolls > 0
                ? `Estimated SARS Claim: <strong>${formatCurrency(total)}</strong> (${dist.toFixed(1)} km &times; ${formatCurrency(rate)}/km = ${formatCurrency(kmClaim)} + ${formatCurrency(tolls)} tolls/parking)`
                : `Estimated SARS Claim: <strong>${formatCurrency(kmClaim)}</strong> (${dist.toFixed(1)} km &times; ${formatCurrency(rate)}/km)`;
        }
    },

    async saveTrip(e, tripId) {
        e.preventDefault();
        const f = e.target;
        const payload = {
            vehicle_id: Number(f.vehicle_id.value),
            trip_date: f.trip_date.value,
            from_location: f.from_location.value.trim(),
            to_location: f.to_location.value.trim(),
            purpose: f.purpose.value.trim(),
            customer_id: f.customer_id.value ? Number(f.customer_id.value) : null,
            start_odometer: f.start_odometer.value !== '' ? Number(f.start_odometer.value) : null,
            end_odometer: f.end_odometer.value !== '' ? Number(f.end_odometer.value) : null,
            distance_km: f.distance_km.value !== '' ? Number(f.distance_km.value) : null,
            rate_per_km: Number(f.rate_per_km.value),
            tolls_parking_amount: f.tolls_parking_amount && f.tolls_parking_amount.value !== '' ? Number(f.tolls_parking_amount.value) : 0,
            notes: f.notes.value.trim() || null,
        };
        try {
            if (tripId) {
                await API.put(`/travel-logbook/trips/${tripId}`, payload);
                toast('Trip updated');
            } else {
                const pendingIds = typeof PendingFiles !== 'undefined' ? PendingFiles.ids() : [];
                if (pendingIds.length) payload.pending_attachments = pendingIds;
                await API.post('/travel-logbook/trips', payload);
                if (typeof PendingFiles !== 'undefined') PendingFiles.saved();
                this._clearPendingReceiptPreviews();
                toast('Business trip logged');
            }
            closeModal();
            await this._reload();
        } catch (err) {
            toast(err.message || 'Could not save trip', 'error');
        }
    },

    async deleteTrip(tripId) {
        if (!confirm('Delete this unposted business trip?')) return;
        try {
            await API.delete(`/travel-logbook/trips/${tripId}`);
            this._selectedTripIds.delete(tripId);
            toast('Trip deleted');
            await this._reload();
        } catch (err) {
            toast(err.message || 'Could not delete trip', 'error');
        }
    },

    // -----------------------------------------------------------------------
    // Post Reimbursive Travel Claim to Books (Creates Balanced Expense)
    // -----------------------------------------------------------------------

    async showPostClaimModal() {
        const unposted = this._trips.filter(t => !t.posted_transaction_id);
        if (unposted.length === 0) {
            toast('No unposted trips to claim', 'error');
            return;
        }
        const chosen = this._selectedTripIds.size > 0
            ? unposted.filter(t => this._selectedTripIds.has(t.id))
            : unposted;
        const totalKm = chosen.reduce((s, t) => s + Number(t.distance_km || 0), 0);
        const totalKmClaim = chosen.reduce((s, t) => s + Number(t.claim_amount || 0), 0);
        const totalTolls = chosen.reduce((s, t) => s + Number(t.tolls_parking_amount || 0), 0);
        const totalAmt = totalKmClaim + totalTolls;

        const accounts = await API.get('/accounts');
        const active = accounts.filter(a => a.is_active !== false);
        const expAccts = active.filter(a => a.account_type === 'expense');
        const creditAccts = active.filter(a => ['asset', 'liability', 'equity'].includes(a.account_type));

        const defaultExp = expAccts.find(a => /motor|vehicle|travel|fuel|petrol/i.test(a.name || '')) || expAccts[0];
        const defaultTollsExp = expAccts.find(a => /toll|parking/i.test(a.name || '')) || null;
        const defaultCredit = creditAccts.find(a => a.bank_kind || /current|cheque|checking|bank/i.test(a.name || ''))
            || creditAccts.find(a => /director|shareholder|loan/i.test(a.name || ''))
            || creditAccts[0];

        const expOpts = expAccts.map(a =>
            `<option value="${a.id}"${defaultExp && a.id === defaultExp.id ? ' selected' : ''}>${escapeHtml(a.account_number ? `${a.account_number} — ${a.name}` : a.name)}</option>`
        ).join('');
        const tollsExpOpts = [
            `<option value=""${!defaultTollsExp ? ' selected' : ''}>Same as Travel Expense Account</option>`,
            ...expAccts.map(a =>
                `<option value="${a.id}"${defaultTollsExp && a.id === defaultTollsExp.id ? ' selected' : ''}>${escapeHtml(a.account_number ? `${a.account_number} — ${a.name}` : a.name)}</option>`
            ),
        ].join('');
        const creditOpts = creditAccts.map(a =>
            `<option value="${a.id}"${defaultCredit && a.id === defaultCredit.id ? ' selected' : ''}>${escapeHtml(a.account_number ? `${a.account_number} — ${a.name}` : a.name)} (${escapeHtml(a.account_type)})</option>`
        ).join('');

        const tripIdsJson = JSON.stringify(chosen.map(t => t.id));
        const breakdownText = totalTolls > 0
            ? `(${totalKm.toFixed(1)} km = ${formatCurrency(totalKmClaim)} + ${formatCurrency(totalTolls)} tolls/parking)`
            : `(${totalKm.toFixed(1)} km)`;
        openModal('Post Reimbursive Travel Claim to Books', `
            <form id="tl-post-form" onsubmit="TravelLogbookPage.submitPostClaim(event)">
                <input type="hidden" name="trip_ids" value="${escapeHtml(tripIdsJson)}">
                <div style="padding:10px 12px; border-radius:6px; background:rgba(45,106,79,0.12); border:1px solid rgba(45,106,79,0.35); margin-bottom:12px; font-size:13px;">
                    Posting <strong>${chosen.length} business trip${chosen.length === 1 ? '' : 's'}</strong>
                    ${breakdownText} &rarr; <strong>${formatCurrency(totalAmt)}</strong><br>
                    <span style="font-size:11.5px; color:var(--text-muted,#9ca3af);">
                        Posted as a balanced Expense (<strong>0% VAT</strong> — SARS reimbursive travel &amp; toll/parking pass-throughs are out of scope for VAT).
                    </span>
                </div>
                <div style="display:grid; grid-template-columns:1fr 1fr; gap:10px;">
                    <div class="form-group">
                        <label>Expense Date *</label>
                        <input type="date" name="expense_date" required value="${this._today()}">
                    </div>
                    <div class="form-group">
                        <label>Reference</label>
                        <input type="text" name="reference" placeholder="e.g. KM-DEC2026" value="KM-${this._today().replace(/-/g, '')}">
                    </div>
                </div>
                <div class="form-group">
                    <label>Payee / Driver *</label>
                    <input type="text" name="payee" required value="Director Travel Reimbursement">
                </div>
                <div class="form-group">
                    <label>Debit Travel Expense Account *</label>
                    <select name="expense_account_id" required>${expOpts}</select>
                </div>
                ${totalTolls > 0 ? `
                <div class="form-group">
                    <label>Debit Tolls &amp; Parking Expense Account <span style="font-weight:400; font-size:11px; color:var(--text-muted,#9ca3af);">(optional — split onto its own P&amp;L line)</span></label>
                    <select name="tolls_expense_account_id">${tollsExpOpts}</select>
                </div>` : ''}
                <div class="form-group">
                    <label>Credit Account (Bank EFT now, or Director/Shareholder Loan to pay later) *</label>
                    <select name="paid_from_account_id" required>${creditOpts}</select>
                </div>
                <div class="form-group">
                    <label>Notes (optional)</label>
                    <input type="text" name="notes" placeholder="e.g. Monthly delivery km reimbursement">
                </div>
                <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:12px;">
                    <button type="button" class="btn btn-secondary" onclick="closeModal()">Cancel</button>
                    <button type="submit" class="btn btn-primary">Post Expense (${formatCurrency(totalAmt)})</button>
                </div>
            </form>
        `);
    },

    async submitPostClaim(e) {
        e.preventDefault();
        const f = e.target;
        const payload = {
            trip_ids: JSON.parse(f.trip_ids.value),
            expense_date: f.expense_date.value,
            expense_account_id: Number(f.expense_account_id.value),
            tolls_expense_account_id: (f.tolls_expense_account_id && f.tolls_expense_account_id.value) ? Number(f.tolls_expense_account_id.value) : null,
            paid_from_account_id: Number(f.paid_from_account_id.value),
            payee: f.payee.value.trim(),
            reference: f.reference.value.trim() || null,
            notes: f.notes.value.trim() || null,
        };
        try {
            const res = await API.post('/travel-logbook/post-claim', payload);
            this._selectedTripIds.clear();
            closeModal();
            toast(`Posted ${formatCurrency(res.total_claim)} (${res.total_km} km) as Expense #${res.transaction_id}`);
            await this._reload();
        } catch (err) {
            toast(err.message || 'Could not post travel claim', 'error');
        }
    },

    // -----------------------------------------------------------------------
    // Vehicles & Annual Odometer Modal
    // -----------------------------------------------------------------------

    showVehiclesModal() {
        const rows = this._vehicles.map(v => `
            <tr>
                <td><strong>${escapeHtml(v.name)}</strong>${v.registration ? `<div style="font-size:11px; color:var(--text-muted,#9ca3af);">${escapeHtml(v.registration)}</div>` : ''}</td>
                <td>${escapeHtml(v.tax_year_label)}</td>
                <td>${v.ownership_type === 'personal' ? 'Personal (Reimbursive)' : 'Company-Owned'}</td>
                <td class="amount">${formatCurrency(v.rate_per_km)}/km</td>
                <td class="amount">${v.opening_odometer !== null ? Number(v.opening_odometer).toFixed(0) : '—'} &rarr; ${v.closing_odometer !== null ? Number(v.closing_odometer).toFixed(0) : '—'}</td>
                <td class="actions">
                    <button type="button" class="btn btn-sm btn-secondary" data-write onclick="TravelLogbookPage.showVehicleForm(${v.id})">Edit</button>
                    <button type="button" class="btn btn-sm btn-danger" data-destructive onclick="TravelLogbookPage.deleteVehicle(${v.id})">Delete</button>
                </td>
            </tr>
        `).join('');

        openModal('Vehicles & Annual Odometer Bookends', `
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                <span style="font-size:12px; color:var(--text-muted,#9ca3af);">SARS requires your 1 March opening and 28 Feb closing odometer readings per tax year.</span>
                <button type="button" class="btn btn-sm btn-primary" data-write onclick="TravelLogbookPage.showVehicleForm()">+ Add Vehicle</button>
            </div>
            ${this._vehicles.length ? `
                <div class="table-container">
                    <table>
                        <thead><tr><th>Vehicle</th><th>Tax Year</th><th>Ownership</th><th class="amount">Rate</th><th class="amount">Odometer (1 Mar &rarr; 28 Feb)</th><th></th></tr></thead>
                        <tbody>${rows}</tbody>
                    </table>
                </div>
            ` : '<p>No vehicles added yet.</p>'}
            <div style="display:flex; justify-content:flex-end; margin-top:14px;">
                <button type="button" class="btn btn-secondary" onclick="closeModal()">Close</button>
            </div>
        `);
    },

    showVehicleForm(vehicleId = null) {
        const v = vehicleId ? this._vehicles.find(x => x.id === vehicleId) : null;
        const fy = this._defaultTaxYear();

        openModal(v ? 'Edit Vehicle & Odometer' : 'Add Vehicle', `
            <form id="tl-vehicle-form" onsubmit="TravelLogbookPage.saveVehicle(event, ${v ? v.id : 'null'})">
                <div style="display:grid; grid-template-columns:1.4fr 1fr; gap:10px;">
                    <div class="form-group">
                        <label>Vehicle Name *</label>
                        <input type="text" name="name" required placeholder="e.g. Toyota Corolla Cross" value="${v ? escapeHtml(v.name) : ''}">
                    </div>
                    <div class="form-group">
                        <label>Registration Plate</label>
                        <input type="text" name="registration" placeholder="e.g. AB 12 CD GP" value="${v ? escapeHtml(v.registration || '') : ''}">
                    </div>
                </div>
                <div style="display:grid; grid-template-columns:1fr 1fr; gap:10px;">
                    <div class="form-group">
                        <label>Ownership *</label>
                        <select name="ownership_type">
                            <option value="personal"${!v || v.ownership_type === 'personal' ? ' selected' : ''}>Personal Vehicle (Reimbursed by Pty Ltd / Sole Prop)</option>
                            <option value="company"${v && v.ownership_type === 'company' ? ' selected' : ''}>Company-Owned Vehicle</option>
                        </select>
                    </div>
                    <div class="form-group">
                        <label>SARS Rate (R/km) *</label>
                        <input type="number" step="0.01" min="0.01" name="rate_per_km" required value="${v ? Number(v.rate_per_km).toFixed(2) : '4.95'}">
                    </div>
                </div>
                <div style="display:grid; grid-template-columns:1fr 1fr 1fr; gap:10px;">
                    <div class="form-group">
                        <label>Tax Year Label</label>
                        <input type="text" name="tax_year_label" value="${v ? escapeHtml(v.tax_year_label) : fy.label}">
                    </div>
                    <div class="form-group">
                        <label>Tax Year Start (1 Mar)</label>
                        <input type="date" name="tax_year_start" required value="${v ? escapeHtml(v.tax_year_start) : fy.start}">
                    </div>
                    <div class="form-group">
                        <label>Tax Year End (28 Feb)</label>
                        <input type="date" name="tax_year_end" required value="${v ? escapeHtml(v.tax_year_end) : fy.end}">
                    </div>
                </div>
                <div style="display:grid; grid-template-columns:1fr 1fr; gap:10px;">
                    <div class="form-group">
                        <label>Opening Odometer (1 March, km)</label>
                        <input type="number" step="0.1" min="0" name="opening_odometer" placeholder="e.g. 42500" value="${v && v.opening_odometer !== null ? v.opening_odometer : ''}">
                    </div>
                    <div class="form-group">
                        <label>Closing Odometer (28 Feb, km)</label>
                        <input type="number" step="0.1" min="0" name="closing_odometer" placeholder="Enter at tax year-end" value="${v && v.closing_odometer !== null ? v.closing_odometer : ''}">
                    </div>
                </div>
                <div class="form-group">
                    <label>Notes</label>
                    <input type="text" name="notes" placeholder="Optional vehicle notes" value="${v ? escapeHtml(v.notes || '') : ''}">
                </div>
                <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:12px;">
                    <button type="button" class="btn btn-secondary" onclick="closeModal()">Cancel</button>
                    <button type="submit" class="btn btn-primary">${v ? 'Save Vehicle' : 'Add Vehicle'}</button>
                </div>
            </form>
        `);
    },

    async saveVehicle(e, vehicleId) {
        e.preventDefault();
        const f = e.target;
        const payload = {
            name: f.name.value.trim(),
            registration: f.registration.value.trim() || null,
            ownership_type: f.ownership_type.value,
            tax_year_label: f.tax_year_label.value.trim() || null,
            tax_year_start: f.tax_year_start.value,
            tax_year_end: f.tax_year_end.value,
            opening_odometer: f.opening_odometer.value !== '' ? Number(f.opening_odometer.value) : null,
            closing_odometer: f.closing_odometer.value !== '' ? Number(f.closing_odometer.value) : null,
            rate_per_km: Number(f.rate_per_km.value),
            notes: f.notes.value.trim() || null,
        };
        try {
            if (vehicleId) {
                await API.put(`/travel-logbook/vehicles/${vehicleId}`, payload);
                toast('Vehicle updated');
            } else {
                const created = await API.post('/travel-logbook/vehicles', payload);
                this._selectedVehicleId = String(created.id);
                toast('Vehicle added');
            }
            closeModal();
            await this._reload();
        } catch (err) {
            toast(err.message || 'Could not save vehicle', 'error');
        }
    },

    async deleteVehicle(vehicleId) {
        if (!confirm('Delete this vehicle and any unposted trips?')) return;
        try {
            await API.delete(`/travel-logbook/vehicles/${vehicleId}`);
            if (String(this._selectedVehicleId) === String(vehicleId)) {
                this._selectedVehicleId = '';
            }
            closeModal();
            toast('Vehicle deleted');
            await this._reload();
        } catch (err) {
            toast(err.message || 'Could not delete vehicle', 'error');
        }
    },

    // -----------------------------------------------------------------------
    // Tollgate & Parking Receipt Pictures (Upload, Thumbnail Gallery, Preview)
    // -----------------------------------------------------------------------

    _isImageMime(mime, filename) {
        if (mime && /^image\//i.test(mime)) return true;
        return /\.(png|jpe?g|gif|webp)$/i.test(filename || '');
    },

    _clearPendingReceiptPreviews() {
        for (const url of Object.values(this._pendingReceiptPreviews || {})) {
            try { URL.revokeObjectURL(url); } catch (e) {}
        }
        this._pendingReceiptPreviews = {};
    },

    _renderPendingReceiptsHtml() {
        const files = (typeof PendingFiles !== 'undefined' && PendingFiles._files) ? PendingFiles._files : [];
        if (!files.length) {
            return '<span style="color:var(--text-muted, #9ca3af);">No receipt photos attached yet. You can attach toll slips or parking tickets now, or later from the logbook table.</span>';
        }
        return files.map(f => {
            const isImg = this._isImageMime(f.mime_type, f.filename);
            const previewUrl = this._pendingReceiptPreviews[f.id] || '';
            const safeName = escapeHtml(f.filename);
            const safeId = escapeHtml(f.id);
            return `
                <div style="display:flex; flex-direction:column; align-items:center; width:108px; padding:6px; border:1px solid var(--border-color, #475569); border-radius:6px; background:rgba(255,255,255,0.03); position:relative;">
                    <button type="button" title="Remove receipt" data-pending-id="${safeId}" onclick="TravelLogbookPage.removePendingReceipt(this.dataset.pendingId)" style="position:absolute; top:2px; right:2px; width:18px; height:18px; border:none; border-radius:50%; background:rgba(220,38,38,0.85); color:#fff; font-size:11px; line-height:1; cursor:pointer;">&times;</button>
                    ${isImg && previewUrl
                        ? `<img src="${escapeHtml(previewUrl)}" alt="${safeName}" data-receipt-url="${escapeHtml(previewUrl)}" data-receipt-name="${safeName}" onclick="TravelLogbookPage.openReceiptLightboxFromEl(this)" style="width:92px; height:68px; object-fit:cover; border-radius:4px; cursor:zoom-in; margin-bottom:4px;">`
                        : `<div style="width:92px; height:68px; display:flex; align-items:center; justify-content:center; border-radius:4px; background:rgba(45,106,79,0.16); font-size:20px; margin-bottom:4px;">&#128196;</div>`}
                    <div title="${safeName}" style="width:100%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:10.5px; text-align:center;">${safeName}</div>
                    ${f.file_size != null ? `<div style="font-size:10px; color:var(--text-muted,#9ca3af);">${formatFileSize(f.file_size)}</div>` : ''}
                </div>`;
        }).join('');
    },

    _renderSavedReceiptsHtml(attachments, tripId, containerId) {
        if (!attachments || !attachments.length) {
            return '<span style="color:var(--text-muted, #9ca3af);">No receipt photos attached yet.</span>';
        }
        return attachments.map(a => {
            const isImg = this._isImageMime(a.mime_type, a.filename);
            const url = `/api/attachments/download/${a.id}`;
            const safeName = escapeHtml(a.filename);
            const safeContainer = escapeHtml(containerId);
            return `
                <div style="display:flex; flex-direction:column; align-items:center; width:126px; padding:6px; border:1px solid var(--border-color, #475569); border-radius:6px; background:rgba(255,255,255,0.03); position:relative;">
                    <button type="button" data-destructive title="Delete receipt" onclick="TravelLogbookPage.deleteTripReceipt(${a.id}, ${tripId}, '${safeContainer}')" style="position:absolute; top:3px; right:3px; width:19px; height:19px; border:none; border-radius:50%; background:rgba(220,38,38,0.85); color:#fff; font-size:12px; line-height:1; cursor:pointer;">&times;</button>
                    ${isImg && !a.missing
                        ? `<img src="${url}" alt="${safeName}" data-receipt-url="${escapeHtml(url)}" data-receipt-name="${safeName}" onclick="TravelLogbookPage.openReceiptLightboxFromEl(this)" style="width:110px; height:82px; object-fit:cover; border-radius:4px; cursor:zoom-in; margin-bottom:5px;">`
                        : `<div style="width:110px; height:82px; display:flex; align-items:center; justify-content:center; border-radius:4px; background:rgba(45,106,79,0.16); font-size:24px; margin-bottom:5px;">&#128196;</div>`}
                    <div title="${safeName}" style="width:100%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:11px; text-align:center;">${safeName}</div>
                    <div style="display:flex; gap:6px; align-items:center; margin-top:3px; font-size:10.5px;">
                        ${a.file_size != null ? `<span style="color:var(--text-muted,#9ca3af);">${formatFileSize(a.file_size)}</span>` : ''}
                        ${!a.missing ? `<a href="${url}" target="_blank" rel="noopener" style="text-decoration:underline;">Download</a>` : ''}
                    </div>
                </div>`;
        }).join('');
    },

    async uploadTripReceipts(inputEl, tripId, containerId) {
        const files = inputEl && inputEl.files ? Array.from(inputEl.files) : [];
        if (!files.length) return;
        let uploaded = 0;
        for (const file of files) {
            const fd = new FormData();
            fd.append('file', file);
            try {
                const endpoint = tripId
                    ? `/api/attachments/travel_trip/${tripId}`
                    : '/api/attachments/pending';
                const resp = await fetch(endpoint, { method: 'POST', body: fd });
                if (!resp.ok) throw new Error(await API.responseError(resp, 'Receipt upload failed'));
                const data = await resp.json();
                if (!tripId && typeof PendingFiles !== 'undefined') {
                    PendingFiles._files.push(data);
                    if (this._isImageMime(file.type, file.name)) {
                        this._pendingReceiptPreviews[data.id] = URL.createObjectURL(file);
                    }
                }
                uploaded += 1;
            } catch (err) {
                toast(err.message || `Could not upload ${file.name}`, 'error');
            }
        }
        inputEl.value = '';
        if (uploaded > 0) {
            toast(uploaded === 1 ? 'Receipt photo uploaded' : `${uploaded} receipt photos uploaded`);
        }
        const box = document.getElementById(containerId);
        if (tripId) {
            try {
                const list = await API.get(`/attachments/travel_trip/${tripId}`);
                if (box) box.innerHTML = this._renderSavedReceiptsHtml(list, tripId, containerId);
            } catch (e) {}
            await this._reload();
        } else if (box) {
            box.innerHTML = this._renderPendingReceiptsHtml();
        }
    },

    async removePendingReceipt(pendingId) {
        if (this._pendingReceiptPreviews[pendingId]) {
            try { URL.revokeObjectURL(this._pendingReceiptPreviews[pendingId]); } catch (e) {}
            delete this._pendingReceiptPreviews[pendingId];
        }
        if (typeof PendingFiles !== 'undefined') {
            await PendingFiles.remove(pendingId);
        }
        const box = document.getElementById('tl-trip-receipts-list');
        if (box) box.innerHTML = this._renderPendingReceiptsHtml();
    },

    async deleteTripReceipt(attachmentId, tripId, containerId) {
        if (!confirm('Delete this receipt picture?')) return;
        try {
            await API.del(`/attachments/${attachmentId}`);
            toast('Receipt deleted');
            const box = document.getElementById(containerId);
            if (box) {
                const list = await API.get(`/attachments/travel_trip/${tripId}`);
                box.innerHTML = this._renderSavedReceiptsHtml(list, tripId, containerId);
            }
            await this._reload();
        } catch (err) {
            toast(err.message || 'Could not delete receipt', 'error');
        }
    },

    async showReceiptsModal(tripId) {
        const trip = this._trips.find(t => t.id === tripId);
        if (!trip) return;
        let attachments = [];
        try {
            attachments = await API.get(`/attachments/travel_trip/${tripId}`);
        } catch (e) {
            attachments = [];
        }
        const tollsText = Number(trip.tolls_parking_amount || 0) > 0
            ? ` · Tolls/Parking: <strong>${formatCurrency(trip.tolls_parking_amount)}</strong>`
            : '';
        openModal('Tollgate & Parking Receipts', `
            <div style="padding:10px 12px; border-radius:6px; background:rgba(45,106,79,0.12); border:1px solid rgba(45,106,79,0.35); margin-bottom:12px; font-size:12.5px;">
                <strong>${formatDate(trip.trip_date)}</strong> · ${escapeHtml(trip.from_location)} &rarr; ${escapeHtml(trip.to_location)}${tollsText}<br>
                <span style="font-size:11.5px; color:var(--text-muted,#9ca3af);">
                    ${escapeHtml(trip.purpose)} — Receipts are saved securely inside your encrypted company file and included in your backups.
                </span>
            </div>
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                <span style="font-size:12px; color:var(--text-muted,#9ca3af);">Click any photo to view full size. Accepts JPG, PNG, WebP, GIF, or PDF.</span>
                <label class="btn btn-sm btn-primary" data-write style="margin:0; cursor:pointer;">
                    &#128247; + Upload Receipt Photo / PDF
                    <input type="file" accept="image/*,.pdf" multiple style="display:none;" onchange="TravelLogbookPage.uploadTripReceipts(this, ${trip.id}, 'tl-modal-receipts-list')">
                </label>
            </div>
            <div id="tl-modal-receipts-list" style="display:flex; flex-wrap:wrap; gap:10px; min-height:72px; padding:8px 0;">
                ${this._renderSavedReceiptsHtml(attachments, trip.id, 'tl-modal-receipts-list')}
            </div>
            <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:14px;">
                <button type="button" class="btn btn-secondary" onclick="closeModal()">Close</button>
            </div>
        `);
    },

    openReceiptLightboxFromEl(el) {
        if (!el) return;
        this.openReceiptLightbox(el.dataset.receiptUrl || '', el.dataset.receiptName || 'Receipt');
    },

    openReceiptLightbox(url, filename) {
        const existing = document.getElementById('tl-receipt-lightbox');
        if (existing) existing.remove();
        const overlay = document.createElement('div');
        overlay.id = 'tl-receipt-lightbox';
        overlay.style.cssText = 'position:fixed; inset:0; z-index:9999; background:rgba(0,0,0,0.82); display:flex; flex-direction:column; align-items:center; justify-content:center; padding:24px; cursor:zoom-out;';
        overlay.innerHTML = `
            <div style="max-width:92vw; max-height:86vh; display:flex; flex-direction:column; align-items:center; gap:10px;" onclick="event.stopPropagation()">
                <div style="display:flex; align-items:center; gap:12px; color:#f8fafc; font-size:13px;">
                    <strong>${escapeHtml(filename || 'Receipt')}</strong>
                    <a href="${escapeHtml(url)}" target="_blank" rel="noopener" class="btn btn-sm btn-secondary" style="color:#fff;">Download</a>
                    <button type="button" class="btn btn-sm btn-danger" onclick="document.getElementById('tl-receipt-lightbox')?.remove()">Close &times;</button>
                </div>
                <img src="${escapeHtml(url)}" alt="${escapeHtml(filename || 'Receipt')}" style="max-width:90vw; max-height:78vh; border-radius:6px; box-shadow:0 12px 40px rgba(0,0,0,0.6); background:#111;">
            </div>`;
        overlay.addEventListener('click', () => overlay.remove());
        document.body.appendChild(overlay);
    },
};
