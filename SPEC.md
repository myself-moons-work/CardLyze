# CardLyze V2 — Technical & Security Specification

## 1. Product Overview
**CardLyze V2** is a SQL-first financial surveillance and analyst triage platform for monitoring credit and prepaid card transactions across **VISA**, **PineLabs**, and **Vegapay**.

> **Architecture & SQL Blueprint**: See [`docs/CARDLYZE_V2_ENRICHED_SQL_ARCHITECTURE.md`](docs/CARDLYZE_V2_ENRICHED_SQL_ARCHITECTURE.md) and [`sql/v2_schema.sql`](sql/v2_schema.sql).

Active V2 modules in [`app/static/v2.html`](app/static/v2.html) (backed by [`app/routers/v2.py`](app/routers/v2.py) and [`app/services/tms_cron_and_queries.py`](app/services/tms_cron_and_queries.py)):
1. **TMS Monitoring**:
   - **Alerts & Verification**: Active unverified flagged cardholder-days (`v_active_daily_flags`), one-click analyst `Yes`/`No` + `Remark` verification modal (`cardholder_verification` + `cardholder_verification_audit`), and Slide-Over History Drawer.
   - **Flagged Transactions**: Individual ATM withdrawals (`6010/6011/6050/6051`) behind active alerts with MCC filtering, `Verify`, and `History` drawer.
   - **Customer Lookup**: Search across `v_unified_transactions` by Name, PAN, Account, or `Card Pack Id`, opening the query-first Slide-Over History Drawer.
   - **Watchlist & Verified**: 3+ consecutive back-to-back flagged days watchlist and Verified Cardholders directory.
   - **Cron & SQL Proof**: Live SQL parity verification (`v_unified_transactions` vs `tms_daily_flags`), single-date/backfill IST cron trigger with execution breakdown, and recent run log.
2. **SQL Showcase (`TMS Logic SQL Queries`)**: Copy-paste-ready standalone PostgreSQL queries for VISA, PineLabs, Vegapay, unified cron upsert, and streak watchlist.
3. **System Architecture (`Data Flow & Schema`)**: Visual entity-interaction diagram showing all source tables, state/audit tables, and SQL views.

---

## 2. Technology Stack & Operational Constraints
- **Backend**:
  - Python 3.11+ (tested on Python 3.12)
  - **FastAPI** & **Starlette**: Asynchronous web framework and static file serving.
  - **Uvicorn**: ASGI web server (`--workers 1`).
  - **psycopg[binary]**: PostgreSQL 17/19 driver for V2 SQL queries and bulk `COPY` loading (`app/db/load_enriched.py`).
  - **Pandas**, **python-calamine**, **xlsxwriter**: Enriched Excel ingestion and in-memory `.xlsx`/`.csv` streaming exports.
  - **Pytest**, **HTTPX**, **openpyxl**: Automated test suite (`tests/test_v2.py`).
- **Frontend**:
  - Plain HTML5, CSS3, and vanilla JavaScript (ES6+), served via FastAPI `StaticFiles`.
  - **Zero build steps, zero external CDNs, zero third-party JS libraries, and zero external web fonts or telemetry**.
- **Network & Binding**:
  - Binds to `127.0.0.1` by default (`ALLOW_NON_LOOPBACK=0` refuses non-loopback hosts unless explicitly overridden, e.g., inside Docker).

---

## 3. Privacy & Security Rules
- **No Disk / S3 Report Persistence**: V2 queries PostgreSQL directly and streams `.xlsx`/`.csv` exports strictly in memory (`StreamingResponse` over `io.BytesIO` / chunked CSV).
- **Mandatory HTTP Security Headers** (`app/security.py`):
  ```http
  Cache-Control: no-store
  Referrer-Policy: no-referrer
  X-Content-Type-Options: nosniff
  Content-Security-Policy: default-src 'self'
  ```
- **Strict CSP Hygiene**: Zero inline `<script>`, zero inline `onclick` / event handlers, zero inline `<style>` or `style="..."` attributes, zero `innerHTML`, and zero browser storage (`localStorage` / `sessionStorage` / cookies / `IndexedDB`).

---

## 4. Card Schema Definitions & TMS-ATM Field Mapping (V2 Enriched)

| Card Source | Enriched Columns | Primary Individual Key | Monitoring Date Column | USD Amount Column | MCC Column |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **VISA** (`visa_spend_view`) | 49 | `spacct` (`spname` for display) | `spdate` (7/8-digit `DDMMYYYY`; fallback `spbusd`) | `spmusa` | `spmcat` |
| **PineLabs** (`pinelabs_t2l2_view`) | 92 | `Card Pack Id` (`PAXNAME` for display) | `Transaction Date` (`DD/MM/YYYY`; fallback `Value Date`) | `USD VALUE` (all currencies) | `mcc_codes` |
| **Vegapay** (`vegapay_spend_view`) | 75 | `Account Number` (`Card Holder Name` for display) | `Transaction Date` (`DD-MM-YYYY` + regex guard; fallback `Business Date`) | `USD VALUE` (all currencies) | `MCC` |

---

## 5. V2 API Endpoints Overview (`app/routers/v2.py`)
- `GET /api/health` (`app/main.py`): Service healthcheck (`{"status": "ok"}`).
- `GET /api/v2/health`: PostgreSQL connectivity & table/view row counts.
- `GET /api/v2/summary`: Dashboard KPIs and per-provider data freshness.
- `GET /api/v2/flags`: Flagged cardholder-days (Previews 1 & 2).
- `GET /api/v2/flagged-transactions`: ATM transactions breaking TMS rules (Preview 3).
- `GET /api/v2/customers/search`: Search cardholders by Name, PAN, Account, or `Card Pack Id`.
- `GET /api/v2/cardholder-history`: Query-first cardholder transaction history with date & MCC filters (Preview 4).
- `GET /api/v2/verified`: Verified cardholders directory (Preview 5).
- `POST /api/v2/verify`: Upsert `is_verified` (`Yes`/`No`) + `remark` and record `cardholder_verification_audit`.
- `GET /api/v2/watchlist`: Cumulative 3+ consecutive back-to-back days watchlist.
- `GET /api/v2/sql-proof`: Live SQL parity check (`v_unified_transactions` vs `tms_daily_flags`) and recent cron dates.
- `POST /api/v2/cron/run`: Execute daily IST cron or full historical backfill into `tms_daily_flags`.
- `GET /api/v2/export`: Stream any preview as in-memory `.xlsx` or `.csv`.
