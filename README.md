# CardLyze — High-Risk Transaction Monitoring & Report Platform

CardLyze is a secure, privacy-first financial intelligence web platform, automated reporting engine, and SQL/Cloud integration toolkit for debit and credit card transactions across **VISA**, **PineLabs**, and **Vegapay**.

It provides the **TMS-ATM Automated Monitoring & Cumulative Watchlist Engine**: automated daily ATM cash-out pattern detection, persistent multi-day alert tracking, full-history investigation dossiers, a report archive hub, an interactive in-memory alert workbench, and verified MS SQL Server (T-SQL) + AWS S3 integration layers.

---

## Architecture Overview

```
                      ┌──────────────────────────────────────────────┐
                      │              TMS Web Dashboard               │
                      │  • Daily ATM Monitor (/task1.html)           │
                      │  • Reports & Archive Hub (/reports.html)     │
                      └──────────────────────┬───────────────────────┘
                                             │ REST API
                                             ▼
                      ┌──────────────────────────────────────────────┐
                      │       FastAPI Backend & Async Lifecycle      │
                      │  • Strict Security Headers & CSP             │
                      │  • Background Scheduler (12:15 AM + Catchup) │
                      │  • Ephemeral In-Memory SessionStore          │
                      └──────────────────────┬───────────────────────┘
                                             │
                                             ▼
                      ┌──────────────────────────────────────────────┐
                      │         TMS Report & Alert Engine            │
                      │  • ATM Rules (Freq > 3 & Vol > $1,500 USD)   │
                      │  • Idempotent Alert Ledger (3+ Day Watchlist)│
                      │  • Full-History Investigation Dossiers       │
                      └──────────────────────┬───────────────────────┘
                                             │
        ┌────────────────────────────────────┴───────────────────────────────┐
        ▼                                                                    ▼
┌───────────────────────────────┐      ┌──────────────────────────────────┐
│ Data Access Repository Layer  │      │ Storage & Archival Layer         │
│ • FileSimulationProvider      │      │ • Local Disk (day/ & cumulative/)│
│   (Local Excel Simulation)    │      │ • S3StorageManager (AWS S3 /     │
│ • SQLDatabaseProvider         │      │   LocalStack / Mock S3 Server)   │
│   (AWS RDS MS SQL Server)     │      └──────────────────────────────────┘
└───────────────────────────────┘
```

---

## Current Status & Integration Readiness (TMS-ATM)

CardLyze's TMS-ATM logic is **complete and verified in offline simulation mode**, with production **AWS RDS MS SQL Server** and **AWS S3** integration adapters pre-built and ready for environment cutover.

- **Implemented & Verified**:
  - Cross-provider ATM detection rule engine (`app/services/task1.py`) for VISA, PineLabs, and Vegapay.
  - Automated daily report generation (`app/services/report_engine.py`), idempotent multi-day `AlertLedger` (`app/services/alert_ledger.py`), and 3+ day cumulative full-history dossier generation.
  - Background daily scheduler with startup backfill (`app/services/scheduler.py`) and standalone CLI/cron runner (`app/report_runner.py`).
  - Executive Daily ATM Monitor UI (`app/static/task1.html`), Reports & Archive Hub (`app/static/reports.html`), and REST endpoints (`app/routers/task1.py`).
  - Production T-SQL scripts (`task_1/tms_atm_task1_queries.sql`) and line-by-line documentation (`task_1/SQL_QUERIES_EXPLAINED.md`).
  - Repository abstraction (`app/services/data_provider.py`) with `FileSimulationProvider` and `SQLDatabaseProvider`.
  - Cloud archival adapter (`app/services/s3_storage.py`) tested with `botocore` stubbing, Docker LocalStack profile, and `tools/mock_s3_server.py`.
- **Pending Infrastructure Inputs for Production Cutover**:
  - AWS RDS MS SQL Server endpoint, VPN access, and read-only DB credentials (to validate `SQLDatabaseProvider` live).
  - Confirmation of production MS SQL table/column schemas against `[dbo].[visa_spend]`, `[dbo].[pinelabs_spend]`, and `[dbo].[vegapay_spend]`.
  - Confirmation of PineLabs/Vegapay multi-currency `Billing Amount` handling for non-USD billing wallets.
  - Production AWS S3 bucket name and IAM credentials/role (if cloud archival is enabled).

For the full executive walkthrough, requirement traceability matrix, and integration playbook, see [`docs/TMS_ATM_INTEGRATION_GUIDE.md`](docs/TMS_ATM_INTEGRATION_GUIDE.md).

---

## Quick Start with Docker (Recommended)

Docker provides an isolated, out-of-the-box environment without needing to install Python or configure local environment variables.

### 1. Prerequisites
- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows / macOS / Linux)

### 2. Launch the Application
From the repository root:

```bash
docker compose up --build
```

### 3. Open the Application
Navigate to the web platform in your browser:
- **Home**: [http://localhost:8000/](http://localhost:8000/)
- **Daily ATM Monitor (TMS Dashboard)**: [http://localhost:8000/task1.html](http://localhost:8000/task1.html)
- **Reports & Archive Hub**: [http://localhost:8000/reports.html](http://localhost:8000/reports.html)

> **Volume Sync**: Generated `.xlsx` reports and `alert_ledger.json` are mirrored to `./report_generation/day_output_files/`, `./report_generation/cumulative_output_files/`, and `./report_generation/alert_ledger.json`.
>
> **Note for SQL Mode in Docker**: The base `Dockerfile` installs `requirements.txt` for simulation and S3 modes. To run `CARDLYZE_DATA_PROVIDER=sql` inside Docker, install `requirements-db.txt` and the Microsoft ODBC Driver for SQL Server in the container image.

To stop the container:
```bash
docker compose down
```

---

## Local Setup (Python)

### 1. Requirements
- Python 3.11+
- Windows, macOS, or Linux

### 2. Installation
```bash
# Clone the repository
git clone https://github.com/myself-moons-work/CardLyze.git
cd CardLyze

# Create and activate virtual environment
python -m venv .venv

# On Windows (PowerShell):
.venv\Scripts\Activate.ps1
# On Linux / macOS:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 3. Run the Web Server (Single Worker)
CardLyze must run with `--workers 1` because interactive session datasets (`SessionStore`) are stored strictly in process memory (`io.BytesIO` / DataFrames) with no external Redis/disk cache.

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000 --workers 1
```

Console logs confirm scheduler initialization:
```text
INFO:     Started server process [12345]
INFO:     Waiting for application startup.
2026-11-09 10:30:00 [INFO] app.services.scheduler: TMS-ATM Automated Report Scheduler started.
2026-11-09 10:30:00 [INFO] app.services.scheduler: Next scheduled TMS-ATM report run at 2026-11-10 00:15:00 (Asia/Kolkata)...
INFO:     Application startup complete.
```

### 4. Standalone CLI / Cron Batch Runner
You can also trigger daily TMS-ATM runs outside the web UI via [`app/report_runner.py`](app/report_runner.py):

```bash
# Run automated batch for yesterday (respects CARDLYZE_SIMULATE_CURRENT_DATE or live present day)
python -m app.report_runner --yesterday

# Simulate a specific "current day" (e.g., 2026-12-02 -> processes 2026-12-01)
python -m app.report_runner --current-date 2026-12-02

# Run for a specific target date and print JSON summary
python -m app.report_runner --date 2026-10-26 --json

# Backfill a historical date range
python -m app.report_runner --backfill-from 2026-10-01 --backfill-to 2026-10-03
```

---

## TMS-ATM Business Logic & Rule Engine

### 1. Daily ATM Cash-Out Detection Rule
An individual cardholder is flagged if, within a single calendar day (grouped by each provider's cardholder transaction date):
- **ATM Merchant Category Codes (MCC)**: `6011` (Automated Cash Disbursement), `6010` (Manual Cash Disbursement), `6050` (Quasi-Cash), `6051` (Non-Financial Institutions — Foreign Currency / Money Orders).
- **ATM Transaction Frequency** `> 3` (configurable via `CARDLYZE_FREQUENCY_THRESHOLD`).
- **Total ATM Volume** `> $1,500.00` (configurable via `CARDLYZE_USD_THRESHOLD`).

#### Provider Column Mapping
| Provider | Transaction Date Column | Unique Individual Key | Display / Name Column | MCC Column | USD Amount Column |
|---|---|---|---|---|---|
| **VISA** | `spdate` (fallback `spbusd`) | `spacct` | `spname` | `spmcat` | `spmusa` |
| **PineLabs** | `Transaction Date` (fallback `Value Date`) | `Wallet Number` | `Device Number` (masked PAN) | `mcc` (prefix extracted) | `Billing Amount` |
| **Vegapay** | `Transaction Date` (fallback `Business Date`) | `Account Number` | `Card Holder Name` | `MCC` | `Billing Amount` |

Flagged transactions are extracted with **zero column modification** (`29` VISA, `68` PineLabs, or `61` Vegapay original columns preserved).

> **IMPORTANT — Non-USD Transactions for PineLabs & Vegapay**:
> - **VISA** provides a dedicated always-USD column (`spmusa`), even when `SPTRN$` / `sptrcc` is in a foreign currency.
> - **PineLabs** and **Vegapay** do **not** have an always-USD column, so both Python (`app/services/task1.py`) and T-SQL (`task_1/tms_atm_task1_queries.sql`) sum `ABS(Billing Amount)` directly against `1500.00`:
>   - **Case 1 (Foreign ATM spend on a USD-billed wallet, `Billing Currency == 'USD'`)**: Already handled accurately—the processor converts `Transaction Amount` (`Transaction Currency`) into USD and stores it in `Billing Amount`.
>   - **Case 2 (Non-USD wallet, e.g. `Billing Currency` is `GBP`, `EUR`, `CAD`)**: **Currently NOT converted to USD.** Neither Python nor T-SQL filters or FX-converts `Billing Currency` (or uses PineLabs `Settlement Amount` / `Settlement Currency` / `Conversion Rate`, or Vegapay `Posted Transaction Wallet Amount` / `Posted Wallet Currency`), so raw `Billing Amount` numbers are compared against `1500.00` as if they were USD. Confirm during production integration whether non-USD `Billing Currency` wallets are in scope and require FX rate conversion.

### 2. Cumulative Watchlist (Threshold: 3+ Consecutive Back-to-Back Days)
- Every day an individual breaches the daily ATM cash-out rule, `AlertLedger` records that date idempotently in `report_generation/alert_ledger.json` (`+1` alert per distinct flagged date, sorted chronologically) and computes `consecutive_streak` and `max_consecutive_streak` using `datetime.date.fromisoformat` (naturally handling month boundaries like `2026-11-29` -> `2026-11-30` -> `2026-12-01`).
- When an individual reaches **3 or more consecutive back-to-back alert days** (`max_consecutive_streak >= CARDLYZE_CUMULATIVE_ALERT_THRESHOLD`, default `3`), they enter the High-Risk Watchlist (3 non-consecutive gap days remain under observation without triggering a dossier).
- The engine automatically compiles a **Full History Investigation Dossier** (`cumulative_<card>_<acct>_<date>.xlsx`) with three sheets: `Dossier Overview`, `Alert Milestones`, and `Full Transaction History` (all historical transactions aggregated across `report_generation/input_files/{card}_*.xlsx`, with fallback to `data_with_headers/`).

### 3. UI Monthly / Date-Range Batch Upload & Startup Catch-Up
- In **Reports & Archive (`/reports.html`)**, analysts can upload monthly or multi-day `.xlsx` exports via the **Upload Monthly / Date-Range File (.xlsx)** card (`POST /api/task1/automated/{card_key}/upload-batch`, with optional `from_date` / `to_date` filters).
- Uploaded rows are normalized strictly by each provider's Transaction Date column (`spdate` for VISA; `Transaction Date` for PineLabs and Vegapay), split by `YYYY-MM-DD`, persisted to `report_generation/input_files/{card}_{YYYY-MM-DD}.xlsx`, and executed chronologically across all dates found.
- The background scheduler (`ReportScheduler`) executes daily at `00:15` in `Asia/Kolkata` (configurable via `CARDLYZE_REPORT_TIMEZONE` and `CARDLYZE_DAILY_RUN_DELAY_MINUTES`).
- **Startup Catch-Up**: On server boot, in `sql` mode it backfills yesterday's missing reports; in `file` mode it only backfills a card if `report_generation/input_files/{card}_{yesterday}.xlsx` exists so the archive stays strictly tied to uploaded data.
- **Dashboard Active Date**: `GET /api/task1/automated/overview` uses `?target_date=YYYY-MM-DD` if provided, else `CARDLYZE_SIMULATE_DATE`, else calendar yesterday (falling back to the latest active report date/month when no report exists for yesterday).

---

## Database Integration (AWS RDS MS SQL Server)

The application uses the repository abstraction layer in [`app/services/data_provider.py`](app/services/data_provider.py):

1. **Simulation Mode (`file`, default)**: Reads daily Excel files from `report_generation/input_files/` (`{card}_{YYYY-MM-DD}.xlsx`) and monthly history files from `data_with_headers/`.
2. **Database Mode (`sql`)**: Connects to AWS RDS MS SQL Server via SQLAlchemy and `pyodbc` (`SQLDatabaseProvider`).

To switch to direct database queries:
1. Connect to your organization VPN (e.g., OpenVPN).
2. Install optional database drivers:
   ```bash
   pip install -r requirements-db.txt
   ```
3. Set environment variables in `.env` (copied from `.env.example`) or `docker-compose.yml`:
   ```env
   CARDLYZE_DATA_PROVIDER=sql
   CARDLYZE_DB_HOST=your-rds-endpoint.amazonaws.com
   CARDLYZE_DB_PORT=1433
   CARDLYZE_DB_NAME=tms_atm_db
   CARDLYZE_DB_USER=your_db_user
   CARDLYZE_DB_PASSWORD=your_db_password
   CARDLYZE_DB_DRIVER=ODBC Driver 17 for SQL Server
   ```

The standalone T-SQL queries and schema walkthrough are located in [`task_1/tms_atm_task1_queries.sql`](task_1/tms_atm_task1_queries.sql) and [`task_1/SQL_QUERIES_EXPLAINED.md`](task_1/SQL_QUERIES_EXPLAINED.md). Cross-card column mappings are documented in [`data_dictionary/EQUIVALENT_COLUMNS_AND_MAPPINGS.md`](data_dictionary/EQUIVALENT_COLUMNS_AND_MAPPINGS.md).

---

## Cloud Storage & Local S3 Emulation

CardLyze includes an **S3 Cloud Storage Adapter** ([`app/services/s3_storage.py`](app/services/s3_storage.py)) for cloud report archival and ledger backup:

1. **Local Mode (`local`, default)**: Saves `.xlsx` spreadsheets and `alert_ledger.json` strictly to local directories.
2. **AWS S3 Mode (`s3`)**: Uploads daily reports (`s3://<bucket>/daily_reports/{card}/{date}/{filename}`), cumulative dossiers (`s3://<bucket>/cumulative_reports/{card}/{account}/{filename}`), and backs up `alert_ledger.json` (`s3://<bucket>/metadata/alert_ledger.json`).
3. **Offline S3 Testing**:
   - **Option A — LocalStack (Docker)**: Run `docker compose --profile cloud-mock up` (exposes S3 at `http://localhost:4566`).
   - **Option B — Zero-Dependency Python Mock S3 Server**: Run `python tools/mock_s3_server.py` (stores objects locally in `.s3_mock_storage/`).

Configure in `.env`:
```env
CARDLYZE_STORAGE_BACKEND=s3
CARDLYZE_S3_ENDPOINT_URL=http://localhost:4566
CARDLYZE_S3_BUCKET=cardlyze-reports
AWS_ACCESS_KEY_ID=test
AWS_SECRET_ACCESS_KEY=test
```

---

## Configuration Reference

All settings are loaded automatically from `.env` (if present) and environment variables via [`app/config.py`](app/config.py):

| Variable | Default | Description |
|---|---|---|
| `CARDLYZE_HOST` | `127.0.0.1` (`0.0.0.0` in Docker) | Host address to bind the server. |
| `CARDLYZE_PORT` | `8000` | Port to bind the server. |
| `ALLOW_NON_LOOPBACK` | `0` (`1` in Docker) | Allows non-loopback interface binding. |
| `CARDLYZE_SESSION_TTL_SECONDS` | `1800` | Idle session expiration (30 minutes). |
| `MAX_SESSIONS` / `CARDLYZE_MAX_CONCURRENT_SESSIONS` | `2` | Maximum concurrent active upload sessions. |
| `CARDLYZE_MAX_UPLOAD_SIZE_BYTES` | `52428800` (50 MB) | Maximum raw upload body size before HTTP 413 abort. |
| `CARDLYZE_REPORT_TIMEZONE` | `Asia/Kolkata` | Timezone for daily midnight calculations. |
| `CARDLYZE_DAILY_RUN_DELAY_MINUTES` | `15` | Delay in minutes after midnight for automated run (`15` = 12:15 AM). |
| `CARDLYZE_SIMULATE_CURRENT_DATE` | *Empty* (Present Day) | Optional virtual "current day" (`YYYY-MM-DD`, e.g. `2026-12-02` processes `2026-12-01`). Leave empty or `present` for live wall clock. |
| `CARDLYZE_SIMULATE_ANCHOR_DATE` | *Empty* | Optional real calendar date (`YYYY-MM-DD`) when simulation started; advances `CARDLYZE_SIMULATE_CURRENT_DATE` by +1 day per real calendar day elapsed. |
| `CARDLYZE_SIMULATE_DATE` | *Empty* | Legacy optional direct `YYYY-MM-DD` override for yesterday calculations. |
| `CARDLYZE_AUTO_SCHEDULER_ENABLED` | `1` | Enable/disable background recurring scheduler. |
| `CARDLYZE_STARTUP_CATCHUP_ENABLED` | `1` | Enable/disable backfill check on server boot. |
| `CARDLYZE_FREQUENCY_THRESHOLD` | `3` | ATM transactions per day (`> threshold`) required to trigger alert. |
| `CARDLYZE_USD_THRESHOLD` | `1500.0` | Total USD equivalent volume per day (`> threshold`) required to trigger alert. |
| `CARDLYZE_CUMULATIVE_ALERT_THRESHOLD` | `3` | Consecutive back-to-back alert days (`max_consecutive_streak >= threshold`) required to trigger full history dossier. |
| `CARDLYZE_DATA_PROVIDER` | `file` | Data provider: `file` (simulation) or `sql` (AWS RDS MS SQL Server). |
| `CARDLYZE_STORAGE_BACKEND` | `local` | Report storage destination: `local` (disk) or `s3` (AWS S3 / LocalStack). |
| `CARDLYZE_S3_BUCKET` | `cardlyze-reports` | Target AWS S3 bucket name. |
| `CARDLYZE_S3_ENDPOINT_URL` | *None* | Custom S3 endpoint URL (e.g., `http://localhost:4566`). |
| `CARDLYZE_S3_REGION` | `ap-south-1` | AWS S3 region. |
| `CARDLYZE_S3_SAVE_CLEAN_REPORTS` | `1` | Set to `0` to skip uploading clean (0-alert) daily reports to S3. |

---

## Testing

Run unit, integration, and security hygiene tests (excluding Playwright E2E and local real-data tests by default via `pytest.ini`):

```bash
# Run TMS-ATM detection & automated reporting tests
pytest tests/test_task1.py tests/test_automated_reporting.py tests/test_s3_storage.py -v

# Run security, privacy, zero-disk, and CSP hygiene tests
pytest tests/test_phase1.py tests/test_phase2.py tests/test_phase3.py -v

# Run full test suite in tests/
pytest tests -v
```

---

## Security & Privacy Model

- **Strict Content Security Policy (CSP)**: `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:;`. Zero inline event handlers, zero inline CSS `style="..."`, zero `eval()`, and zero external CDNs.
- **Zero Disk Persistence (Interactive Uploads)**: Raw-body streaming uploads (`X-Filename` + `X-Session-Id`) remain strictly in RAM (`io.BytesIO` + ephemeral `SessionStore`), with no multipart disk spooling and no browser storage (`localStorage` / `cookies` / `IndexedDB`).
- **Controlled File Output (Automated TMS Engine)**: Scheduled and on-demand TMS batch reports are written strictly to designated output directories (`report_generation/day_output_files/`, `report_generation/cumulative_output_files/`, `report_generation/alert_ledger.json`) or optionally archived to AWS S3.
- **Deployment Boundary**: CardLyze has no built-in user authentication. For multi-user or shared network deployment, place it behind your organization's authenticated HTTPS reverse proxy and VPN.
