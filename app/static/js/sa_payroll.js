/**
 * South African Payroll (PAYE, UIF, SDL, Payslips, EMP201/EMP501,
 * and SimplePay / Sage Payroll CSV journal import).
 */
const SaPayrollPage = {
    _tab: 'runs',

    async render() {
        const tab = SaPayrollPage._tab || 'runs';
        const tabs = `
            <div class="toolbar" style="display:flex; gap:6px; margin-bottom:14px; flex-wrap:wrap;">
                <button type="button" class="btn btn-sm ${tab === 'runs' ? 'btn-primary' : 'btn-secondary'}" onclick="SaPayrollPage.setTab('runs')">Monthly Runs &amp; Payslips</button>
                <button type="button" class="btn btn-sm ${tab === 'emp' ? 'btn-primary' : 'btn-secondary'}" onclick="SaPayrollPage.setTab('emp')">EMP201 / EMP501</button>
                <button type="button" class="btn btn-sm ${tab === 'import' ? 'btn-primary' : 'btn-secondary'}" onclick="SaPayrollPage.setTab('import')">SimplePay / Sage CSV Import</button>
            </div>`;
        let body = '';
        if (tab === 'runs') body = await SaPayrollPage._renderRuns();
        else if (tab === 'emp') body = await SaPayrollPage._renderEmp();
        else body = SaPayrollPage._renderImport();
        return `
            <div class="page-header">
                <h2>SA Payroll (PAYE · UIF · SDL)</h2>
                <div>${tab === 'runs' ? `<button class="btn btn-primary" onclick="SaPayrollPage.showNewRun()">+ New Monthly Run</button>` : ''}</div>
            </div>
            ${tabs}
            <div id="sa-payroll-content">${body}</div>`;
    },

    setTab(tab) {
        SaPayrollPage._tab = tab;
        App.navigate('#/sa-payroll');
    },

    async _renderRuns() {
        const runs = await API.get('/sa-payroll/runs');
        if (!runs.length) {
            return `<div class="empty-state"><p>No South African payroll runs yet.</p>
                <button class="btn btn-primary" style="margin-top:10px;" onclick="SaPayrollPage.showNewRun()">+ Create your first SA payroll run</button></div>`;
        }
        const rows = runs.map(r => {
            const payslipLinks = (r.lines || []).map(ln =>
                `<a class="btn btn-sm btn-secondary" href="/api/sa-payroll/runs/${r.id}/lines/${ln.id}/payslip/pdf" target="_blank" rel="noopener">${escapeHtml(ln.employee_name)} PDF</a>`
            ).join(' ');
            return `<tr>
                <td><strong>${escapeHtml(r.pay_period)}</strong></td>
                <td>${formatDate(r.pay_date)}</td>
                <td>${r.status === 'posted' ? statusBadge('paid', 'Posted') : statusBadge('draft', 'Draft')}</td>
                <td class="amount">${formatCurrency(r.total_gross)}</td>
                <td class="amount">${formatCurrency(r.total_paye)}</td>
                <td class="amount">${formatCurrency(Number(r.total_uif_employee || 0) + Number(r.total_uif_employer || 0))}</td>
                <td class="amount">${formatCurrency(r.total_sdl)}</td>
                <td class="amount"><strong>${formatCurrency(r.total_net)}</strong></td>
                <td class="actions">
                    ${payslipLinks}
                    ${r.status === 'draft' ? `<button class="btn btn-sm btn-primary" onclick="SaPayrollPage.postRun(${r.id})">Post to GL</button> <button class="btn btn-sm btn-danger" onclick="SaPayrollPage.deleteRun(${r.id})">Delete</button>` : ''}
                </td>
            </tr>`;
        }).join('');
        return `<div class="table-container"><table>
            <thead><tr><th>Period</th><th>Pay Date</th><th>Status</th><th class="amount">Gross</th><th class="amount">PAYE</th><th class="amount">UIF (2%)</th><th class="amount">SDL (1%)</th><th class="amount">Net Pay</th><th>Actions &amp; Payslips</th></tr></thead>
            <tbody>${rows}</tbody>
        </table></div>`;
    },

    empRowHtml() {
        return `<tr class="sap-row">
            <td><input class="sap-name" required placeholder="Full Name" maxlength="200"></td>
            <td><input class="sap-id" placeholder="ID Number" maxlength="40" style="width:120px;"></td>
            <td><input class="sap-tax" placeholder="Tax Ref" maxlength="40" style="width:100px;"></td>
            <td><select class="sap-age" onchange="SaPayrollPage.previewRun()">
                <option value="under_65">&lt; 65</option>
                <option value="65_to_74">65–74</option>
                <option value="75_plus">75+</option>
            </select></td>
            <td><input class="sap-med" type="number" min="0" max="30" value="0" oninput="SaPayrollPage.previewRun()" style="width:60px;"></td>
            <td><input class="sap-gross" type="number" step="0.01" min="0" value="25000" required oninput="SaPayrollPage.previewRun()" style="width:100px;"></td>
            <td><input class="sap-allow" type="number" step="0.01" min="0" value="0" oninput="SaPayrollPage.previewRun()" style="width:90px;"></td>
            <td><input class="sap-ded" type="number" step="0.01" min="0" value="0" oninput="SaPayrollPage.previewRun()" style="width:90px;"></td>
            <td class="amount sap-net">—</td>
            <td><button type="button" class="btn btn-sm btn-secondary" onclick="this.closest('tr').remove(); SaPayrollPage.previewRun();">×</button></td>
        </tr>`;
    },

    showNewRun() {
        const ym = todayStr().slice(0, 7);
        openModal('New SA Payroll Run (SARS 2026/2027)', `
            <form id="sap-form" onsubmit="SaPayrollPage.saveRun(event)">
                <div class="form-grid" style="margin-bottom:10px;">
                    <div class="form-group"><label>Pay Period (YYYY-MM) *</label><input name="pay_period" type="month" value="${ym}" required></div>
                    <div class="form-group"><label>Pay Date *</label><input name="pay_date" type="date" value="${todayStr()}" required></div>
                    <div class="form-group"><label style="font-weight:normal;"><input type="checkbox" name="include_sdl" onchange="SaPayrollPage.previewRun()" style="width:auto;"> Include 1% SDL (payroll &gt; R500k/year)</label></div>
                    <div class="form-group"><label>Notes</label><input name="notes" maxlength="1000"></div>
                </div>
                <div class="table-container"><table>
                    <thead><tr><th>Employee *</th><th>ID No</th><th>Tax No</th><th>Age</th><th>Med Dep</th><th class="amount">Gross</th><th class="amount">Allowances</th><th class="amount">Other Ded</th><th class="amount">Est. Net</th><th></th></tr></thead>
                    <tbody id="sap-rows">${SaPayrollPage.empRowHtml()}</tbody>
                </table></div>
                <div style="display:flex; justify-content:space-between; align-items:center; margin-top:8px; flex-wrap:wrap; gap:8px;">
                    <button type="button" class="btn btn-sm btn-secondary" onclick="document.getElementById('sap-rows').insertAdjacentHTML('beforeend', SaPayrollPage.empRowHtml()); SaPayrollPage.previewRun();">+ Add Employee</button>
                    <div id="sap-preview-totals" style="font-size:12px; color:var(--text-muted);"></div>
                </div>
                <div class="form-actions">
                    <button type="button" class="btn btn-secondary" onclick="closeModal()">Cancel</button>
                    <button type="submit" class="btn btn-primary">Save Draft Run</button>
                </div>
            </form>`, { wide: true });
        SaPayrollPage.previewRun();
    },

    _collectLines() {
        return [...document.querySelectorAll('tr.sap-row')].map(tr => ({
            employee_name: tr.querySelector('.sap-name').value.trim() || 'Employee',
            id_number: tr.querySelector('.sap-id').value.trim() || null,
            tax_number: tr.querySelector('.sap-tax').value.trim() || null,
            age_band: tr.querySelector('.sap-age').value,
            medical_dependants: parseInt(tr.querySelector('.sap-med').value || '0', 10) || 0,
            gross_salary: Number(tr.querySelector('.sap-gross').value || 0),
            other_allowances: Number(tr.querySelector('.sap-allow').value || 0),
            other_deductions: Number(tr.querySelector('.sap-ded').value || 0),
        }));
    },

    async previewRun() {
        const form = document.getElementById('sap-form');
        if (!form) return;
        const lines = SaPayrollPage._collectLines();
        if (!lines.length) return;
        try {
            const res = await API.post('/sa-payroll/preview', {
                include_sdl: !!form.include_sdl.checked,
                lines,
            });
            const trs = document.querySelectorAll('tr.sap-row');
            (res.lines || []).forEach((ln, i) => {
                const cell = trs[i] && trs[i].querySelector('.sap-net');
                if (cell) cell.textContent = formatCurrency(ln.net_pay);
            });
            const totEl = document.getElementById('sap-preview-totals');
            if (totEl) {
                totEl.textContent = `Gross: ${formatCurrency(res.total_gross)} · PAYE: ${formatCurrency(res.total_paye)} · UIF (2%): ${formatCurrency(res.total_uif_employee + res.total_uif_employer)} · SDL: ${formatCurrency(res.total_sdl)} · Net: ${formatCurrency(res.total_net)}`;
            }
        } catch (_) {}
    },

    async saveRun(e) {
        e.preventDefault();
        const form = e.target;
        const lines = SaPayrollPage._collectLines();
        try {
            await API.post('/sa-payroll/runs', {
                pay_period: form.pay_period.value,
                pay_date: form.pay_date.value,
                include_sdl: !!form.include_sdl.checked,
                notes: form.notes.value.trim() || null,
                lines,
            });
            toast('SA payroll run saved');
            closeModal();
            App.navigate('#/sa-payroll');
        } catch (err) {
            toast(err.message || 'Could not save payroll run', 'error');
        }
    },

    async postRun(id) {
        if (!confirm('Post this SA payroll run to the General Ledger?')) return;
        try {
            await API.post(`/sa-payroll/runs/${Number(id)}/post`, {});
            toast('SA payroll run posted to General Ledger');
            App.navigate('#/sa-payroll');
        } catch (err) {
            toast(err.message || 'Could not post payroll run', 'error');
        }
    },

    async deleteRun(id) {
        if (!confirm('Delete this draft SA payroll run?')) return;
        try {
            await API.del(`/sa-payroll/runs/${Number(id)}`);
            toast('Draft run deleted');
            App.navigate('#/sa-payroll');
        } catch (err) {
            toast(err.message || 'Could not delete run', 'error');
        }
    },

    async _renderEmp() {
        const period = todayStr().slice(0, 7);
        const taxYear = new Date().getMonth() >= 2 ? new Date().getFullYear() + 1 : new Date().getFullYear();
        const [e201, e501] = await Promise.all([
            API.get(`/sa-payroll/emp201?period=${encodeURIComponent(period)}`),
            API.get(`/sa-payroll/emp501?tax_year=${taxYear}&period=annual`),
        ]);
        const e501Rows = (e501.employees || []).map(e => `<tr>
            <td><strong>${escapeHtml(e.employee_name)}</strong></td>
            <td>${escapeHtml(e.tax_number || '—')}</td>
            <td class="amount">${e.months}</td>
            <td class="amount">${formatCurrency(e.gross_remuneration)}</td>
            <td class="amount">${formatCurrency(e.paye)}</td>
            <td class="amount">${formatCurrency(e.uif_employee + e.uif_employer)}</td>
            <td class="amount">${formatCurrency(e.sdl)}</td>
        </tr>`).join('');
        return `
            <div class="card" style="padding:14px; margin-bottom:16px;">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                    <h3 style="margin:0; font-size:15px;">Monthly EMP201 Declaration (${escapeHtml(e201.period)})</h3>
                    <div style="display:flex; gap:6px; align-items:center;">
                        <input type="month" id="emp201-period" value="${escapeHtml(e201.period)}" style="width:auto;">
                        <a class="btn btn-sm btn-primary" href="/api/sa-payroll/emp201/pdf?period=${encodeURIComponent(e201.period)}" target="_blank" rel="noopener" onclick="this.href='/api/sa-payroll/emp201/pdf?period='+encodeURIComponent(document.getElementById('emp201-period').value)">EMP201 PDF</a>
                    </div>
                </div>
                <div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(140px,1fr)); gap:8px;">
                    <div class="card" style="padding:8px;"><div style="font-size:11px; color:var(--text-muted);">PAYE</div><div style="font-size:16px; font-weight:700;">${formatCurrency(e201.paye)}</div></div>
                    <div class="card" style="padding:8px;"><div style="font-size:11px; color:var(--text-muted);">Total UIF (2%)</div><div style="font-size:16px; font-weight:700;">${formatCurrency(e201.total_uif)}</div></div>
                    <div class="card" style="padding:8px;"><div style="font-size:11px; color:var(--text-muted);">SDL (1%)</div><div style="font-size:16px; font-weight:700;">${formatCurrency(e201.sdl)}</div></div>
                    <div class="card" style="padding:8px;"><div style="font-size:11px; color:var(--text-muted);">Total Payable</div><div style="font-size:16px; font-weight:700;">${formatCurrency(e201.total_payable)}</div></div>
                </div>
                <div style="font-size:11px; color:var(--text-muted); margin-top:8px;">eFiling due date: <strong>${formatDate(e201.due_date)}</strong></div>
            </div>
            <div class="card" style="padding:14px;">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
                    <h3 style="margin:0; font-size:15px;">EMP501 Reconciliation (FY${e501.tax_year} · ${escapeHtml(e501.start_period)} to ${escapeHtml(e501.end_period)})</h3>
                    <div style="display:flex; gap:6px;">
                        <a class="btn btn-sm btn-secondary" href="/api/sa-payroll/emp501/csv?tax_year=${taxYear}&amp;period=interim" target="_blank" rel="noopener">Interim CSV (Mar–Aug)</a>
                        <a class="btn btn-sm btn-primary" href="/api/sa-payroll/emp501/csv?tax_year=${taxYear}&amp;period=annual" target="_blank" rel="noopener">Annual CSV (Mar–Feb)</a>
                    </div>
                </div>
                <div class="table-container"><table>
                    <thead><tr><th>Employee</th><th>Tax No</th><th class="amount">Months</th><th class="amount">Gross</th><th class="amount">PAYE</th><th class="amount">UIF (2%)</th><th class="amount">SDL</th></tr></thead>
                    <tbody>${e501Rows || '<tr><td colspan="7" style="text-align:center; padding:14px;">No payroll data recorded for this tax year yet.</td></tr>'}</tbody>
                </table></div>
            </div>`;
    },

    _renderImport() {
        return `<div class="card" style="padding:14px;">
            <h3 style="margin-top:0; font-size:15px;">Import SimplePay / Sage Payroll Journal CSV</h3>
            <p style="font-size:12px; color:var(--text-muted);">Paste or upload a balanced payroll journal CSV exported from SimplePay or Sage Payroll (columns: <code>Account Code</code>, <code>Account Name</code>, <code>Debit</code>, <code>Credit</code> — or signed <code>Amount</code>).</p>
            <div class="form-grid" style="margin-bottom:10px;">
                <div class="form-group"><label>Post Date</label><input type="date" id="sap-imp-date" value="${todayStr()}"></div>
                <div class="form-group"><label>Memo</label><input type="text" id="sap-imp-memo" placeholder="e.g. SimplePay Dec 2026 Payroll" maxlength="300"></div>
            </div>
            <div class="form-group" style="margin-bottom:8px;">
                <label>CSV File (optional)</label>
                <input type="file" accept=".csv,text/csv" onchange="SaPayrollPage.loadImportFile(this)" style="width:auto;">
            </div>
            <div class="form-group" style="margin-bottom:10px;">
                <label>CSV Contents</label>
                <textarea id="sap-imp-csv" rows="7" placeholder="Account Code,Account Name,Debit,Credit&#10;6200,Salaries &amp; Wages,25000.00,0.00&#10;1000,Checking,0.00,25000.00"></textarea>
            </div>
            <div style="display:flex; gap:8px;">
                <button type="button" class="btn btn-secondary" onclick="SaPayrollPage.previewImport()">Preview Journal</button>
                <button type="button" class="btn btn-primary" onclick="SaPayrollPage.postImport()">Post Balanced Journal</button>
            </div>
            <div id="sap-imp-preview" style="margin-top:14px;"></div>
        </div>`;
    },

    loadImportFile(input) {
        const file = input.files && input.files[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = () => {
            const ta = document.getElementById('sap-imp-csv');
            if (ta) ta.value = String(reader.result || '');
        };
        reader.readAsText(file);
    },

    async previewImport() {
        const csv_text = (document.getElementById('sap-imp-csv')?.value || '').trim();
        if (!csv_text) { toast('Paste or upload a CSV first.', 'error'); return; }
        try {
            const res = await API.post('/sa-payroll/import-journal/preview', { csv_text });
            const rows = (res.rows || []).map(r => `<tr>
                <td>${escapeHtml(r.account_code || '')}</td>
                <td>${escapeHtml(r.account_name || '')}</td>
                <td>${r.matched_account_label ? escapeHtml(r.matched_account_label) : '<span style="color:var(--text-danger); font-weight:600;">Unmatched</span>'}</td>
                <td class="amount">${formatCurrency(r.debit)}</td>
                <td class="amount">${formatCurrency(r.credit)}</td>
            </tr>`).join('');
            const status = res.is_balanced && !res.unmatched_count
                ? `<div style="color:var(--text-success); font-size:12px; font-weight:600; margin-bottom:6px;">Balanced &amp; matched (${formatCurrency(res.total_debit)}) — ready to post.</div>`
                : `<div style="color:var(--text-danger); font-size:12px; font-weight:600; margin-bottom:6px;">Debits: ${formatCurrency(res.total_debit)} · Credits: ${formatCurrency(res.total_credit)} · Unmatched rows: ${res.unmatched_count}</div>`;
            document.getElementById('sap-imp-preview').innerHTML = `${status}
                <div class="table-container"><table><thead><tr><th>Code</th><th>CSV Account</th><th>Matched GL Account</th><th class="amount">Debit</th><th class="amount">Credit</th></tr></thead><tbody>${rows}</tbody></table></div>`;
        } catch (err) {
            toast(err.message || 'Preview failed', 'error');
        }
    },

    async postImport() {
        const csv_text = (document.getElementById('sap-imp-csv')?.value || '').trim();
        if (!csv_text) { toast('Paste or upload a CSV first.', 'error'); return; }
        try {
            const res = await API.post('/sa-payroll/import-journal/post', {
                csv_text,
                post_date: document.getElementById('sap-imp-date')?.value || todayStr(),
                memo: document.getElementById('sap-imp-memo')?.value.trim() || null,
            });
            toast(`Payroll journal #${res.transaction_id} posted (${formatCurrency(res.total_debit)})`);
            document.getElementById('sap-imp-preview').innerHTML = '';
        } catch (err) {
            toast(err.message || 'Could not post payroll journal', 'error');
        }
    },
};
