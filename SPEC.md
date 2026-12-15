# CardLyze Specification & Architecture Guide

## 1. Product Overview
**CardLyze V2** is a SQL-first financial surveillance and analyst triage platform for monitoring credit and prepaid card transactions across **VISA**, **PineLabs**, and **Vegapay**.

> **Version 2 Architecture & Integration Spec**: See [`docs/CARDLYZE_V2_ENRICHED_SQL_ARCHITECTURE.md`](docs/CARDLYZE_V2_ENRICHED_SQL_ARCHITECTURE.md) and [`sql/v2_schema.sql`](sql/v2_schema.sql) for the full PostgreSQL enriched-view design, `Card Pack Id` PineLabs mapping, `USD VALUE` multi-currency coverage, analyst verification workflow, and in-memory export architecture.

Active V2 modules in [`app/static/v2.html`](app/static/v2.html) (backed by [`app/routers/v2.py`](app/routers/v2.py) and [`app/services/v2_tms.py`](app/services/v2_tms.py)):
1. **TMS Monitoring**:
   - **Alerts & Verification**: Active unverified flagged cardholder-days (`v_active_daily_flags`), one-click analyst `Yes`/`No` + `Remark` verification modal (`cardholder_verification` + `cardholder_verification_audit`), and Slide-Over History Drawer.
   - **Flagged Transactions**: Individual ATM withdrawals (`6010/6011/6050/6051`) behind active alerts with MCC filtering, `Verify`, and `History` drawer.
   - **Customer Lookup**: Search across `v_unified_transactions` by Name, PAN, Account, or `Card Pack Id`, opening the query-first Slide-Over History Drawer.
   - **Watchlist & Verified**: 3+ consecutive back-to-back flagged days watchlist and Verified Cardholders directory.
   - **Cron & SQL Proof**: Live SQL parity verification (`v_unified_transactions` vs `tms_daily_flags`), single-date/backfill IST cron trigger with execution result summary, and recent run log.
2. **SQL Showcase (`TMS Logic SQL Queries`)**: Copy-paste-ready standalone PostgreSQL queries for VISA, PineLabs, Vegapay, unified cron upsert, and streak watchlist.
3. **System Architecture (`Data Flow & Schema`)**: Visual entity-interaction diagram showing all source tables, state/audit tables, and SQL views.

---

## 2. Technology Stack & Operational Constraints
- **Backend**:
  - Python 3.11+ (tested on Python 3.12)
  - **FastAPI** & **Starlette**: Asynchronous web framework, lifespan scheduler management, and static file serving.
  - **Uvicorn**: ASGI web server running with a **single worker process (`--workers 1`)**.
    > *Why single worker?* Interactive upload sessions and datasets reside strictly in-memory (`SessionStore`). Running a single worker guarantees all HTTP requests route to the same process memory space without needing Redis or external session stores, and avoids duplicate background scheduler instances.
  - **Pandas**, **openpyxl**, **xlsxwriter**, **python-calamine**: In-memory Excel parsing (`python-calamine` with `openpyxl` fallback) and streaming/buffered export.
  - **psycopg[binary]**: PostgreSQL 17/19 driver for CardLyze V2 SQL-first queries and bulk `COPY` loading.
  - **tzdata**: Timezone database support (`Asia/Kolkata` default).
  - **boto3**: AWS S3 / LocalStack cloud archival adapter.
  - **sqlalchemy** & **pyodbc** *(optional, `requirements-db.txt`)*: AWS RDS MS SQL Server connectivity (`CARDLYZE_DATA_PROVIDER=sql`).
  - **Pytest** & **HTTPX**: Automated test suite (`tests/`).
- **Frontend**:
  - Plain HTML5, CSS3, and vanilla JavaScript (ES6+), served via FastAPI `StaticFiles`.
  - **Zero build steps, zero external CDNs, zero third-party JS libraries, and zero external web fonts or telemetry**.
- **Network & Binding**:
  - Binds to `127.0.0.1` by default (`ALLOW_NON_LOOPBACK=0` refuses non-loopback hosts unless explicitly overridden, e.g., inside Docker).
  - Designed to operate locally or behind an authenticated enterprise HTTPS reverse proxy / VPN.

---

## 3. Privacy & Security Rules

Card transaction datasets contain sensitive financial and personal details. CardLyze enforces two distinct data-handling scopes:

### 3.1 Zero Disk Persistence (Interactive Sessions)
- Interactive uploads (`/api/task1/{card_key}/upload`) are processed strictly in RAM using `io.BytesIO` buffers and Pandas DataFrames.
- **No multipart form spooling**: Multipart parsers (`python-multipart` / `SpooledTemporaryFile`) are not used. Files are streamed as raw binary request bodies via `request.stream()` (`read_limited_body`), with filename passed in `X-Filename`.
- Uploads exceeding `MAX_UPLOAD_SIZE_BYTES` (default 50 MB) abort immediately with HTTP 413.

### 3.2 Controlled Audit-Trailed Output (Automated TMS-ATM Engine)
- Automated and on-demand batch execution (`TMSReportEngine`) writes structured output workbooks and ledger state strictly to designated report directories (`report_generation/day_output_files/`, `report_generation/cumulative_output_files/`, `report_generation/alert_ledger.json`) or optionally archives them to AWS S3 (`CARDLYZE_STORAGE_BACKEND=s3`).

### 3.3 Ephemeral In-Memory Session Store
- Interactive session data (`task1`, `analysis` dicts) is held in `SessionStore` (`app/store.py`) keyed by `secrets.token_urlsafe(32)`.
- **Client Storage Constraint**: The browser retains the session token only in a JavaScript runtime variable (`app/static/js/common.js`), never in `localStorage`, `sessionStorage`, cookies, or `IndexedDB`.
- Tokens are sent via the `X-Session-Id` HTTP header.
- **Session Limits**:
  - **Idle TTL**: 30 minutes (`1800` seconds, configurable via `CARDLYZE_SESSION_TTL_SECONDS`).
  - **Concurrency Cap**: Default `2` concurrent sessions in `app/config.py` (`MAX_SESSIONS` / `CARDLYZE_MAX_CONCURRENT_SESSIONS`), returning HTTP 503 when full, plus semaphore limits (`1` parallel parse, `1` parallel export) for local 6 GB RAM safety.
  - **Wipe & Sweeper**: Explicit `DELETE /api/session` drops DataFrame references; an async background sweeper purges expired sessions every 60 seconds.

### 3.4 Zero Data Leakage in Logs and URLs
- Error messages and logs report metadata (card key, byte count, row count, duration, column names, or structural date shapes) and never echo raw cell values or account numbers.
- Transaction data is never passed in URL query strings for uploads/processing (except optional `account_number` query parameter when filtering an already-authorized session's flagged export).

### 3.5 Mandatory HTTP Security Headers
Every HTTP response carries (`app/security.py`):
```http
Cache-Control: no-store
Referrer-Policy: no-referrer
X-Content-Type-Options: nosniff
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:;
```

---

## 4. Card Schema Definitions & TMS-ATM Field Mapping

Core schemas are defined in [`app/cards.py`](app/cards.py) (single source of truth for expected columns, typing, padding, and country derivation):

| Card Source | Expected Columns | TMS Monitoring Date Column | Unique Individual Key | USD Amount Column | MCC Column |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **VISA** | 29 | `spdate` (`DDMMYYYY`, 8-digit zero-padded; fallback `spbusd`) | `spacct` (`spname` for display) | `spmusa` | `spmcat` |
| **PineLabs** | 68 | `Transaction Date` (`DD/MM/YYYY HH:MM:SS`, `DD/MM/YYYY`; fallback `Value Date`) | `Wallet Number` (`Device Number` for display) | `Billing Amount` | `mcc` (leading 4 digits extracted) |
| **Vegapay** | 61 | `Transaction Date` (`DD-MM-YYYY`; fallback `Business Date`) | `Account Number` (`Card Holder Name` for display) | `Billing Amount` | `MCC` |

### Date Parsing Rules
- Pandas automatic date-format guessing (`pd.to_datetime` without `format=`) is prohibited across the codebase and enforced by `tests/test_date_parsing.py`.
- Known null tokens (`"-"`, `""`, whitespace, `"NaT"`, etc.) are treated as blanks without parse failure warnings.

> **Non-USD Currency Handling (PineLabs & Vegapay)**:
> - **VISA** provides an explicit USD equivalent column (`spmusa`) for all transactions (`SPTRN$` / `sptrcc`).
> - **PineLabs** and **Vegapay** do not have a dedicated always-USD column in V1. `app/services/task1.py` **excludes all non-USD transactions** and processes only rows where `Billing Currency == 'USD'` (summing `ABS(Billing Amount)` against `1500.00`). (V2 uses the enriched `USD VALUE` column across all currencies.)
> - All generated Excel reports (`Currency Notice` sheet / row) and the web UI (`/`, `/task1.html`, `/reports.html`) display a clear notice that non-USD transactions are skipped for PineLabs and Vegapay.

---

## 5. API Endpoints Overview

### Core & Session Endpoints (`app/main.py`)
- `GET /api/health`: Healthcheck returning `{"status": "ok"}`.
- `POST /api/session`: Initializes an in-memory session (`201`, or `503` if capacity reached).
- `DELETE /api/session`: Wipes session datasets and invalidates the session token.

### Task 1: Interactive TMS-ATM Workbench (`app/routers/task1.py`)
- `POST /api/task1/{card_key}/upload`: Streams raw headered `.xlsx` bytes into session, validates row-1 column headers, and extracts distinct available monitoring dates.
- `POST /api/task1/{card_key}/load-sample`: Loads bundled local dataset (when present) for single-user verification.
- `GET /api/task1/dates`: Lists distinct monitoring dates in the active session dataset.
- `POST /api/task1/{card_key}/detect`: Executes `run_task1_tms_atm` for `target_date` (ATM MCCs `6011`, `6010`, `6050`, `6051`; `frequency > 3` and `total USD > $1,500`) and returns alert summaries + unmodified preview rows.
- `GET /api/task1/export-csv`: Streams unmodified flagged transactions (all or filtered by `account_number`) as UTF-8 BOM CSV.
- `GET /api/task1/export-excel`: Streams unmodified flagged transactions (all or filtered by `account_number`) as in-memory `.xlsx`.
- `GET /api/task1/export-alerts-csv`: Streams the alert summary list as CSV.

### Task 1: Automated Reporting & Watchlist Hub (`app/routers/task1.py`)
- `GET /api/task1/automated/overview`: Returns active monitored day status (optional `?target_date=`, else `SIMULATE_DATE`, else yesterday with fallback to the latest active report date/month), per-provider metrics, monthly summary, all daily/cumulative report lists, and full `AlertLedger` summary.
- `POST /api/task1/automated/{card_key}/upload-batch`: Streams a monthly/date-range `.xlsx` workbook (headered or exact-column headerless) with `X-Session-Id`, `X-Filename`, and optional `from_date` / `to_date` query params; splits rows by Transaction Date into `report_generation/input_files/{card}_{YYYY-MM-DD}.xlsx` and executes `report_engine.run_daily_batch()` chronologically across all dates found.
- `GET /api/task1/automated/report-details/{filename}`: Returns structured alert rows and up to 50 sample flagged transactions for modal preview.
- `POST /api/task1/automated/run-batch`: Executes `report_engine.run_daily_batch` on demand for a given `target_date` and optional `cards` list.
- `GET /api/task1/automated/download/daily/{filename}`: Streams generated daily `.xlsx` workbook from `DAY_OUTPUT_DIR`.
- `GET /api/task1/automated/download/cumulative/{filename}`: Streams generated cumulative investigation dossier `.xlsx` from `CUMULATIVE_OUTPUT_DIR`.
- `GET /api/task1/automated/ledger`: Returns full `alert_ledger.json` state.
- `GET /api/task1/automated/clock`: Returns effective system clock mode (`present` vs `simulated`), `effective_current_date`, and `target_yesterday_date`.
- `POST /api/task1/automated/clock`: Sets `CARDLYZE_SIMULATE_CURRENT_DATE` (with optional `auto_advance` anchor) or resets to `present`, optionally running catch-up.
- `GET /api/task1/automated/s3-status`: Checks AWS S3 / LocalStack / Mock S3 bucket connectivity and object count.

---

## 6. Frontend Architecture & CSP Compliance
- **Strict Content-Security-Policy**: Zero inline `<script>`, zero inline `onclick` / event handlers, zero inline `<style>` or `style="..."` attributes, and zero `innerHTML` assignments in JS (`createElement` + `textContent` only, enforced by `tests/test_phase3.py`).
- **Reusable DataTable (`app/static/js/common.js`)**: Independent scrolling container (`max-height ~60vh`), sticky header and first column, server-side pagination, column visibility picker, density toggle, and row detail slide-over panel.
- **Session Lifecycle**: Sessions are created lazily on first upload (`window.CardLyze.initSession()`) and wiped on page unload via `navigator.sendBeacon` / `fetch(..., { keepalive: true })`.
