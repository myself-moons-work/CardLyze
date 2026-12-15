# CardLyze V2 — Enriched PostgreSQL Transaction Monitoring System (TMS-ATM)

**CardLyze V2** is a SQL-first financial compliance and ATM cash-out surveillance platform built with **FastAPI**, **PostgreSQL**, and **vanilla HTML/CSS/JS**. It monitors daily credit/prepaid card transactions across **VISA**, **PineLabs**, and **Vegapay** using enriched database views/tables, surfaces high-risk ATM patterns, lets non-technical analysts verify cardholders (`Yes`/`No` + `Remark`) to suppress future alert noise, and streams audit-ready `.xlsx`/`.csv` exports directly from memory.

> **For AI Assistants & Integrators:**
> - **Architecture & SQL Spec:** [`docs/CARDLYZE_V2_ENRICHED_SQL_ARCHITECTURE.md`](docs/CARDLYZE_V2_ENRICHED_SQL_ARCHITECTURE.md)
> - **PostgreSQL & Docker Setup:** [`docs/POSTGRES_DOCKER_SETUP_GUIDE.md`](docs/POSTGRES_DOCKER_SETUP_GUIDE.md)
> - **Technical & Security Spec:** [`SPEC.md`](SPEC.md)
> - **DDL & Views (Source of Truth):** [`sql/v2_schema.sql`](sql/v2_schema.sql)
> - **Daily Cron Job:** Implemented in `V2PostgreSQLService.run_daily_tms_cron` inside [`app/services/tms_cron_and_queries.py`](app/services/tms_cron_and_queries.py) (triggered on-demand via `POST /api/v2/cron/run` in [`app/routers/v2.py`](app/routers/v2.py) or the **Run Daily Scan** button in [`app/static/js/v2.js`](app/static/js/v2.js); no built-in background scheduler).

---

## What CardLyze V2 Does (Plain English)

1. **Spots High-Risk ATM Withdrawals Automatically:** Every day (via IST cron or on-demand run), PostgreSQL checks all cardholders across VISA, PineLabs, and Vegapay for ATM cash-out activity (`MCC 6010, 6011, 6050, 6051`). Anyone making **more than 3 ATM transactions** totaling **over $1,500 USD in a single day** is flagged.
2. **Fixes V1 Blind Spots Using Enriched Data:**
   - **PineLabs Identity:** Uses `Card Pack Id` (`0%` null, 1-to-1 with `PAXNAME` & `PAN NO`) instead of masked `Wallet Number`, eliminating 308 false-positive alerts.
   - **All Currencies Included:** Uses the enriched `USD VALUE` column (PineLabs & Vegapay) and `spmusa` (VISA) so non-USD ATM withdrawals are monitored accurately.
3. **One-Click Analyst Verification & Suppression:** Analysts click **Verify** on any flagged alert or customer, choose **Yes (Verified Legitimate)** or **No (Keep Active)**, and save a remark. Verified cardholders are automatically excluded from active alerts and watchlists while keeping full history in an immutable audit table.
4. **Slide-Over Customer Investigation:** Clicking **History** opens a right-side detail drawer on the same screen with live query-first PostgreSQL filters (Date Range, All MCCs vs ATM Risk MCCs vs Specific MCC) and instant `.xlsx`/`.csv` export.
5. **Zero File/S3 Persistence for Exports:** Reports are never saved to disk or S3; FastAPI streams `.xlsx` and `.csv` directly to the browser in memory.

---

## System Architecture & PostgreSQL Data Flow

```text
[Enriched Source Tables / Views in PostgreSQL]
  ├── visa_spend_view      (49 cols | key: spacct       | date: spdate/spbusd         | amt: spmusa)
  ├── pinelabs_t2l2_view   (92 cols | key: Card Pack Id | date: Transaction/Value Date| amt: USD VALUE)
  └── vegapay_spend_view   (75 cols | key: Account Num  | date: Transaction/Business  | amt: USD VALUE)
          │
          ▼  (Normalized by SQL View)
  v_unified_transactions
          │
          ▼  (Daily IST Cron: MCC IN ('6010','6011','6050','6051'), COUNT > 3 AND SUM > $1500)
  tms_daily_flags ◄──(LEFT JOIN WHERE is_verified = FALSE)── cardholder_verification
          │                                                         │
          ▼                                                         ▼
  v_active_daily_flags                                  cardholder_verification_audit
          │
          ▼  (FastAPI /api/v2/* + In-Memory StreamingResponse)
  CardLyze V2 Web Portal (/v2.html) & .xlsx / .csv Exports
```

### Why Each PostgreSQL Table & View Exists
| Object | Type | Purpose |
|---|---|---|
| `visa_spend_view`, `pinelabs_t2l2_view`, `vegapay_spend_view` | Source Tables / Views | Store/expose the enriched provider feeds directly in PostgreSQL (`49` / `92` / `75` columns). |
| `v_unified_transactions` | SQL View | Normalizes disparate provider column names, 7/8-digit `spdate`, `DD/MM/YYYY`, malformed `'--2026'` dates, `Card Pack Id`, and `USD VALUE` into one unified schema. |
| `tms_daily_flags` | Table | Pre-aggregates daily breaches (`PRIMARY KEY (flag_date, card_provider, account_number)`) so dashboard loads do not re-scan 1.2M+ raw rows and historical breach history is preserved. |
| `cardholder_verification` | Table | Persists analyst `is_verified` (`TRUE`/`FALSE`) and `remark` per `(card_provider, account_number)` (a SQL `VIEW` cannot store mutations). |
| `cardholder_verification_audit` | Table | Immutable audit log recording every `Yes ↔ No` toggle, remark, actor, and timestamp. |
| `v_active_daily_flags` | SQL View | Joins `tms_daily_flags` with `cardholder_verification` (`WHERE COALESCE(is_verified, FALSE) = FALSE`) to suppress verified accounts from active alerts, flagged transactions, and the 3+ day watchlist. |

---

## Repository Map

| Path | Role |
|---|---|
| [`sql/v2_schema.sql`](sql/v2_schema.sql) | PostgreSQL DDL for enriched tables, expression indexes, state/audit tables, and views. |
| [`app/db/load_enriched.py`](app/db/load_enriched.py) | CLI to apply `v2_schema.sql`, bulk-COPY enriched `.xlsx` files into PostgreSQL, and backfill `tms_daily_flags`. |
| [`app/services/tms_cron_and_queries.py`](app/services/tms_cron_and_queries.py) | `V2PostgreSQLService`: daily IST cron (`run_daily_tms_cron`), backfill, summary/freshness, previews, customer search, SQL parity proof, verification upsert, and watchlist. |
| [`app/routers/v2.py`](app/routers/v2.py) | FastAPI `/api/v2/*` REST endpoints and in-memory `.xlsx`/`.csv` `StreamingResponse` exports. |
| [`app/static/v2.html`](app/static/v2.html), [`app/static/css/v2.css`](app/static/css/v2.css), [`app/static/js/v2.js`](app/static/js/v2.js) | V2 Web Portal: Data Freshness Strip, Alerts & Verification, Flagged Transactions, Customer Lookup, Watchlist & Verified, Cron & SQL Proof, **TMS Logic SQL Queries** showcase, **Data Flow & Schema** diagram, and Slide-Over History Drawer. |
| [`app/static/index.html`](app/static/index.html) | Clean V2 entry page (`/`). |
| [`app/config.py`](app/config.py) | Environment & `.env` configuration loader (`CARDLYZE_PG_*`, thresholds, security). |
| [`app/main.py`](app/main.py) | FastAPI entrypoint, security headers middleware, and router mounting. |
| [`tests/test_v2.py`](tests/test_v2.py) | V2 schema, provider validation, CSP/security header hygiene, and API unit tests. |
| [`docker-compose.yml`](docker-compose.yml), [`Dockerfile`](Dockerfile) | Multi-container setup running `postgres:17-alpine` (host port `5434:5432`) + `cardlyze` (`8000:8000`). |
| `data/`, `data_with_headers/`, `data_dictionary/` | Enriched & baseline Excel datasets and column data dictionaries. |

*(CardLyze V2 is now pure PostgreSQL + FastAPI; all V1 Excel upload, S3, and MS SQL legacy files have been removed.)*

---

## CardLyze V2 REST API (`/api/v2`)

| Method & Path | Purpose | Key Parameters / Body |
|---|---|---|
| `GET /api/v2/health` | Check PostgreSQL connectivity & table row counts | — |
| `GET /api/v2/summary` | KPIs, active date range, & per-provider freshness | `?target_date=YYYY-MM-DD` (optional) |
| `GET /api/v2/flags` | Flagged cardholder-days (Preview 1 & 2) | `start_date`, `end_date`, `card_provider`, `account_number`, `include_verified` |
| `GET /api/v2/flagged-transactions` | Individual ATM transactions breaking TMS rules (Preview 3) | `start_date`, `end_date`, `card_provider`, `account_number`, `mcc_code`, `limit`, `offset` |
| `GET /api/v2/customers/search` | Search cardholders by Name, PAN, Account, or `Card Pack Id` | `q` (min 2 chars), `card_provider`, `limit` |
| `GET /api/v2/cardholder-history` | Query-first transaction history for one cardholder (Preview 4) | `card_provider`, `account_number`, `start_date`, `end_date`, `mcc_filter` (`all` \| `atm_risk` \| `<code>`) |
| `GET /api/v2/verified` | List verified cardholders (Preview 5) | — |
| `POST /api/v2/verify` | Save `Yes`/`No` verification + remark & log audit row | JSON `{card_provider, account_number, is_verified, remark, verified_by}` |
| `GET /api/v2/watchlist` | 3+ consecutive back-to-back days watchlist | `min_streak` (default `3`) |
| `GET /api/v2/sql-proof` | Live parity check (`v_unified_transactions` vs `tms_daily_flags`) & recent cron dates | — |
| `POST /api/v2/cron/run` | Trigger daily IST cron or full historical backfill | JSON `{target_date, backfill, start_date, end_date}` |
| `GET /api/v2/export` | Stream `.xlsx` or `.csv` in memory | `preview`, `fmt` (`xlsx` \| `csv`), plus preview filters |

---

## Quick Start

### Option 1: Local Python + PostgreSQL (Windows / Linux / macOS)
```powershell
# 1. Activate virtual environment & install dependencies
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Configure PostgreSQL settings in .env (see .env.example)
#    CARDLYZE_PG_HOST=localhost, CARDLYZE_PG_PORT=5432, CARDLYZE_PG_DB=cardlyze_v2

# 3. Initialize schema, load enriched Excel datasets, and backfill tms_daily_flags
python -m app.db.load_enriched --init-schema --truncate --backfill

# 4. Run the web server (single worker)
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000 --workers 1
```
Open **`http://127.0.0.1:8000/v2.html`**.

### Option 2: Docker Compose (PostgreSQL 17 + CardLyze V2)
`docker-compose.yml` exposes Docker PostgreSQL on host port `5434` (`5434:5432`) so it never collides with a local PostgreSQL on `5432`:
```powershell
docker compose up --build -d
docker compose exec cardlyze python -m app.db.load_enriched --truncate --backfill
```
Open **`http://localhost:8000/v2.html`**.

---

## Verified Baseline Results (`20261214` Enriched Datasets)
- **VISA (`visa_spend_view`)**: `215,634` rows → **`52`** flagged account-days (`40` distinct accounts)
- **PineLabs (`pinelabs_t2l2_view`)**: `34,988` rows → **`10`** flagged account-days (`6` distinct accounts)
- **Vegapay (`vegapay_spend_view`)**: `1,002` rows → **`1`** flagged account-day (`1000000000000040`, `JODIN GEORGE`)
- **Total**: **`63`** flagged account-days, **`283`** individual flagged ATM transactions, and **`2`** cardholders on the 3+ consecutive day watchlist (`ECSC010000023548` / `AYUSH ANAND KHARE` with 4 consecutive days; `P000000000002524505` / `FARAMROZ IRANI` with 3 consecutive days).

---

## Testing
```powershell
# Run the full V2 test suite (schema, API, exports, CSP & security headers)
.venv\Scripts\python.exe -m pytest tests -v
```

---

## Security & Privacy Model
- **Strict Content Security Policy (CSP):** `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:;`. Zero inline scripts, zero inline CSS `style="..."`, zero `innerHTML`, and zero browser storage (`localStorage` / `cookies` / `IndexedDB`).
- **In-Memory Exports Only:** V2 exports stream directly via `StreamingResponse` (`io.BytesIO` / chunked CSV) with zero temporary disk files.
- **Deployment Boundary:** Loopback-only binding (`127.0.0.1`) is enforced unless `ALLOW_NON_LOOPBACK=1` is set. Place CardLyze behind an authenticated enterprise HTTPS reverse proxy / VPN for multi-user deployment.
