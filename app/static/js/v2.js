/**
 * CardLyze V2 PostgreSQL TMS Portal Frontend
 * Strict CSP compliant: DOM manipulation via textContent and createElement only.
 */
(function (window, document) {
    'use strict';

    const el = (id) => document.getElementById(id);
    let activeVerifyTarget = null;
    let activeDrawerRow = null;

    function showBanner(msg, type) {
        const banner = el('v2-banner');
        const msgEl = el('v2-banner-msg');
        if (!banner || !msgEl) return;
        msgEl.textContent = msg;
        banner.classList.remove('hidden', 'error', 'success');
        if (type === 'error') banner.classList.add('error');
        if (type === 'success') banner.classList.add('success');
    }

    function hideBanner() {
        const banner = el('v2-banner');
        if (banner) banner.classList.add('hidden');
    }

    function clearElement(node) {
        while (node && node.firstChild) {
            node.removeChild(node.firstChild);
        }
    }

    async function withButtonLoading(btn, asyncFn, loadingLabel) {
        if (!btn) {
            return await asyncFn();
        }
        const origText = btn.textContent;
        const origDisabled = btn.disabled;
        btn.disabled = true;
        clearElement(btn);
        const spinner = document.createElement('span');
        spinner.className = 'btn-spinner';
        const txt = document.createElement('span');
        txt.textContent = loadingLabel || 'Working...';
        btn.appendChild(spinner);
        btn.appendChild(txt);
        try {
            return await asyncFn();
        } finally {
            clearElement(btn);
            btn.textContent = origText;
            btn.disabled = origDisabled;
        }
    }

    function createProviderBadge(provider) {
        const span = document.createElement('span');
        const p = String(provider || '').toLowerCase();
        span.className = `badge badge-${p}`;
        span.textContent = p.toUpperCase();
        return span;
    }

    function renderGenericTable(containerId, rows, emptyMsg, actionBuilder) {
        const container = el(containerId);
        if (!container) return;
        clearElement(container);

        if (!rows || !rows.length) {
            const p = document.createElement('p');
            p.className = 'page-subtitle';
            p.textContent = emptyMsg || 'No records found.';
            container.appendChild(p);
            return;
        }

        const columns = Object.keys(rows[0]);
        const table = document.createElement('table');
        table.className = 'v2-table';

        const thead = document.createElement('thead');
        const headRow = document.createElement('tr');
        if (actionBuilder) {
            const thAct = document.createElement('th');
            thAct.textContent = 'Actions';
            headRow.appendChild(thAct);
        }
        columns.forEach((col) => {
            const th = document.createElement('th');
            th.textContent = col;
            headRow.appendChild(th);
        });
        thead.appendChild(headRow);
        table.appendChild(thead);

        const tbody = document.createElement('tbody');
        rows.forEach((row) => {
            const tr = document.createElement('tr');
            if (actionBuilder) {
                const tdAct = document.createElement('td');
                actionBuilder(tdAct, row);
                tr.appendChild(tdAct);
            }
            columns.forEach((col) => {
                const td = document.createElement('td');
                const val = row[col];
                if (col === 'card_provider' && val) {
                    td.appendChild(createProviderBadge(val));
                } else if (col === 'is_verified') {
                    const b = document.createElement('span');
                    b.className = val ? 'badge badge-verified' : 'badge badge-open';
                    b.textContent = val ? 'Verified Safe' : 'Needs Review';
                    td.appendChild(b);
                } else if (col === 'is_post_verification') {
                    const b = document.createElement('span');
                    b.className = val ? 'badge badge-post-verify' : 'badge badge-pre-verify';
                    b.textContent = val ? 'After Verification' : 'Before Verification';
                    td.appendChild(b);
                } else {
                    td.textContent = val === null || val === undefined || val === '' ? '—' : String(val);
                }
                tr.appendChild(td);
            });
            tbody.appendChild(tr);
        });
        table.appendChild(tbody);
        container.appendChild(table);
    }

    function openVerifyModal(row) {
        activeVerifyTarget = {
            card_provider: row.card_provider,
            account_number: row.account_number,
            individual_name: row.individual_name || '',
            pan_no: row.pan_no || '',
        };
        const meta = el('verify-modal-meta');
        if (meta) {
            meta.textContent = `${String(row.card_provider).toUpperCase()} · ${row.individual_name || 'Unknown'} · Account/Pack: ${row.account_number}${row.pan_no ? ' · PAN: ' + row.pan_no : ''}`;
        }
        el('modal-verify-status').value = row.is_verified ? 'false' : 'true';
        el('modal-verify-remark').value = row.remark || '';
        el('verify-modal').classList.remove('hidden');
    }

    function closeVerifyModal() {
        el('verify-modal').classList.add('hidden');
        activeVerifyTarget = null;
    }

    function getDrawerMccFilterValue() {
        const mode = el('drawer-mcc-mode').value;
        if (mode === 'custom') {
            return el('drawer-mcc-custom').value.trim() || 'all';
        }
        return mode;
    }

    async function fetchDrawerHistory() {
        if (!activeDrawerRow) return;
        const loading = el('drawer-loading');
        const tableWrap = el('drawer-table-wrap');
        loading.classList.remove('hidden');
        clearElement(tableWrap);

        const params = new URLSearchParams({
            card_provider: activeDrawerRow.card_provider,
            account_number: activeDrawerRow.account_number,
            mcc_filter: getDrawerMccFilterValue(),
        });
        const sDate = el('drawer-start-date').value;
        const eDate = el('drawer-end-date').value;
        if (sDate) params.set('start_date', sDate);
        if (eDate) params.set('end_date', eDate);

        try {
            const resp = await fetch(`/api/v2/cardholder-history?${params.toString()}`);
            const data = await resp.json();
            if (!resp.ok) {
                showBanner(data.detail || 'Failed to load cardholder history.', 'error');
                return;
            }
            const rows = data.rows || [];
            el('drawer-tx-title').textContent = `Transactions (${data.total_rows || rows.length} found)`;
            renderGenericTable('drawer-table-wrap', rows, 'No transactions match these filters.', null);
        } catch (err) {
            showBanner(`History query failed: ${err.message}`, 'error');
        } finally {
            loading.classList.add('hidden');
        }
    }

    async function openHistoryDrawer(row) {
        activeDrawerRow = row;
        const provider = String(row.card_provider || '').toLowerCase();

        const pBadge = el('drawer-provider-badge');
        pBadge.className = `badge badge-${provider}`;
        pBadge.textContent = provider.toUpperCase();

        const sBadge = el('drawer-status-badge');
        sBadge.className = row.is_verified ? 'badge badge-verified' : 'badge badge-open';
        sBadge.textContent = row.is_verified ? 'Verified Safe' : 'Needs Review';

        el('drawer-title').textContent = row.individual_name || row.account_number;
        el('drawer-sub').textContent = `Account / Pack ID: ${row.account_number}`;

        if (row.flag_date || row.daily_flag_frequency) {
            const dt = row.flag_date || row.tx_date || '--';
            const freq = row.transaction_frequency || row.daily_flag_frequency || '?';
            const usd = row.total_usd_equivalent || row.daily_flag_usd || '?';
            el('drawer-why-label').textContent = 'Why It Triggered';
            el('drawer-why-main').textContent = `${freq} ATM withdrawals totaling $${Number(usd).toLocaleString()} USD on ${dt}`;
            el('drawer-why-sub').textContent = 'Triggered because the customer made more than 3 ATM withdrawals totaling over $1,500 USD in one day.';
        } else {
            el('drawer-why-label').textContent = 'Customer Profile';
            el('drawer-why-main').textContent = `Full transaction history for ${row.individual_name || row.account_number}`;
            el('drawer-why-sub').textContent = row.total_transactions
                ? `${row.total_transactions} total transactions (${row.atm_transactions || 0} ATM withdrawals)`
                : 'Use the filters below to view all purchases or only ATM withdrawals.';
        }

        el('drawer-cust-name').textContent = row.individual_name || '—';
        el('drawer-cust-pan').textContent = `PAN: ${row.pan_no || '—'}`;
        el('drawer-card-masked').textContent = row.masked_card_number || '—';
        el('drawer-cust-account').textContent = `Account: ${row.account_number}`;

        const drawerSqlBtn = el('drawer-btn-sql');
        if (drawerSqlBtn) {
            drawerSqlBtn.dataset.cardProvider = row.card_provider || '';
            drawerSqlBtn.dataset.accountNumber = row.account_number || '';
        }

        // Default to All Transactions across all dates
        el('drawer-start-date').value = '';
        el('drawer-end-date').value = '';
        el('drawer-mcc-mode').value = 'all';
        el('drawer-mcc-custom').value = '';
        el('drawer-mcc-custom-wrap').classList.add('hidden');

        el('history-drawer').classList.remove('hidden');
        await fetchDrawerHistory();
    }

    function closeHistoryDrawer() {
        el('history-drawer').classList.add('hidden');
        activeDrawerRow = null;
    }

    function buildRowActions(td, row) {
        const group = document.createElement('div');
        group.className = 'action-group';

        const btnVerify = document.createElement('button');
        btnVerify.type = 'button';
        btnVerify.className = 'btn btn-primary btn-sm';
        btnVerify.textContent = row.is_verified ? 'Edit / Unverify' : 'Verify';
        btnVerify.addEventListener('click', () => openVerifyModal(row));
        group.appendChild(btnVerify);

        const btnHist = document.createElement('button');
        btnHist.type = 'button';
        btnHist.className = 'btn btn-outline btn-sm';
        btnHist.textContent = 'History';
        btnHist.addEventListener('click', () => withButtonLoading(btnHist, () => openHistoryDrawer(row), 'Loading...'));
        group.appendChild(btnHist);

        td.appendChild(group);
    }

    function switchSection(sectionName, tabName) {
        document.querySelectorAll('.sidebar-btn').forEach((btn) => {
            const matches = btn.dataset.section === sectionName && (!tabName || btn.dataset.tab === tabName);
            btn.classList.toggle('active', matches);
        });

        el('section-tms').classList.toggle('hidden', sectionName !== 'tms');
        el('section-sql').classList.toggle('hidden', sectionName !== 'sql');
        el('section-dataflow').classList.toggle('hidden', sectionName !== 'dataflow');

        if (sectionName === 'tms' && tabName) {
            switchTab(tabName);
        }
    }

    function switchTab(tabName) {
        document.querySelectorAll('.tab-btn').forEach((btn) => {
            btn.classList.toggle('active', btn.dataset.tab === tabName);
        });
        document.querySelectorAll('.sidebar-btn[data-section="tms"]').forEach((btn) => {
            btn.classList.toggle('active', btn.dataset.tab === tabName);
        });
        document.querySelectorAll('.tab-pane').forEach((pane) => {
            pane.classList.toggle('hidden', pane.id !== `tab-${tabName}`);
        });

        if (tabName === 'watchlist') {
            loadWatchlistAndVerified();
        } else if (tabName === 'cron') {
            loadSqlProof();
        } else if (tabName === 'transactions') {
            loadFlaggedTransactions();
            loadVerifiedFlaggedTransactions();
        }
    }

    async function loadSummaryAndInitialData() {
        try {
            const healthResp = await fetch('/api/v2/health');
            const health = await healthResp.json();
            const dot = el('v2-db-dot');
            const statusEl = el('v2-db-status');

            if (!health.connected) {
                if (statusEl) statusEl.textContent = 'Database Disconnected';
                showBanner(`Database disconnected: ${health.error || 'Check .env or Docker'}`, 'error');
                return;
            }
            if (dot) dot.classList.add('connected');
            if (statusEl) statusEl.textContent = 'Database Connected';

            const sumResp = await fetch('/api/v2/summary');
            if (!sumResp.ok) return;
            const s = await sumResp.json();

            const pf = s.provider_freshness || {};
            ['visa', 'pinelabs', 'vegapay'].forEach((p) => {
                const info = pf[p] || {};
                const dEl = el(`fresh-${p}-date`);
                const rEl = el(`fresh-${p}-rows`);
                if (dEl) dEl.textContent = info.max_date ? `Data up to ${info.max_date}` : 'No data loaded';
                if (rEl) rEl.textContent = `${Number(info.row_count || 0).toLocaleString()} rows`;
            });

            el('kpi-total-flags').textContent = String(s.total_all_flags || 0);
            el('kpi-flag-range').textContent = s.earliest_flag_date && s.latest_flag_date
                ? `${s.earliest_flag_date} to ${s.latest_flag_date}`
                : 'No flags yet';
            el('kpi-total-usd').textContent = `$${Number(s.total_all_usd || 0).toLocaleString()}`;
            el('kpi-watchlist').textContent = String(s.watchlist_count || 0);
            el('kpi-verified').textContent = String(s.verified_cardholders_count || 0);

            const startDefault = s.earliest_flag_date || s.active_date;
            const endDefault = s.latest_flag_date || s.active_date;
            if (startDefault && !el('alerts-start').value) el('alerts-start').value = startDefault;
            if (endDefault && !el('alerts-end').value) el('alerts-end').value = endDefault;
            if (startDefault && !el('tx-start').value) el('tx-start').value = startDefault;
            if (endDefault && !el('tx-end').value) el('tx-end').value = endDefault;

            await loadAlerts();
        } catch (err) {
            showBanner(`Failed to connect to V2 API: ${err.message}`, 'error');
        }
    }

    async function loadAlerts() {
        const params = new URLSearchParams();
        const provider = el('alerts-provider').value;
        const start = el('alerts-start').value;
        const end = el('alerts-end').value;
        const acct = el('alerts-account').value.trim();
        if (!start || !end) return;

        params.set('start_date', start);
        params.set('end_date', end);
        if (provider) params.set('card_provider', provider);
        if (acct) params.set('account_number', acct);

        const resp = await fetch(`/api/v2/flags?${params.toString()}`);
        const data = await resp.json();
        if (!resp.ok) {
            showBanner(data.detail || 'Failed to load alerts.', 'error');
            return;
        }
        const rows = data.rows || [];
        el('alerts-table-title').textContent = `Unreviewed Flagged Days (${rows.length})`;
        renderGenericTable('alerts-table-wrap', rows, 'No unreviewed alerts in this date range.', buildRowActions);
    }

    async function loadFlaggedTransactions() {
        const params = new URLSearchParams();
        const provider = el('tx-provider').value;
        const mcc = el('tx-mcc') ? el('tx-mcc').value : '';
        const start = el('tx-start').value;
        const end = el('tx-end').value;
        const acct = el('tx-account').value.trim();
        if (!start || !end) return;

        params.set('start_date', start);
        params.set('end_date', end);
        if (provider) params.set('card_provider', provider);
        if (mcc) params.set('mcc_code', mcc);
        if (acct) params.set('account_number', acct);

        const resp = await fetch(`/api/v2/flagged-transactions?${params.toString()}`);
        const data = await resp.json();
        if (!resp.ok) {
            showBanner(data.detail || 'Failed to load flagged transactions.', 'error');
            return;
        }
        const rows = data.rows || [];
        el('tx-table-title').textContent = `Flagged Withdrawals (${data.total_rows || rows.length})`;
        renderGenericTable('tx-table-wrap', rows, 'No flagged ATM withdrawals found.', buildRowActions);
    }

    async function searchCustomers() {
        hideBanner();
        const q = el('cust-search-input').value.trim();
        const provider = el('cust-provider').value;
        if (q.length < 2) {
            showBanner('Enter at least 2 characters (name, PAN, or account/pack ID).', 'error');
            return;
        }
        const params = new URLSearchParams({ q });
        if (provider) params.set('card_provider', provider);

        const resp = await fetch(`/api/v2/customers/search?${params.toString()}`);
        const data = await resp.json();
        if (!resp.ok) {
            showBanner(data.detail || 'Customer search failed.', 'error');
            return;
        }
        const rows = data.rows || [];
        el('cust-matches-panel').classList.remove('hidden');
        el('cust-matches-title').textContent = `Matching Cardholders (${rows.length})`;
        renderGenericTable('cust-matches-wrap', rows, 'No matching cardholders found.', buildRowActions);
    }

    async function loadVerifiedWatchlist() {
        const params = new URLSearchParams();
        if (el('verified-wl-post-only')?.checked) {
            params.set('post_verification_only', 'true');
        }
        const resp = await fetch(`/api/v2/verified-watchlist?${params.toString()}`);
        const data = await resp.json();
        if (!resp.ok) {
            showBanner(data.detail || 'Failed to load verified customers watchlist.', 'error');
            return;
        }
        const rows = data.rows || [];
        el('verified-watchlist-title').textContent = `Verified Customers — 3+ Days in a Row Watchlist (${rows.length})`;
        renderGenericTable('verified-watchlist-wrap', rows, 'No verified customers with 3+ consecutive flagged days found.', buildRowActions);
    }

    async function loadVerifiedFlaggedTransactions() {
        const params = new URLSearchParams();
        const provider = el('verified-tx-provider')?.value;
        const mcc = el('verified-tx-mcc')?.value;
        const start = el('verified-tx-start')?.value;
        const end = el('verified-tx-end')?.value;
        const acct = el('verified-tx-account')?.value.trim();
        const postOnly = Boolean(el('verified-tx-post-only')?.checked);

        if (provider) params.set('card_provider', provider);
        if (mcc) params.set('mcc_code', mcc);
        if (start) params.set('start_date', start);
        if (end) params.set('end_date', end);
        if (acct) params.set('account_number', acct);
        if (postOnly) params.set('post_verification_only', 'true');

        const resp = await fetch(`/api/v2/verified-flagged-transactions?${params.toString()}`);
        const data = await resp.json();
        if (!resp.ok) {
            showBanner(data.detail || 'Failed to load verified customer transaction breaches.', 'error');
            return;
        }
        const rows = data.rows || [];
        el('verified-tx-title').textContent = `Verified Customers — Individual Transaction Breaches (${data.total_rows ?? rows.length})`;
        renderGenericTable('verified-tx-wrap', rows, 'No individual transaction breaches found for verified customers.', buildRowActions);
    }

    async function loadWatchlistAndVerified() {
        const [wlResp, verResp] = await Promise.all([
            fetch('/api/v2/watchlist'),
            fetch('/api/v2/verified'),
        ]);
        const wlData = await wlResp.json();
        const verData = await verResp.json();

        const wlRows = wlData.rows || [];
        el('watchlist-title').textContent = `3+ Days in a Row Watchlist (${wlRows.length})`;
        renderGenericTable('watchlist-wrap', wlRows, 'No unverified customers with 3+ consecutive flagged days found.', buildRowActions);

        const verRows = verData.rows || [];
        el('verified-title').textContent = `Verified Safe Customers (${verRows.length})`;
        renderGenericTable('verified-wrap', verRows, 'No verified safe customers yet.', buildRowActions);

        await loadVerifiedWatchlist();
    }

    async function loadSqlProof() {
        const resp = await fetch('/api/v2/sql-proof');
        const data = await resp.json();
        if (!resp.ok) {
            showBanner(data.detail || 'Failed to run SQL proof.', 'error');
            return;
        }
        el('proof-live-count').textContent = String(data.live_rule_count ?? '--');
        el('proof-stored-count').textContent = String(data.stored_flags_count ?? '--');
        el('proof-parity-status').textContent = data.parity_match ? '100% MATCH' : 'OUT OF SYNC';

        renderGenericTable('proof-provider-wrap', data.flags_by_provider || [], 'No flags stored.', null);
        renderGenericTable('cron-dates-wrap', data.recent_cron_dates || [], 'No cron runs recorded yet.', null);
    }

    async function saveModalVerification() {
        if (!activeVerifyTarget) return;
        const payload = {
            ...activeVerifyTarget,
            is_verified: el('modal-verify-status').value === 'true',
            remark: el('modal-verify-remark').value.trim(),
            verified_by: el('modal-verify-actor').value.trim() || 'analyst',
        };
        const resp = await fetch('/api/v2/verify', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok) {
            showBanner(data.detail || 'Failed to save verification.', 'error');
            return;
        }
        closeVerifyModal();
        showBanner(`Saved: ${payload.card_provider.toUpperCase()} ${payload.account_number} marked Verified=${payload.is_verified ? 'Yes' : 'No'}.`, 'success');
        await loadSummaryAndInitialData();
        if (!el('tab-watchlist').classList.contains('hidden')) {
            await loadWatchlistAndVerified();
        }
        if (!el('tab-transactions').classList.contains('hidden')) {
            await Promise.all([
                loadFlaggedTransactions(),
                loadVerifiedFlaggedTransactions(),
            ]);
        }
        if (activeDrawerRow && activeDrawerRow.account_number === payload.account_number) {
            activeDrawerRow.is_verified = payload.is_verified;
            activeDrawerRow.remark = payload.remark;
            const sBadge = el('drawer-status-badge');
            sBadge.className = payload.is_verified ? 'badge badge-verified' : 'badge badge-open';
            sBadge.textContent = payload.is_verified ? 'Verified Safe' : 'Needs Review';
        }
    }

    async function runCronOrBackfill(isBackfill) {
        const targetDate = el('cron-target-date').value || null;
        const body = isBackfill ? { backfill: true } : { backfill: false, target_date: targetDate };
        const resp = await fetch('/api/v2/cron/run', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        const data = await resp.json();
        if (!resp.ok) {
            showBanner(data.detail || 'Cron execution failed.', 'error');
            return;
        }

        const box = el('cron-result-box');
        const titleEl = el('cron-result-title');
        const descEl = el('cron-result-desc');
        const tableWrap = el('cron-result-table-wrap');
        if (box && titleEl && descEl && tableWrap) {
            box.classList.remove('hidden', 'empty-run');
            const cronSqlBtn = el('cron-result-sql-btn');
            if (cronSqlBtn) {
                cronSqlBtn.dataset.cronMode = isBackfill ? 'backfill' : 'single';
                cronSqlBtn.dataset.targetDate = targetDate || '';
            }
            const count = Number(data.flags_upserted || 0);
            if (isBackfill) {
                titleEl.textContent = `Historical Scan Complete (${data.start_date || '--'} to ${data.end_date || '--'})`;
                descEl.textContent = `Saved ${count} flagged customer-days across all past dates. Customers already marked Verified Safe stay hidden from active alerts.`;
                tableWrap.classList.add('hidden');
            } else {
                const dt = data.target_date || 'Yesterday IST';
                titleEl.textContent = `Daily Scan Complete for ${dt}`;
                if (count === 0) {
                    box.classList.add('empty-run');
                    descEl.textContent = `Checked only ${dt} for customers with > 3 ATM withdrawals totaling > $1,500 USD. No limit breaches found on this date.`;
                    tableWrap.classList.add('hidden');
                } else {
                    descEl.textContent = `Checked only ${dt} and saved ${count} flagged customer-day(s) totaling $${Number(data.total_usd || 0).toLocaleString()} USD (${data.active_unverified_count} need review, ${data.suppressed_verified_count} hidden because already verified safe).`;
                    tableWrap.classList.remove('hidden');
                    renderGenericTable('cron-result-table-wrap', data.upserted_rows || [], 'No rows.', null);
                }
            }
        }

        showBanner(`Scan complete: ${data.flags_upserted || 0} flagged day(s) saved.`, 'success');
        await loadSummaryAndInitialData();
        await loadSqlProof();
    }

    function exportUrl(preview, fmt, paramsObj) {
        const params = new URLSearchParams({ preview, fmt });
        Object.entries(paramsObj || {}).forEach(([k, v]) => {
            if (v) params.set(k, v);
        });
        window.location.href = `/api/v2/export?${params.toString()}`;
    }

    document.addEventListener('DOMContentLoaded', () => {
        el('v2-banner-close')?.addEventListener('click', hideBanner);

        document.querySelectorAll('.sidebar-btn').forEach((btn) => {
            btn.addEventListener('click', () => switchSection(btn.dataset.section, btn.dataset.tab));
        });
        document.querySelectorAll('.tab-btn').forEach((btn) => {
            btn.addEventListener('click', () => switchTab(btn.dataset.tab));
        });

        document.querySelectorAll('.copy-sql-btn').forEach((btn) => {
            btn.addEventListener('click', async () => {
                const targetId = btn.dataset.sqlTarget;
                const block = el(targetId);
                if (!block) return;
                try {
                    await navigator.clipboard.writeText(block.textContent || '');
                    const prev = btn.textContent;
                    btn.textContent = 'Copied!';
                    window.setTimeout(() => { btn.textContent = prev; }, 1600);
                } catch (err) {
                    showBanner('Copy failed; select and copy the SQL text manually.', 'error');
                }
            });
        });

        el('btn-load-alerts')?.addEventListener('click', (e) => withButtonLoading(e.currentTarget, loadAlerts, 'Querying...'));
        el('btn-load-tx')?.addEventListener('click', (e) => withButtonLoading(e.currentTarget, loadFlaggedTransactions, 'Querying...'));
        el('btn-cust-search')?.addEventListener('click', (e) => withButtonLoading(e.currentTarget, searchCustomers, 'Searching...'));
        el('cust-search-input')?.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') withButtonLoading(el('btn-cust-search'), searchCustomers, 'Searching...');
        });
        el('btn-refresh-proof')?.addEventListener('click', (e) => withButtonLoading(e.currentTarget, loadSqlProof, 'Verifying SQL...'));
        el('btn-run-single-cron')?.addEventListener('click', (e) => withButtonLoading(e.currentTarget, () => runCronOrBackfill(false), 'Running Cron...'));
        el('btn-run-full-backfill')?.addEventListener('click', (e) => withButtonLoading(e.currentTarget, () => runCronOrBackfill(true), 'Backfilling...'));

        el('modal-btn-cancel')?.addEventListener('click', closeVerifyModal);
        el('modal-btn-save')?.addEventListener('click', (e) => withButtonLoading(e.currentTarget, saveModalVerification, 'Saving...'));

        // Slide-over drawer listeners
        el('drawer-btn-close')?.addEventListener('click', closeHistoryDrawer);
        el('history-drawer')?.addEventListener('click', (e) => {
            if (e.target === el('history-drawer')) closeHistoryDrawer();
        });
        el('drawer-btn-verify')?.addEventListener('click', () => {
            if (activeDrawerRow) openVerifyModal(activeDrawerRow);
        });
        el('drawer-mcc-mode')?.addEventListener('change', (e) => {
            el('drawer-mcc-custom-wrap').classList.toggle('hidden', e.target.value !== 'custom');
        });
        el('drawer-btn-apply')?.addEventListener('click', (e) => withButtonLoading(e.currentTarget, fetchDrawerHistory, 'Querying...'));
        el('drawer-btn-reset')?.addEventListener('click', (e) => {
            el('drawer-start-date').value = '';
            el('drawer-end-date').value = '';
            el('drawer-mcc-mode').value = 'all';
            el('drawer-mcc-custom').value = '';
            el('drawer-mcc-custom-wrap').classList.add('hidden');
            withButtonLoading(e.currentTarget, fetchDrawerHistory, 'Resetting...');
        });
        el('drawer-btn-export-csv')?.addEventListener('click', () => {
            if (!activeDrawerRow) return;
            exportUrl('cardholder_history', 'csv', {
                card_provider: activeDrawerRow.card_provider,
                account_number: activeDrawerRow.account_number,
                start_date: el('drawer-start-date').value,
                end_date: el('drawer-end-date').value,
                mcc_filter: getDrawerMccFilterValue(),
            });
        });
        el('drawer-btn-export-xlsx')?.addEventListener('click', () => {
            if (!activeDrawerRow) return;
            exportUrl('cardholder_history', 'xlsx', {
                card_provider: activeDrawerRow.card_provider,
                account_number: activeDrawerRow.account_number,
                start_date: el('drawer-start-date').value,
                end_date: el('drawer-end-date').value,
                mcc_filter: getDrawerMccFilterValue(),
            });
        });

        el('btn-export-flags-csv')?.addEventListener('click', () => exportUrl('flags', 'csv', {
            start_date: el('alerts-start').value,
            end_date: el('alerts-end').value,
            card_provider: el('alerts-provider').value,
            account_number: el('alerts-account').value.trim(),
        }));
        el('btn-export-flags-xlsx')?.addEventListener('click', () => exportUrl('flags', 'xlsx', {
            start_date: el('alerts-start').value,
            end_date: el('alerts-end').value,
            card_provider: el('alerts-provider').value,
            account_number: el('alerts-account').value.trim(),
        }));
        el('btn-export-tx-csv')?.addEventListener('click', () => exportUrl('flagged_transactions', 'csv', {
            start_date: el('tx-start').value,
            end_date: el('tx-end').value,
            card_provider: el('tx-provider').value,
            mcc_code: el('tx-mcc')?.value || '',
            account_number: el('tx-account').value.trim(),
        }));
        el('btn-export-tx-xlsx')?.addEventListener('click', () => exportUrl('flagged_transactions', 'xlsx', {
            start_date: el('tx-start').value,
            end_date: el('tx-end').value,
            card_provider: el('tx-provider').value,
            mcc_code: el('tx-mcc')?.value || '',
            account_number: el('tx-account').value.trim(),
        }));
        el('btn-export-watchlist-xlsx')?.addEventListener('click', () => exportUrl('watchlist', 'xlsx', {}));
        el('btn-export-verified-xlsx')?.addEventListener('click', () => exportUrl('verified', 'xlsx', {}));
        el('verified-wl-post-only')?.addEventListener('change', loadVerifiedWatchlist);
        el('btn-export-verified-watchlist-xlsx')?.addEventListener('click', () => exportUrl('verified_watchlist', 'xlsx', {
            post_verification_only: el('verified-wl-post-only')?.checked ? 'true' : '',
        }));
        el('btn-load-verified-tx')?.addEventListener('click', (e) => withButtonLoading(e.currentTarget, loadVerifiedFlaggedTransactions, 'Querying...'));
        el('verified-tx-post-only')?.addEventListener('change', loadVerifiedFlaggedTransactions);
        el('btn-export-verified-tx-csv')?.addEventListener('click', () => exportUrl('verified_flagged_transactions', 'csv', {
            start_date: el('verified-tx-start')?.value || '',
            end_date: el('verified-tx-end')?.value || '',
            card_provider: el('verified-tx-provider')?.value || '',
            mcc_code: el('verified-tx-mcc')?.value || '',
            account_number: el('verified-tx-account')?.value.trim() || '',
            post_verification_only: el('verified-tx-post-only')?.checked ? 'true' : '',
        }));
        el('btn-export-verified-tx-xlsx')?.addEventListener('click', () => exportUrl('verified_flagged_transactions', 'xlsx', {
            start_date: el('verified-tx-start')?.value || '',
            end_date: el('verified-tx-end')?.value || '',
            card_provider: el('verified-tx-provider')?.value || '',
            mcc_code: el('verified-tx-mcc')?.value || '',
            account_number: el('verified-tx-account')?.value.trim() || '',
            post_verification_only: el('verified-tx-post-only')?.checked ? 'true' : '',
        }));

        loadSummaryAndInitialData();
    });
})(window, document);
