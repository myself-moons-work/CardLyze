/**
 * TMS Reports & Archive Hub Frontend Controller.
 * 
 * Strict CSP & Hygiene Standards:
 * - 0 inline event handlers
 * - 0 inline style attributes or setAttribute('style')
 * - 0 eval or new Function
 * - 0 innerHTML assignments (pure createElement and textContent)
 * - Safe Blob URL download handling
 */

(function (window, document) {
    'use strict';

    // State Variables
    let overviewData = null;
    let currentWatchlistFilter = 'breached';
    let currentArchiveCardFilter = 'all';
    let currentArchiveDateFilter = '';
    let lastBatchTargetDate = '';

    // DOM Elements
    const notificationBanner = document.getElementById('notification-banner');
    const notificationMessage = document.getElementById('notification-message');
    const notificationIcon = document.getElementById('notification-icon');
    const notificationDismiss = document.getElementById('notification-dismiss');

    const hubSimDate = document.getElementById('hub-sim-date');
    const hubSimCard = document.getElementById('hub-sim-card');
    const hubBtnRunBatch = document.getElementById('hub-btn-run-batch');
    const hubBtnRunBatchLabel = document.getElementById('hub-btn-run-batch-label');
    const hubBatchSpinner = document.getElementById('hub-batch-spinner');
    const hubBatchProgressText = document.getElementById('hub-batch-progress-text');

    // System Clock Control elements
    const clockModeBadge = document.getElementById('clock-mode-badge');
    const clockStatusDesc = document.getElementById('clock-status-desc');
    const clockSimDate = document.getElementById('clock-sim-date');
    const clockAutoAdvance = document.getElementById('clock-auto-advance');
    const btnClockApply = document.getElementById('btn-clock-apply');
    const btnClockPresent = document.getElementById('btn-clock-present');
    const clockStorageStatus = document.getElementById('clock-storage-status');

    // Monthly / Date-Range Upload elements
    const batchUploadCard = document.getElementById('batch-upload-card');
    const batchUploadFrom = document.getElementById('batch-upload-from');
    const batchUploadTo = document.getElementById('batch-upload-to');
    const batchUploadDropzone = document.getElementById('batch-upload-dropzone');
    const batchUploadFileInput = document.getElementById('batch-upload-file-input');
    const batchUploadFileLabel = document.getElementById('batch-upload-file-label');
    const btnBatchUploadSubmit = document.getElementById('btn-batch-upload-submit');
    const batchUploadHint = document.getElementById('batch-upload-hint');
    const batchUploadProgress = document.getElementById('batch-upload-progress');
    const batchUploadProgressText = document.getElementById('batch-upload-progress-text');
    const batchUploadSummary = document.getElementById('batch-upload-summary');
    let selectedBatchFile = null;

    const filterBreached = document.getElementById('filter-breached');
    const filterEmerging = document.getElementById('filter-emerging');
    const filterAll = document.getElementById('filter-all');
    const cumulativeWatchlistTbody = document.getElementById('cumulative-watchlist-tbody');

    const archiveCardFilter = document.getElementById('archive-card-filter');
    const archiveDateFilter = document.getElementById('archive-date-filter');
    const btnArchiveClearFilters = document.getElementById('btn-archive-clear-filters');
    const btnRefreshArchive = document.getElementById('btn-refresh-archive');
    const dailyArchiveTbody = document.getElementById('daily-archive-tbody');

    // Modal elements
    const reportModal = document.getElementById('report-modal');
    const modalTitle = document.getElementById('modal-title');
    const modalSubtitle = document.getElementById('modal-subtitle');
    const modalBody = document.getElementById('modal-body');
    const btnModalClose = document.getElementById('btn-modal-close');
    const btnModalDismiss = document.getElementById('btn-modal-dismiss');
    const btnModalDownload = document.getElementById('btn-modal-download');

    // Batch Result Modal elements
    const batchResultModal = document.getElementById('batch-result-modal');
    const batchModalDuration = document.getElementById('batch-modal-duration');
    const batchModalSubtitle = document.getElementById('batch-modal-subtitle');
    const batchModalBody = document.getElementById('batch-modal-body');
    const btnBatchModalClose = document.getElementById('btn-batch-modal-close');
    const btnBatchModalDismiss = document.getElementById('btn-batch-modal-dismiss');
    const btnBatchViewArchive = document.getElementById('btn-batch-view-archive');

    let currentModalDownloadUrl = '';
    let currentModalDownloadFilename = '';

    // --- Notification Helpers ---
    function showNotification(type, message) {
        if (!notificationBanner) return;
        notificationBanner.className = 'notification-banner ' + type;
        if (notificationMessage) {
            notificationMessage.textContent = message;
        }
        if (notificationIcon) {
            notificationIcon.textContent = type === 'error' ? '✕' : (type === 'success' ? '✓' : 'i');
        }
    }

    if (notificationDismiss) {
        notificationDismiss.addEventListener('click', () => {
            if (notificationBanner) notificationBanner.className = 'notification-banner hidden';
        });
    }

    function formatBytes(bytes) {
        if (!bytes || bytes === 0) return '0 B';
        const k = 1024;
        const sizes = ['B', 'KB', 'MB', 'GB'];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return parseFloat((bytes / Math.pow(k, i)).toFixed(1)) + ' ' + sizes[i];
    }

    // --- Modal Management ---
    function closeModal() {
        if (reportModal) {
            reportModal.classList.add('hidden');
        }
    }

    function closeBatchModal() {
        if (batchResultModal) {
            batchResultModal.classList.add('hidden');
        }
    }

    if (btnModalClose) btnModalClose.addEventListener('click', closeModal);
    if (btnModalDismiss) btnModalDismiss.addEventListener('click', closeModal);
    if (reportModal) {
        reportModal.addEventListener('click', (e) => {
            if (e.target === reportModal) closeModal();
        });
    }

    if (btnBatchModalClose) btnBatchModalClose.addEventListener('click', closeBatchModal);
    if (btnBatchModalDismiss) btnBatchModalDismiss.addEventListener('click', closeBatchModal);
    if (batchResultModal) {
        batchResultModal.addEventListener('click', (e) => {
            if (e.target === batchResultModal) closeBatchModal();
        });
    }

    if (btnBatchViewArchive) {
        btnBatchViewArchive.addEventListener('click', () => {
            closeBatchModal();
            if (lastBatchTargetDate) {
                currentArchiveDateFilter = lastBatchTargetDate;
                if (archiveDateFilter) archiveDateFilter.value = lastBatchTargetDate;
                renderDailyArchive();
            }
            const archiveSection = document.getElementById('section-reports-archive');
            if (archiveSection) {
                archiveSection.scrollIntoView({ behavior: 'smooth' });
            }
        });
    }

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            if (reportModal && !reportModal.classList.contains('hidden')) {
                closeModal();
            }
            if (batchResultModal && !batchResultModal.classList.contains('hidden')) {
                closeBatchModal();
            }
        }
    });

    if (btnModalDownload) {
        btnModalDownload.addEventListener('click', () => {
            if (currentModalDownloadUrl) {
                const a = document.createElement('a');
                a.href = currentModalDownloadUrl;
                a.setAttribute('download', currentModalDownloadFilename || 'report.xlsx');
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
            }
        });
    }

    function openModalForReport(rep) {
        if (!rep) return;

        const cardUpper = (rep.card || 'REPORT').toUpperCase();
        const dateStr = rep.date || '--';

        if (modalTitle) {
            modalTitle.textContent = `${cardUpper} - Daily Report Details (${dateStr})`;
        }

        if (modalSubtitle) {
            modalSubtitle.textContent = rep.is_clean
                ? 'Status: Clean Day (0 Flagged Transactions)'
                : `${rep.flagged_transactions_count} Flagged Transactions | ${rep.flagged_individuals_count} Individual(s) | USD $${Number(rep.total_usd_volume || 0).toLocaleString()}`;
        }

        if (btnModalDownload) {
            if (!rep.is_clean) {
                btnModalDownload.classList.remove('hidden');
                currentModalDownloadUrl = `/api/task1/automated/download/daily/${encodeURIComponent(rep.filename)}`;
                currentModalDownloadFilename = rep.filename;
            } else {
                btnModalDownload.classList.add('hidden');
                currentModalDownloadUrl = '';
                currentModalDownloadFilename = '';
            }
        }

        if (modalBody) {
            while (modalBody.firstChild) {
                modalBody.removeChild(modalBody.firstChild);
            }

            if (rep.is_clean) {
                const cleanBox = document.createElement('div');
                cleanBox.className = 'clean-state-box';

                const icon = document.createElement('div');
                icon.className = 'clean-state-icon';
                icon.textContent = '✅';
                cleanBox.appendChild(icon);

                const title = document.createElement('h4');
                title.className = 'clean-state-title';
                title.textContent = 'No High-Risk Transactions Found';
                cleanBox.appendChild(title);

                const desc = document.createElement('p');
                desc.className = 'clean-state-desc';
                desc.textContent = `All accounts on ${dateStr} operated within normal parameters. No individuals breached the threshold (Frequency > 3 and Volume > $1,500 on ATM MCCs). No download is necessary.`;
                cleanBox.appendChild(desc);

                modalBody.appendChild(cleanBox);
            } else {
                const alerts = rep.alerts || [];
                const tableWrapper = document.createElement('div');
                tableWrapper.className = 'table-container';

                const table = document.createElement('table');
                table.className = 'table-human';

                const thead = document.createElement('thead');
                const headRow = document.createElement('tr');
                ['Account Number', 'Individual Name', 'Date', 'ATM Frequency', 'Total USD Vol', 'Alert Count'].forEach(h => {
                    const th = document.createElement('th');
                    th.textContent = h;
                    headRow.appendChild(th);
                });
                thead.appendChild(headRow);
                table.appendChild(thead);

                const tbody = document.createElement('tbody');
                alerts.forEach(a => {
                    const tr = document.createElement('tr');

                    // Account
                    const tdAcct = document.createElement('td');
                    const code = document.createElement('code');
                    code.textContent = a.account_number || '';
                    tdAcct.appendChild(code);
                    tr.appendChild(tdAcct);

                    // Name
                    const tdName = document.createElement('td');
                    tdName.textContent = a.individual_name || 'N/A';
                    tr.appendChild(tdName);

                    // Date
                    const tdDate = document.createElement('td');
                    tdDate.textContent = a.alert_date || dateStr;
                    tr.appendChild(tdDate);

                    // Frequency
                    const tdFreq = document.createElement('td');
                    const freqBadge = document.createElement('span');
                    freqBadge.className = 'badge badge-warning';
                    freqBadge.textContent = `${a.transaction_frequency || 0} Tx`;
                    tdFreq.appendChild(freqBadge);
                    tr.appendChild(tdFreq);

                    // Total USD
                    const tdUsd = document.createElement('td');
                    tdUsd.textContent = `$${Number(a.total_usd_equivalent || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
                    tr.appendChild(tdUsd);

                    // Alert Count
                    const tdAlertCount = document.createElement('td');
                    const alertBadge = document.createElement('span');
                    alertBadge.className = 'badge badge-danger';
                    alertBadge.textContent = `+${a.alert_count || 1} Alert`;
                    tdAlertCount.appendChild(alertBadge);
                    tr.appendChild(tdAlertCount);

                    tbody.appendChild(tr);
                });
                table.appendChild(tbody);
                tableWrapper.appendChild(table);
                modalBody.appendChild(tableWrapper);
            }
        }

        if (reportModal) {
            reportModal.classList.remove('hidden');
        }
    }

    // --- Batch Execution Result Modal Popup ---
    function openBatchResultModal(res, targetDate) {
        if (!batchResultModal || !res) return;
        lastBatchTargetDate = targetDate;

        if (batchModalSubtitle) {
            batchModalSubtitle.textContent = `Target Monitoring Date: ${targetDate}`;
        }
        if (batchModalDuration) {
            const dur = res.duration_seconds !== undefined ? `${res.duration_seconds}s` : '0.4s';
            batchModalDuration.textContent = `⚡ Executed in ${dur}`;
        }

        if (batchModalBody) {
            while (batchModalBody.firstChild) {
                batchModalBody.removeChild(batchModalBody.firstChild);
            }

            const cardsData = res.cards || {};
            const cardKeys = Object.keys(cardsData);

            let totalVolume = 0;
            let totalAtmTx = 0;
            cardKeys.forEach(k => {
                const c = cardsData[k];
                totalVolume += Number(c.total_usd_volume || 0);
                totalAtmTx += Number(c.total_atm_transactions || 0);
            });

            // 1. High-Level KPI Summary Cards
            const kpiGrid = document.createElement('div');
            kpiGrid.className = 'batch-kpi-grid';

            const kpis = [
                {
                    label: 'Target Date',
                    val: targetDate,
                    sub: 'Automated Detection Window',
                    statusClass: ''
                },
                {
                    label: 'Flagged Individuals',
                    val: String(res.total_flagged_individuals || 0),
                    sub: (res.total_flagged_individuals || 0) > 0 ? 'High-Risk ATM Breach' : 'Clean (Within Limits)',
                    statusClass: (res.total_flagged_individuals || 0) > 0 ? 'danger' : 'success'
                },
                {
                    label: 'Flagged USD Volume',
                    val: `$${Number(totalVolume).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
                    sub: 'Total Flagged Value',
                    statusClass: totalVolume > 0 ? 'danger' : ''
                },
                {
                    label: 'Cumulative Dossiers',
                    val: String(res.total_cumulative_reports || 0),
                    sub: '3+ Consecutive Days (Back-to-Back)',
                    statusClass: (res.total_cumulative_reports || 0) > 0 ? 'danger' : ''
                }
            ];

            kpis.forEach(item => {
                const cardEl = document.createElement('div');
                cardEl.className = 'batch-kpi-card';

                const labelEl = document.createElement('span');
                labelEl.className = 'batch-kpi-label';
                labelEl.textContent = item.label;
                cardEl.appendChild(labelEl);

                const valEl = document.createElement('span');
                valEl.className = 'batch-kpi-value' + (item.statusClass ? ' ' + item.statusClass : '');
                valEl.textContent = item.val;
                cardEl.appendChild(valEl);

                const subEl = document.createElement('span');
                subEl.className = 'batch-kpi-sub';
                subEl.textContent = item.sub;
                cardEl.appendChild(subEl);

                kpiGrid.appendChild(cardEl);
            });

            batchModalBody.appendChild(kpiGrid);

            // 2. Card Scheme Breakdown Table Header
            const breakdownTitle = document.createElement('h4');
            breakdownTitle.className = 'batch-modal-section-title';
            breakdownTitle.textContent = 'Card Scheme Breakdown & Generated Workbooks';
            batchModalBody.appendChild(breakdownTitle);

            // 3. Breakdown Table
            const tableWrap = document.createElement('div');
            tableWrap.className = 'table-container';

            const table = document.createElement('table');
            table.className = 'table-human';

            const thead = document.createElement('thead');
            const headTr = document.createElement('tr');
            ['Card Scheme', 'Status', 'Flagged Accounts', 'Flagged Tx', 'USD Volume', 'Dossiers', 'Actions'].forEach(h => {
                const th = document.createElement('th');
                th.textContent = h;
                headTr.appendChild(th);
            });
            thead.appendChild(headTr);
            table.appendChild(thead);

            const tbody = document.createElement('tbody');
            cardKeys.forEach(k => {
                const c = cardsData[k];
                const tr = document.createElement('tr');

                // Card
                const tdCard = document.createElement('td');
                const cardBadge = document.createElement('span');
                cardBadge.className = 'batch-card-badge';
                cardBadge.textContent = (c.card_key || k).toUpperCase();
                tdCard.appendChild(cardBadge);
                tr.appendChild(tdCard);

                // Status
                const tdStatus = document.createElement('td');
                const statusBadge = document.createElement('span');
                if (c.is_clean) {
                    statusBadge.className = 'badge badge-success';
                    statusBadge.textContent = '✓ Clean Day';
                } else {
                    statusBadge.className = 'badge badge-danger';
                    statusBadge.textContent = '⚠️ Flagged';
                }
                tdStatus.appendChild(statusBadge);
                tr.appendChild(tdStatus);

                // Flagged Accounts
                const tdAcc = document.createElement('td');
                tdAcc.textContent = String(c.flagged_individuals_count || 0);
                tr.appendChild(tdAcc);

                // Flagged Tx
                const tdTx = document.createElement('td');
                tdTx.textContent = String(c.flagged_transactions_count || 0);
                tr.appendChild(tdTx);

                // Volume
                const tdVol = document.createElement('td');
                tdVol.textContent = `$${Number(c.total_usd_volume || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
                tr.appendChild(tdVol);

                // Cumulative dossiers
                const tdDos = document.createElement('td');
                const dosCount = c.cumulative_breached_count || 0;
                if (dosCount > 0) {
                    const dosBadge = document.createElement('span');
                    dosBadge.className = 'badge badge-danger';
                    dosBadge.textContent = `+${dosCount} New`;
                    tdDos.appendChild(dosBadge);
                } else {
                    tdDos.textContent = '0';
                }
                tr.appendChild(tdDos);

                // Actions
                const tdAction = document.createElement('td');
                const actionGroup = document.createElement('div');
                actionGroup.className = 'hub-downloads-group';

                if (c.daily_report_filename) {
                    if (!c.is_clean) {
                        const btnView = document.createElement('button');
                        btnView.type = 'button';
                        btnView.className = 'btn btn-outline btn-sm';
                        btnView.textContent = '🔍 View';
                        btnView.addEventListener('click', () => {
                            closeBatchModal();
                            openModalForReport({
                                card: (c.card_key || k).toUpperCase(),
                                date: targetDate,
                                is_clean: false,
                                flagged_transactions_count: c.flagged_transactions_count,
                                flagged_individuals_count: c.flagged_individuals_count,
                                total_usd_volume: c.total_usd_volume,
                                alerts: c.alerts || [],
                                filename: c.daily_report_filename
                            });
                        });
                        actionGroup.appendChild(btnView);
                    }

                    const btnDown = document.createElement('a');
                    btnDown.className = 'btn btn-sm ' + (c.is_clean ? 'btn-outline' : 'btn-primary');
                    btnDown.textContent = c.is_clean ? '⬇ Empty (.xlsx)' : '⬇ Download';
                    btnDown.href = `/api/task1/automated/download/daily/${encodeURIComponent(c.daily_report_filename)}`;
                    btnDown.setAttribute('download', c.daily_report_filename);
                    actionGroup.appendChild(btnDown);
                }

                tdAction.appendChild(actionGroup);
                tr.appendChild(tdAction);

                tbody.appendChild(tr);
            });

            table.appendChild(tbody);
            tableWrap.appendChild(table);
            batchModalBody.appendChild(tableWrap);

            // 4. Storage Note / Cloud sync
            const noteEl = document.createElement('div');
            noteEl.className = 'batch-modal-note';
            const noteIcon = document.createElement('span');
            noteIcon.textContent = '💡';
            noteEl.appendChild(noteIcon);

            const noteText = document.createElement('span');
            let hasS3 = false;
            cardKeys.forEach(k => {
                if (cardsData[k] && cardsData[k].s3_uri) hasS3 = true;
            });

            if (hasS3) {
                noteText.textContent = 'Idempotent batch complete. Daily workbooks and alert ledgers were synchronized with S3 cloud storage.';
            } else {
                noteText.textContent = 'Idempotent batch complete. Alert counts updated in ledger; reports stored in /day_output_files.';
            }
            noteEl.appendChild(noteText);
            batchModalBody.appendChild(noteEl);
        }

        batchResultModal.classList.remove('hidden');
    }

    function computeMaxConsecutiveStreak(flaggedDates) {
        if (!Array.isArray(flaggedDates) || flaggedDates.length === 0) return 0;
        const parsed = Array.from(new Set(
            flaggedDates
                .map(d => String(d || '').trim().slice(0, 10))
                .filter(d => /^\d{4}-\d{2}-\d{2}$/.test(d))
        )).sort();
        if (parsed.length === 0) return 0;
        let maxStreak = 1;
        let curr = 1;
        for (let i = 1; i < parsed.length; i++) {
            const prevMs = Date.parse(parsed[i - 1] + 'T00:00:00Z');
            const currMs = Date.parse(parsed[i] + 'T00:00:00Z');
            const diffDays = Math.round((currMs - prevMs) / 86400000);
            if (diffDays === 1) {
                curr += 1;
                if (curr > maxStreak) maxStreak = curr;
            } else {
                curr = 1;
            }
        }
        return maxStreak;
    }

    // --- Render Cumulative Watchlist ---
    function renderCumulativeWatchlist() {
        if (!cumulativeWatchlistTbody) return;

        while (cumulativeWatchlistTbody.firstChild) {
            cumulativeWatchlistTbody.removeChild(cumulativeWatchlistTbody.firstChild);
        }

        const summary = (overviewData && overviewData.ledger_summary) || {};
        const accounts = summary.top_flagged_accounts || [];
        const threshold = (overviewData && overviewData.cumulative_threshold) || 3;

        const getMaxStreak = (acc) => (
            typeof acc.max_consecutive_streak === 'number'
                ? acc.max_consecutive_streak
                : computeMaxConsecutiveStreak(acc.flagged_dates)
        );

        let filtered = [];
        if (currentWatchlistFilter === 'breached') {
            filtered = accounts.filter(acc => getMaxStreak(acc) >= threshold);
        } else if (currentWatchlistFilter === 'emerging') {
            filtered = accounts.filter(acc => getMaxStreak(acc) < threshold);
        } else {
            filtered = accounts;
        }

        if (filtered.length === 0) {
            const tr = document.createElement('tr');
            const td = document.createElement('td');
            td.colSpan = 7;
            td.className = 'hub-table-empty';
            td.textContent = currentWatchlistFilter === 'breached'
                ? 'No accounts currently meet or exceed the 3+ consecutive alert days (back-to-back) threshold.'
                : 'No tracked accounts found for this filter.';
            tr.appendChild(td);
            cumulativeWatchlistTbody.appendChild(tr);
            return;
        }

        filtered.forEach(acc => {
            const tr = document.createElement('tr');

            // Card
            const tdCard = document.createElement('td');
            tdCard.textContent = (acc.card_key || '').toUpperCase();
            tr.appendChild(tdCard);

            // Account
            const tdAcct = document.createElement('td');
            const code = document.createElement('code');
            code.textContent = acc.account_number || '';
            tdAcct.appendChild(code);
            tr.appendChild(tdAcct);

            // Name
            const tdName = document.createElement('td');
            tdName.textContent = acc.individual_name || 'N/A';
            tr.appendChild(tdName);

            // Consecutive Streak & Total Alerts
            const tdAlerts = document.createElement('td');
            const badge = document.createElement('span');
            const count = acc.cumulative_alerts || 0;
            const maxStreak = getMaxStreak(acc);
            badge.className = maxStreak >= threshold ? 'badge badge-danger' : 'badge badge-warning';
            badge.textContent = `${maxStreak} Consec. (${count} Total)`;
            tdAlerts.appendChild(badge);
            tr.appendChild(tdAlerts);

            // Flagged Dates
            const tdDates = document.createElement('td');
            tdDates.textContent = (acc.flagged_dates || []).join(', ');
            tr.appendChild(tdDates);

            // Last Flagged
            const tdLast = document.createElement('td');
            tdLast.textContent = acc.last_flagged_date || '';
            tr.appendChild(tdLast);

            // Action
            const tdAction = document.createElement('td');
            if (acc.cumulative_report_file) {
                const a = document.createElement('a');
                a.className = 'btn btn-primary btn-sm';
                a.textContent = '📥 Full History Dossier (.xlsx)';
                a.href = `/api/task1/automated/download/cumulative/${encodeURIComponent(acc.cumulative_report_file)}`;
                a.setAttribute('download', acc.cumulative_report_file);
                tdAction.appendChild(a);
            } else {
                const span = document.createElement('span');
                span.className = 'badge badge-muted';
                span.textContent = `Under Threshold (< ${threshold} Consec.)`;
                tdAction.appendChild(span);
            }
            tr.appendChild(tdAction);

            cumulativeWatchlistTbody.appendChild(tr);
        });
    }

    // --- Render Daily Reports Archive ---
    function renderDailyArchive() {
        if (!dailyArchiveTbody) return;

        while (dailyArchiveTbody.firstChild) {
            dailyArchiveTbody.removeChild(dailyArchiveTbody.firstChild);
        }

        const reports = (overviewData && overviewData.recent_daily_reports) || [];
        let filtered = reports;
        if (currentArchiveCardFilter !== 'all') {
            filtered = filtered.filter(r => (r.card || '').toUpperCase() === currentArchiveCardFilter.toUpperCase());
        }
        if (currentArchiveDateFilter) {
            filtered = filtered.filter(r => (r.date || '') === currentArchiveDateFilter);
        }

        if (filtered.length === 0) {
            const tr = document.createElement('tr');
            const td = document.createElement('td');
            td.colSpan = 7;
            td.className = 'hub-table-empty';

            const emptyMsg = document.createElement('p');
            emptyMsg.className = 'archive-empty-text';
            if (currentArchiveDateFilter && currentArchiveCardFilter !== 'all') {
                emptyMsg.textContent = `No generated report found for ${currentArchiveCardFilter} on ${currentArchiveDateFilter}.`;
            } else if (currentArchiveDateFilter) {
                emptyMsg.textContent = `No generated daily reports found for ${currentArchiveDateFilter}.`;
            } else if (currentArchiveCardFilter !== 'all') {
                emptyMsg.textContent = `No generated daily reports found for ${currentArchiveCardFilter}.`;
            } else {
                emptyMsg.textContent = 'No generated daily reports found matching filter.';
            }
            td.appendChild(emptyMsg);

            if (currentArchiveDateFilter) {
                const quickRunBtn = document.createElement('button');
                quickRunBtn.type = 'button';
                quickRunBtn.className = 'btn btn-primary btn-sm archive-quick-generate-btn';
                quickRunBtn.textContent = `▶ Generate Batch for ${currentArchiveDateFilter}`;
                quickRunBtn.addEventListener('click', () => {
                    if (hubSimDate) hubSimDate.value = currentArchiveDateFilter;
                    const simSection = document.getElementById('section-batch-simulator');
                    if (simSection) {
                        simSection.scrollIntoView({ behavior: 'smooth' });
                    }
                    if (hubBtnRunBatch) hubBtnRunBatch.focus();
                });
                td.appendChild(quickRunBtn);
            }

            tr.appendChild(td);
            dailyArchiveTbody.appendChild(tr);
            return;
        }

        filtered.forEach(rep => {
            const tr = document.createElement('tr');

            // Card
            const tdCard = document.createElement('td');
            tdCard.textContent = rep.card || 'VISA';
            tr.appendChild(tdCard);

            // Date
            const tdDate = document.createElement('td');
            tdDate.textContent = rep.date || '';
            tr.appendChild(tdDate);

            // Status & Flagged Count
            const tdStatus = document.createElement('td');
            const badge = document.createElement('span');
            if (rep.is_clean) {
                badge.className = 'badge badge-success';
                badge.textContent = '✓ Clean Day (0 Flagged)';
            } else {
                badge.className = 'badge badge-danger';
                badge.textContent = `⚠️ ${rep.flagged_transactions_count} Flagged Tx (${rep.flagged_individuals_count} Indiv)`;
            }
            tdStatus.appendChild(badge);
            tr.appendChild(tdStatus);

            // Total Volume
            const tdVol = document.createElement('td');
            tdVol.textContent = `$${Number(rep.total_usd_volume || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
            tr.appendChild(tdVol);

            // File Size
            const tdSize = document.createElement('td');
            tdSize.textContent = formatBytes(rep.size_bytes);
            tr.appendChild(tdSize);

            // Generated At
            const tdTime = document.createElement('td');
            tdTime.textContent = rep.generated_at || rep.modified_at || '';
            tr.appendChild(tdTime);

            // Actions: View & Download
            const tdAction = document.createElement('td');
            const actionGroup = document.createElement('div');
            actionGroup.className = 'hub-downloads-group';

            const btnView = document.createElement('button');
            btnView.type = 'button';
            btnView.className = 'btn btn-outline btn-sm';
            btnView.textContent = '🔍 View';
            btnView.addEventListener('click', () => {
                openModalForReport(rep);
            });
            actionGroup.appendChild(btnView);

            const btnDown = document.createElement('a');
            btnDown.className = 'btn btn-sm ' + (rep.is_clean ? 'btn-outline' : 'btn-primary');
            btnDown.textContent = rep.is_clean ? '⬇ Empty (.xlsx)' : '⬇ Download';
            btnDown.href = `/api/task1/automated/download/daily/${encodeURIComponent(rep.filename)}`;
            btnDown.setAttribute('download', rep.filename);
            actionGroup.appendChild(btnDown);

            tdAction.appendChild(actionGroup);
            tr.appendChild(tdAction);

            dailyArchiveTbody.appendChild(tr);
        });
    }

    function renderClockStatus(data) {
        if (!data) return;
        const clk = data.clock_status || {};
        const isSim = clk.mode === 'simulated';
        const effToday = clk.effective_current_date || '--';
        const targetYest = clk.target_yesterday_date || data.calendar_yesterday_date || '--';
        const realToday = clk.real_today || '--';

        if (clockModeBadge) {
            clockModeBadge.textContent = isSim ? 'Simulated Clock' : 'Live Present Day';
        }
        if (clockStatusDesc) {
            clockStatusDesc.textContent = isSim
                ? `System thinks Today is ${effToday} (Real Today: ${realToday}) -> Automated cron & startup catch-up process previous day ${targetYest}.`
                : `Running on live Present Day (${effToday}) -> Automated cron checks previous day ${targetYest}.`;
        }
        if (clockSimDate && effToday !== '--') {
            clockSimDate.value = effToday;
        }
        if (clockAutoAdvance && typeof clk.auto_advance === 'boolean') {
            clockAutoAdvance.checked = isSim ? clk.auto_advance : true;
        }
        if (clockStorageStatus) {
            const storageText = data.s3_enabled
                ? `Cloud Archival: S3 Enabled (${data.s3_endpoint || 'AWS S3'})`
                : 'Cloud Archival: Local Disk (set CARDLYZE_STORAGE_BACKEND=s3 for LocalStack / Mock S3)';
            const advanceText = isSim
                ? (clk.auto_advance ? `Auto-advance anchored at ${clk.simulate_anchor_date}` : 'Pinned date (auto-advance off)')
                : 'Default Present Day mode';
            clockStorageStatus.textContent = `${advanceText} • ${storageText}`;
        }
    }

    // --- Load Overview Data ---
    async function loadReportsHubData() {
        try {
            const resp = await fetch('/api/task1/automated/overview');
            if (!resp.ok) return;
            const data = await resp.json();
            overviewData = data;

            if (hubSimDate && !hubSimDate.value && data.yesterday_date) {
                hubSimDate.value = data.yesterday_date;
            }

            renderClockStatus(data);
            renderCumulativeWatchlist();
            renderDailyArchive();
        } catch (e) {
            console.warn('Failed to load reports overview:', e);
        }
    }

    // Watchlist Filter Tab handlers
    function setupWatchlistFilters() {
        const filters = [
            { el: filterBreached, mode: 'breached' },
            { el: filterEmerging, mode: 'emerging' },
            { el: filterAll, mode: 'all' },
        ];

        filters.forEach(({ el, mode }) => {
            if (!el) return;
            el.addEventListener('click', () => {
                currentWatchlistFilter = mode;
                filters.forEach(f => {
                    if (f.el) {
                        f.el.classList.toggle('active', f.mode === mode);
                        f.el.setAttribute('aria-selected', f.mode === mode ? 'true' : 'false');
                    }
                });
                renderCumulativeWatchlist();
            });
        });
    }

    // Archive Filter Handlers
    if (archiveCardFilter) {
        archiveCardFilter.addEventListener('change', () => {
            currentArchiveCardFilter = archiveCardFilter.value;
            renderDailyArchive();
        });
    }

    if (archiveDateFilter) {
        archiveDateFilter.addEventListener('change', () => {
            currentArchiveDateFilter = archiveDateFilter.value.trim();
            renderDailyArchive();
        });
    }

    if (btnArchiveClearFilters) {
        btnArchiveClearFilters.addEventListener('click', () => {
            currentArchiveCardFilter = 'all';
            currentArchiveDateFilter = '';
            if (archiveCardFilter) archiveCardFilter.value = 'all';
            if (archiveDateFilter) archiveDateFilter.value = '';
            renderDailyArchive();
        });
    }

    if (btnRefreshArchive) {
        btnRefreshArchive.addEventListener('click', () => {
            loadReportsHubData();
        });
    }

    // Batch Runner Handler
    if (hubBtnRunBatch) {
        hubBtnRunBatch.addEventListener('click', async () => {
            const dateVal = hubSimDate ? hubSimDate.value.trim() : '';
            if (!dateVal) {
                showNotification('error', 'Please select a date to simulate batch run.');
                return;
            }

            const cardChoice = hubSimCard ? hubSimCard.value : 'all';
            const cardsPayload = cardChoice === 'all' ? ['visa', 'pinelabs', 'vegapay'] : [cardChoice];

            const startedAt = Date.now();
            const updateProgressText = () => {
                if (!hubBatchProgressText) return;
                const elapsedSec = Math.floor((Date.now() - startedAt) / 1000);
                hubBatchProgressText.textContent = `Generating daily report & updating cumulative dossiers for ${dateVal} (${cardChoice.toUpperCase()})... ${elapsedSec}s elapsed (please wait, large PineLabs history scans can take ~1 min).`;
            };

            if (hubBatchSpinner) hubBatchSpinner.classList.remove('hidden');
            if (hubBtnRunBatchLabel) hubBtnRunBatchLabel.textContent = '⏳ Generating Report...';
            hubBtnRunBatch.disabled = true;
            updateProgressText();
            const elapsedTimer = window.setInterval(updateProgressText, 1000);

            try {
                const resp = await fetch('/api/task1/automated/run-batch', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ target_date: dateVal, cards: cardsPayload })
                });

                if (!resp.ok) {
                    const err = await resp.json();
                    throw new Error(err.detail || 'Batch execution failed');
                }

                const res = await resp.json();

                // 1. Open prominent pop-up modal
                openBatchResultModal(res, dateVal);

                // 2. Also show persistent banner notification
                showNotification(
                    'success',
                    `Batch executed for ${dateVal}! Flagged Individuals: ${res.total_flagged_individuals}, Cumulative Dossiers Generated: ${res.total_cumulative_reports}`
                );

                // 3. Refresh archive & dashboard overview data
                await loadReportsHubData();

            } catch (err) {
                showNotification('error', 'Batch simulation error: ' + err.message);
            } finally {
                window.clearInterval(elapsedTimer);
                if (hubBatchSpinner) hubBatchSpinner.classList.add('hidden');
                if (hubBtnRunBatchLabel) hubBtnRunBatchLabel.textContent = '▶ Run Report Now';
                hubBtnRunBatch.disabled = false;
            }
        });
    }

    // --- Monthly / Date-Range Batch Upload Handler ---
    function setBatchUploadFile(file) {
        if (!file) return;
        if (!file.name.toLowerCase().endsWith('.xlsx')) {
            showNotification('error', 'Only Excel workbooks (.xlsx) are supported.');
            return;
        }
        selectedBatchFile = file;
        if (batchUploadFileLabel) {
            batchUploadFileLabel.textContent = `Selected: ${file.name} (${formatBytes(file.size)})`;
        }
        if (btnBatchUploadSubmit) {
            btnBatchUploadSubmit.disabled = false;
        }
        if (batchUploadHint) {
            batchUploadHint.textContent = `Ready to ingest ${file.name} for ${(batchUploadCard ? batchUploadCard.value : 'visa').toUpperCase()}.`;
        }
    }

    function renderBatchUploadSummary(res) {
        if (!batchUploadSummary || !res) return;
        while (batchUploadSummary.firstChild) {
            batchUploadSummary.removeChild(batchUploadSummary.firstChild);
        }

        const title = document.createElement('h4');
        title.className = 'batch-upload-summary-title';
        const dates = res.dates_processed || [];
        const rangeLabel = dates.length > 0
            ? `${dates[0]} to ${dates[dates.length - 1]}`
            : 'No matching dates';
        title.textContent = `✓ Batch Ingestion Complete (${String(res.card_key || '').toUpperCase()} • ${rangeLabel} • ${res.duration_seconds || 0}s)`;
        batchUploadSummary.appendChild(title);

        const kpiGrid = document.createElement('div');
        kpiGrid.className = 'batch-kpi-grid';

        const cards = [
            { label: 'Dates Processed', val: String(res.total_dates_processed || 0), sub: `${res.total_rows_ingested || 0} rows ingested`, cls: '' },
            { label: 'Flagged Individuals (Day-Alerts)', val: String(res.total_flagged_individuals || 0), sub: `${res.unique_flagged_accounts || 0} unique account(s)`, cls: (res.total_flagged_individuals || 0) > 0 ? 'danger' : 'success' },
            { label: 'Flagged Transactions', val: String(res.total_flagged_transactions || 0), sub: `$${Number(res.total_usd_volume || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} USD`, cls: (res.total_flagged_transactions || 0) > 0 ? 'danger' : '' },
            { label: 'Cumulative Dossiers', val: String(res.total_cumulative_reports || 0), sub: '3+ Consecutive Days (Back-to-Back)', cls: (res.total_cumulative_reports || 0) > 0 ? 'danger' : '' }
        ];

        cards.forEach(item => {
            const cardEl = document.createElement('div');
            cardEl.className = 'batch-kpi-card';

            const lbl = document.createElement('span');
            lbl.className = 'batch-kpi-label';
            lbl.textContent = item.label;
            cardEl.appendChild(lbl);

            const val = document.createElement('span');
            val.className = 'batch-kpi-value' + (item.cls ? ' ' + item.cls : '');
            val.textContent = item.val;
            cardEl.appendChild(val);

            const sub = document.createElement('span');
            sub.className = 'batch-kpi-sub';
            sub.textContent = item.sub;
            cardEl.appendChild(sub);

            kpiGrid.appendChild(cardEl);
        });

        batchUploadSummary.appendChild(kpiGrid);
        batchUploadSummary.classList.remove('hidden');
    }

    if (batchUploadDropzone && batchUploadFileInput) {
        batchUploadDropzone.addEventListener('click', () => batchUploadFileInput.click());
        batchUploadDropzone.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                batchUploadFileInput.click();
            }
        });
        batchUploadDropzone.addEventListener('dragover', (e) => {
            e.preventDefault();
            batchUploadDropzone.classList.add('dragover');
        });
        batchUploadDropzone.addEventListener('dragleave', () => {
            batchUploadDropzone.classList.remove('dragover');
        });
        batchUploadDropzone.addEventListener('drop', (e) => {
            e.preventDefault();
            batchUploadDropzone.classList.remove('dragover');
            if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length > 0) {
                setBatchUploadFile(e.dataTransfer.files[0]);
            }
        });
        batchUploadFileInput.addEventListener('change', () => {
            if (batchUploadFileInput.files && batchUploadFileInput.files.length > 0) {
                setBatchUploadFile(batchUploadFileInput.files[0]);
            }
        });
    }

    if (btnBatchUploadSubmit) {
        btnBatchUploadSubmit.addEventListener('click', async () => {
            if (!selectedBatchFile) {
                showNotification('error', 'Please choose a .xlsx file first.');
                return;
            }
            const cardKey = batchUploadCard ? batchUploadCard.value : 'visa';
            const fromVal = batchUploadFrom ? batchUploadFrom.value.trim() : '';
            const toVal = batchUploadTo ? batchUploadTo.value.trim() : '';

            if (fromVal && toVal && fromVal > toVal) {
                showNotification('error', 'From Date cannot be after To Date.');
                return;
            }

            const params = new URLSearchParams();
            if (fromVal) params.set('from_date', fromVal);
            if (toVal) params.set('to_date', toVal);
            const qs = params.toString() ? `?${params.toString()}` : '';

            btnBatchUploadSubmit.disabled = true;
            if (batchUploadProgress) batchUploadProgress.classList.remove('hidden');
            if (batchUploadProgressText) {
                batchUploadProgressText.textContent = `Uploading ${selectedBatchFile.name} (${cardKey.toUpperCase()}) and scanning dates chronologically...`;
            }
            if (batchUploadSummary) batchUploadSummary.classList.add('hidden');

            try {
                const sessionId = await window.CardLyze.initSession();
                const resp = await fetch(`/api/task1/automated/${encodeURIComponent(cardKey)}/upload-batch${qs}`, {
                    method: 'POST',
                    headers: {
                        'X-Session-Id': sessionId,
                        'X-Filename': selectedBatchFile.name
                    },
                    body: selectedBatchFile
                });

                if (!resp.ok) {
                    const errData = await resp.json().catch(() => ({}));
                    throw new Error(errData.detail || `Batch upload failed (HTTP ${resp.status})`);
                }

                const res = await resp.json();
                renderBatchUploadSummary(res);
                showNotification(
                    'success',
                    `Ingested ${res.total_dates_processed} day(s) for ${cardKey.toUpperCase()}: ${res.total_flagged_individuals} day-alert(s), ${res.total_cumulative_reports} cumulative dossier(s).`
                );
                await loadReportsHubData();
            } catch (err) {
                showNotification('error', 'Batch upload error: ' + err.message);
            } finally {
                if (batchUploadProgress) batchUploadProgress.classList.add('hidden');
                btnBatchUploadSubmit.disabled = !selectedBatchFile;
            }
        });
    }

    async function applySystemClock(currentDateVal, autoAdvanceVal) {
        if (btnClockApply) btnClockApply.disabled = true;
        if (btnClockPresent) btnClockPresent.disabled = true;
        try {
            const resp = await fetch('/api/task1/automated/clock', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    current_date: currentDateVal,
                    auto_advance: autoAdvanceVal,
                    run_catchup: true
                })
            });
            if (!resp.ok) {
                const err = await resp.json().catch(() => ({}));
                throw new Error(err.detail || 'Failed to update system clock');
            }
            const res = await resp.json();
            showNotification(
                'success',
                res.mode === 'simulated'
                    ? `System Current Day set to ${res.effective_current_date} -> processed/checked previous day ${res.target_yesterday_date}.`
                    : `System Clock reset to Present Day (${res.effective_current_date}) -> checked previous day ${res.target_yesterday_date}.`
            );
            await loadReportsHubData();
        } catch (err) {
            showNotification('error', 'Clock update failed: ' + err.message);
        } finally {
            if (btnClockApply) btnClockApply.disabled = false;
            if (btnClockPresent) btnClockPresent.disabled = false;
        }
    }

    if (btnClockApply) {
        btnClockApply.addEventListener('click', () => {
            const val = clockSimDate ? clockSimDate.value.trim() : '';
            if (!val) {
                showNotification('error', 'Please select a date to set as System Current Day.');
                return;
            }
            const autoAdv = clockAutoAdvance ? clockAutoAdvance.checked : true;
            applySystemClock(val, autoAdv);
        });
    }

    if (btnClockPresent) {
        btnClockPresent.addEventListener('click', () => {
            applySystemClock('present', false);
        });
    }

    // Initialize on DOM ready
    window.addEventListener('DOMContentLoaded', () => {
        setupWatchlistFilters();
        loadReportsHubData();
        window.CardLyze.initSession().catch(err => {
            showNotification('error', 'Could not initialize session: ' + err.message);
        });
    });

})(window, document);

