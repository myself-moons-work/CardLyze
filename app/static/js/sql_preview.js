/**
 * CardLyze V2 SQL Preview Modal Controller
 * Strict CSP compliant: DOM manipulation via textContent and createElement only.
 */
(function (window, document) {
    'use strict';

    const el = (id) => document.getElementById(id);

    function clearElement(node) {
        while (node && node.firstChild) {
            node.removeChild(node.firstChild);
        }
    }

    function getDrawerMccFilterValue() {
        const modeEl = el('drawer-mcc-mode');
        if (!modeEl) return 'all';
        if (modeEl.value === 'custom') {
            const customEl = el('drawer-mcc-custom');
            return (customEl && customEl.value.trim()) || 'all';
        }
        return modeEl.value || 'all';
    }

    function buildQueryParams(btn) {
        const key = btn.dataset.sqlPreview;
        const params = new URLSearchParams({ preview_key: key });

        if (key === 'alerts_flags') {
            const provider = el('alerts-provider')?.value;
            const start = el('alerts-start')?.value;
            const end = el('alerts-end')?.value;
            const acct = el('alerts-account')?.value.trim();
            if (start) params.set('start_date', start);
            if (end) params.set('end_date', end);
            if (provider) params.set('card_provider', provider);
            if (acct) params.set('account_number', acct);
        } else if (key === 'flagged_transactions') {
            const provider = el('tx-provider')?.value;
            const mcc = el('tx-mcc')?.value;
            const start = el('tx-start')?.value;
            const end = el('tx-end')?.value;
            const acct = el('tx-account')?.value.trim();
            if (start) params.set('start_date', start);
            if (end) params.set('end_date', end);
            if (provider) params.set('card_provider', provider);
            if (mcc) params.set('mcc_code', mcc);
            if (acct) params.set('account_number', acct);
        } else if (key === 'customer_search') {
            const q = el('cust-search-input')?.value.trim();
            const provider = el('cust-provider')?.value;
            if (q) params.set('q', q);
            if (provider) params.set('card_provider', provider);
        } else if (key === 'cardholder_history') {
            const provider = btn.dataset.cardProvider;
            const acct = btn.dataset.accountNumber;
            const start = el('drawer-start-date')?.value;
            const end = el('drawer-end-date')?.value;
            const mccFilter = getDrawerMccFilterValue();
            if (provider) params.set('card_provider', provider);
            if (acct) params.set('account_number', acct);
            if (start) params.set('start_date', start);
            if (end) params.set('end_date', end);
            if (mccFilter) params.set('mcc_filter', mccFilter);
        } else if (key === 'cron_run_result') {
            const mode = btn.dataset.cronMode || 'single';
            const targetDate = btn.dataset.targetDate || el('cron-target-date')?.value;
            params.set('cron_mode', mode);
            if (targetDate) params.set('target_date', targetDate);
        } else if (key === 'verified_watchlist') {
            if (el('verified-wl-post-only')?.checked) {
                params.set('post_verification_only', 'true');
            }
        } else if (key === 'verified_flagged_transactions') {
            const provider = el('verified-tx-provider')?.value;
            const mcc = el('verified-tx-mcc')?.value;
            const start = el('verified-tx-start')?.value;
            const end = el('verified-tx-end')?.value;
            const acct = el('verified-tx-account')?.value.trim();
            if (start) params.set('start_date', start);
            if (end) params.set('end_date', end);
            if (provider) params.set('card_provider', provider);
            if (mcc) params.set('mcc_code', mcc);
            if (acct) params.set('account_number', acct);
            if (el('verified-tx-post-only')?.checked) {
                params.set('post_verification_only', 'true');
            }
        }

        return params;
    }

    function closeSqlModal() {
        const modal = el('sql-preview-modal');
        if (modal) modal.classList.add('hidden');
    }

    function renderSources(sources) {
        const wrap = el('sql-modal-sources');
        if (!wrap) return;
        clearElement(wrap);
        (sources || []).forEach((src) => {
            const pill = document.createElement('span');
            pill.className = 'sql-source-pill';
            pill.textContent = src;
            wrap.appendChild(pill);
        });
    }

    async function openSqlModal(btn) {
        const modal = el('sql-preview-modal');
        const titleEl = el('sql-modal-title');
        const descEl = el('sql-modal-desc');
        const codeEl = el('sql-modal-code');
        if (!modal || !titleEl || !descEl || !codeEl) return;

        titleEl.textContent = 'Loading SQL Query...';
        descEl.textContent = 'Fetching exact PostgreSQL query for this preview.';
        codeEl.textContent = '-- Loading...';
        renderSources([]);
        modal.classList.remove('hidden');

        try {
            const params = buildQueryParams(btn);
            const resp = await fetch(`/api/v2/sql-preview?${params.toString()}`);
            const data = await resp.json();
            if (!resp.ok) {
                titleEl.textContent = 'SQL Query Unavailable';
                descEl.textContent = data.detail || 'Could not load SQL preview.';
                codeEl.textContent = '-- Error loading query preview.';
                return;
            }
            titleEl.textContent = data.title || 'SQL Query Preview';
            descEl.textContent = data.description || '';
            renderSources(data.sources || []);
            codeEl.textContent = data.sql || '';
        } catch (err) {
            titleEl.textContent = 'SQL Query Unavailable';
            descEl.textContent = `Request failed: ${err.message}`;
            codeEl.textContent = '-- Error loading query preview.';
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        document.addEventListener('click', (e) => {
            const btn = e.target.closest('.btn-sql-view');
            if (btn && btn.dataset.sqlPreview) {
                openSqlModal(btn);
            }
        });

        el('sql-modal-close')?.addEventListener('click', closeSqlModal);
        el('sql-modal-done')?.addEventListener('click', closeSqlModal);
        el('sql-preview-modal')?.addEventListener('click', (e) => {
            if (e.target === el('sql-preview-modal')) closeSqlModal();
        });
        document.addEventListener('keydown', (e) => {
            const modal = el('sql-preview-modal');
            if (e.key === 'Escape' && modal && !modal.classList.contains('hidden')) {
                closeSqlModal();
            }
        });

        el('sql-modal-copy')?.addEventListener('click', async () => {
            const codeEl = el('sql-modal-code');
            const copyBtn = el('sql-modal-copy');
            if (!codeEl || !copyBtn) return;
            try {
                await navigator.clipboard.writeText(codeEl.textContent || '');
                const prev = copyBtn.textContent;
                copyBtn.textContent = 'Copied!';
                window.setTimeout(() => { copyBtn.textContent = prev; }, 1600);
            } catch (err) {
                copyBtn.textContent = 'Copy Failed';
                window.setTimeout(() => { copyBtn.textContent = 'Copy SQL'; }, 1600);
            }
        });
    });
})(window, document);
