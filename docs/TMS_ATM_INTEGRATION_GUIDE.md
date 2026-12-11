# CardLyze TMS-ATM — Current Status & Integration Handoff Guide

This document summarizes the current implementation status of the **TMS-ATM High-Risk Transaction Monitoring Logic** in CardLyze and details all components prepared for production integration by engineering, database, and operations leadership.

---

> **Currency Alert (PineLabs & Vegapay):** We do **not** process or convert non-USD transactions in PineLabs and Vegapay. Only rows where `Billing Currency = 'USD'` are included in ATM monitoring and alert calculations; all other currencies are skipped.

---

## 1. Executive Summary

CardLyze implements the end-to-end **TMS-ATM Daily & Cumulative Monitoring Pipeline** across all three card providers (**VISA**, **PineLabs**, and **Vegapay**):

- **Core Detection Engine**: Complete and verified in Python (`app/services/task1.py`) with matching standalone T-SQL scripts (`task_1/tms_atm_task1_queries.sql`).
- **Automated Daily & Cumulative Reporting**: Complete (`app/services/report_engine.py`, `app/services/alert_ledger.py`, `app/services/scheduler.py`, `app/report_runner.py`).
- **Web Dashboard & Archive Hub**: Complete (`app/static/task1.html`, `app/static/reports.html`, `app/routers/task1.py`).
- **Integration Adapters**: Pre-built Repository Pattern (`SQLDatabaseProvider` for AWS RDS MS SQL Server in `app/services/data_provider.py`) and Cloud Archival (`S3StorageManager` for AWS S3 in `app/services/s3_storage.py`), currently running in offline simulation mode (`CARDLYZE_DATA_PROVIDER=file`, `CARDLYZE_STORAGE_BACKEND=local`) until production RDS credentials/VPN and S3 IAM access are provisioned.

---

## 2. Requirement Traceability (`TMS_ATM_Requirement_Doc.docx` -> Implementation)

| Requirement / Todo | Status | Implementation Location | Verification |
|---|---|---|---|
| Extract previous 1 day Spend data across 3 card providers (VISA, PineLabs, Vegapay) | **Complete** | `app/services/data_provider.py` (`FileSimulationProvider`, `SQLDatabaseProvider`), `app/services/report_engine.py` | `tests/test_automated_reporting.py` |
| Filter by high-risk ATM MCCs (`6011`, `6010`, `6050`, `6051`) | **Complete** | `ATM_HIGH_RISK_MCCS` & `extract_mcc_code_series()` in `app/services/task1.py`; T-SQL `WHERE` filters in `task_1/tms_atm_task1_queries.sql` | `tests/test_task1.py` |
| Identify unique individuals via equivalent account columns | **Complete** | VISA: `spacct`; PineLabs: `Wallet Number`; Vegapay: `Account Number` (`data_dictionary/EQUIVALENT_COLUMNS_AND_MAPPINGS.md`) | `tests/test_task1.py` |
| Flag when `transaction_frequency > 3` AND `total USD equivalent > $1500` on transaction date | **Complete** | `run_task1_tms_atm()` in `app/services/task1.py`; `HAVING COUNT(*) > 3 AND SUM(usd_amount) > 1500.00` in T-SQL | `tests/test_task1.py` |
| `+1 Alert` with date noted + unmodified full transaction export per flagged individual | **Complete** | `Alerts Summary` + `Flagged Transactions` sheets in `TMSReportEngine`; per-account CSV/XLSX endpoints in `app/routers/task1.py` | `tests/test_task1.py`, `tests/test_automated_reporting.py` |
| Equivalent column mapping & data dictionaries across all 3 feeds | **Complete** | `data_dictionary/EQUIVALENT_COLUMNS_AND_MAPPINGS.md` + provider dictionaries (`VISA`, `PineLabs`, `Vegapay`) | Cross-checked in `app/cards.py` |
| Daily scheduled execution + catch-up for missed runs | **Complete** | `ReportScheduler` (`app/services/scheduler.py`, default 12:15 AM IST + boot catch-up) & `app/report_runner.py` CLI | `tests/test_automated_reporting.py` |
| Multi-day cumulative pattern detection & full history dossier | **Complete** | `AlertLedger` (`app/services/alert_ledger.py`, idempotent JSON tracking + `compute_consecutive_streaks`) + 3-sheet dossier when `max_consecutive_streak >= 3` (back-to-back days) | `tests/test_automated_reporting.py` |
| Executive dashboard & extractable reports UI | **Complete** | `/task1.html` (Daily ATM Monitor + Ad-hoc Workbench) & `/reports.html` (Monthly/Range `.xlsx` Batch Upload + Consecutive Watchlist + Full Archive + Batch Runner) | `tests/test_task1.py`, `tests/test_phase3.py` |

---

## 3. How the TMS-ATM Pipeline Works

```
[Data Source: FileSimulationProvider OR SQLDatabaseProvider (AWS RDS MS SQL)]
        │
        ▼  get_daily_transactions(card, target_date)
[Rule Engine: run_task1_tms_atm()]
  1. Normalize cardholder transaction date:
     • VISA: spdate (DDMMYYYY, 8-digit zero-padded)
     • PineLabs: Transaction Date (DD/MM/YYYY HH:MM:SS)
     • Vegapay: Transaction Date (DD-MM-YYYY)
  2. Filter ATM MCCs: 6011, 6010, 6050, 6051
  3. Group by individual key (spacct / Wallet Number / Account Number)
  4. Flag if frequency > 3 AND SUM(ABS(usd_amount)) > $1,500.00
        │
        ├──► Daily Workbook: daily_report_{card}_{YYYY-MM-DD}.xlsx
        │    • Sheet 1: Alerts Summary
        │    • Sheet 2: Flagged Transactions (100% unmodified original columns)
        │
        ▼  record_daily_alerts() (Idempotent per card:account + date)
[Persistent Alert Ledger: report_generation/alert_ledger.json]
        │
        ├── If max_consecutive_streak >= 3 back-to-back days (configurable):
        │   ▼  get_individual_history(card, account_number)  # aggregates input_files/ first
        │   Cumulative Dossier: cumulative_{card}_{acct}_{YYYY-MM-DD}.xlsx
        │   • Sheet 1: Dossier Overview
        │   • Sheet 2: Alert Milestones (per-day frequency & USD totals)
        │   • Sheet 3: Full Transaction History (all dates & all MCCs)
        │
        ▼  (Optional, when CARDLYZE_STORAGE_BACKEND=s3)
[Cloud Archival: S3StorageManager -> AWS S3 / LocalStack / Mock S3]
```

---

## 4. What Has Been Prepared for Higher-Up Integration

### A. Database Integration Layer (AWS RDS MS SQL Server)
1. **Repository Abstraction (`app/services/data_provider.py`)**:
   - The reporting engine (`TMSReportEngine`) and API router (`app/routers/task1.py`) never hardcode Excel file reads—they call `get_data_provider()`, which switches cleanly between `FileSimulationProvider` (`file`) and `SQLDatabaseProvider` (`sql`) via `CARDLYZE_DATA_PROVIDER`.
2. **Pre-Built SQLAlchemy + pyodbc Connector (`SQLDatabaseProvider`)**:
   - Implemented in `app/services/data_provider.py` with connection string builder for MS SQL Server (`ODBC Driver 17 for SQL Server`, configurable via `CARDLYZE_DB_*` env vars) and optional driver dependency file `requirements-db.txt`.
3. **Standalone Production T-SQL Scripts (`task_1/tms_atm_task1_queries.sql`)**:
   - Ready-to-run parameterized queries (Queries 1A/1B for `[dbo].[visa_spend]`, 2A/2B for `[dbo].[pinelabs_spend]`, 3A/3B for `[dbo].[vegapay_spend]`) supporting both full daily batch (`@IndividualAccount = NULL`) and single-account extraction, documented line-by-line in `task_1/SQL_QUERIES_EXPLAINED.md`.

### B. Cloud Storage & Archival Layer (AWS S3)
1. **S3 Storage Adapter (`app/services/s3_storage.py`)**:
   - Uploads daily reports to `s3://<bucket>/daily_reports/{card}/{date}/{filename}`.
   - Uploads cumulative dossiers to `s3://<bucket>/cumulative_reports/{card}/{account}/{filename}`.
   - Backs up `alert_ledger.json` to `s3://<bucket>/metadata/alert_ledger.json` (`sync_ledger_to_s3`).
   - Supports cost/bandwidth control via `CARDLYZE_S3_SAVE_CLEAN_REPORTS=0` (skip 0-alert daily uploads).
2. **Offline Verification Tooling**:
   - Unit-tested via `botocore.stub.Stubber` (`tests/test_s3_storage.py`).
   - Docker LocalStack profile (`docker compose --profile cloud-mock up`) and zero-dependency Python mock server (`tools/mock_s3_server.py`).

### C. Deployment, Scheduling & Configuration
1. **Configuration & `.env` Support (`app/config.py`, `.env.example`)**:
   - Automatic `.env` loader with documented template `.env.example` covering server binding, thresholds, timezone, scheduler flags, DB credentials, and S3 settings.
2. **Containerization (`Dockerfile`, `docker-compose.yml`)**:
   - Python 3.12-slim single-worker container with healthcheck and host volume mounts for generated reports and ledger persistence.
3. **Dual Execution Modes**:
   - **Web App + In-Process Scheduler**: `uvicorn app.main:app --workers 1` runs `ReportScheduler` daily at `00:15` (`Asia/Kolkata`) with automatic boot catch-up if offline past midnight.
   - **External Cron / Airflow / Batch CLI**: `python -m app.report_runner --yesterday` (plus `--date`, `--backfill-from/--backfill-to`, `--cards`, `--json`).

---

## 5. Production Cutover Checklist (Items Needed from Leadership / Infra / DBA)

| # | Area | Action / Input Required | Current State in Repo |
|---|---|---|---|
| 1 | **AWS RDS Access** | Provision OpenVPN access, RDS hostname/port, database name, and read-only SQL user credentials (`CARDLYZE_DB_*`). | `SQLDatabaseProvider` implemented; not yet live-tested against RDS. |
| 2 | **MS SQL Table & Column Alignment** | Confirm production table names (`[dbo].[visa_spend]`, `[dbo].[pinelabs_spend]`, `[dbo].[vegapay_spend]`) and column data types match `task_1/tms_atm_task1_queries.sql`. | Tested in file simulation; T-SQL uses `COALESCE(TRY_CONVERT(...))` for safe date parsing. |
| 3 | **IMPORTANT: Multi-Currency USD Normalization (PineLabs & Vegapay)** | **Foreign ATM spend on USD wallets (`Billing Currency == 'USD'`)** is already converted by the processor into `Billing Amount` from `Transaction Amount` (`Transaction Currency`). However, for **non-USD billing wallets** (`Billing Currency` = `GBP`, `EUR`, etc.), neither `task1.py` nor `tms_atm_task1_queries.sql` checks `Billing Currency`, `Conversion Rate`, `Settlement Amount`/`Settlement Currency`, or `Posted Transaction Wallet Amount`/`Posted Wallet Currency`—they sum `ABS(Billing Amount)` raw against `1500.00`. Confirm whether non-USD wallets are in ATM scope and require FX conversion before production cutover. | Unlike VISA (`spmusa`), PineLabs & Vegapay lack an always-USD column. Flagged in `README.md`, `SPEC.md`, `EQUIVALENT_COLUMNS_AND_MAPPINGS.md`, and `SQL_QUERIES_EXPLAINED.md`. |
| 4 | **Cumulative Threshold Definition** | Confirm whether cumulative dossier should trigger at **3 or more consecutive back-to-back** alert days (`>= 3`, current code & UI) or strictly **more than 3** (`> 3`). | `AlertLedger` triggers at `max_consecutive_streak >= 3` (`CARDLYZE_CUMULATIVE_ALERT_THRESHOLD=3`, evaluated via `datetime.date.fromisoformat`). |
| 5 | **Docker SQL Driver Setup** | If deploying in Docker with `CARDLYZE_DATA_PROVIDER=sql`, add `unixodbc`, Microsoft ODBC Driver 17/18, and `pip install -r requirements-db.txt` to `Dockerfile`. | `requirements-db.txt` is separate so base image stays lightweight for `file` mode. |
| 6 | **AWS S3 Provisioning & Ledger Sync** | Provide target S3 bucket & IAM role/keys if enabling `CARDLYZE_STORAGE_BACKEND=s3`. Note: on container replacement with ephemeral disk, wire `s3_storage.sync_ledger_from_s3()` on boot and update download endpoints if reading directly from S3 instead of local disk. | `sync_ledger_from_s3()` helper is implemented in `app/services/s3_storage.py`; UI downloads currently stream from local `DAY_OUTPUT_DIR` / `CUMULATIVE_OUTPUT_DIR`. |
| 7 | **Enterprise Auth / Reverse Proxy** | Place CardLyze behind an authenticated internal HTTPS reverse proxy (application itself has no user login). | Loopback binding enforced by default unless `ALLOW_NON_LOOPBACK=1`. |
