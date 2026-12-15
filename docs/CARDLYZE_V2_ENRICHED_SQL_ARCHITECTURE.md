# CardLyze V2 — Enriched Data & SQL-First TMS Architecture (Development Specification)

> **Status:** Ready for Development (Decisions Finalized & Enriched Views Verified against `data/downloaded_data/enriched_data/*_20261214.xlsx`)  
> **Scope:** Complete technical and functional specification for **CardLyze V2**: querying the enriched database views/tables directly in **PostgreSQL**, running the daily IST cron TMS engine, supporting analyst verification (`Yes`/`No` + `Remark`), and serving a thin **FastAPI** web application with on-demand report extraction (no Excel/S3 persistence).

---

## 1. Executive Summary & Finalized V2 Decisions

CardLyze V2 transitions from V1 (local Excel/S3/JSON-ledger + T-SQL) to a **SQL-first PostgreSQL system** backed by the newly provided **enriched views** (`PineLabs_t2l2_view`, `Vegapay_spend_view`, `VISA_spend_view`).

### 1.1 Confirmed Business & Engineering Decisions

| Topic | V1 Behavior | Finalized V2 Decision |
|---|---|---|
| **Data Source** | Raw spend tables / local `.xlsx` + S3 + `alert_ledger.json` | **Query enriched tables/views directly in PostgreSQL.** No Excel files stored in DB; no S3 needed. |
| **PineLabs Cardholder Key** | `Wallet Number` *(masked `XXXXXX`, caused 308 false-positive alerts)* | **`Card Pack Id`** (`0.00%` null, 1-to-1 with `PAXNAME`/`PAN NO`/`PASSPORT NO`/`Device Number`), enriched with `PAXNAME` & `PAN NO` for display. |
| **Non-USD Transactions** | Excluded (`Billing Currency = 'USD'` only for PineLabs & Vegapay) | **All currencies included** using the new **`USD VALUE`** column (`100.00%` populated in both PineLabs and Vegapay). |
| **Vegapay `BALANCE_ENQUIRY` (`$0.00`)** | Included in `MCC 6011` row count | **Confirmed: Keep `BALANCE_ENQUIRY` in frequency count.** High balance-enquiry frequency can signal card testing/probing, while the `AND SUM(usd_amount) > $1,500` rule prevents false alerts on zero-value enquiries alone. |
| **ATM MCC Scope** | `('6011', '6010', '6050', '6051')` | **Confirmed: Filter raw MCC codes `('6011', '6010', '6050', '6051')`** (`spmcat` / `mcc_codes` / `MCC`). Do **not** filter by `Risky MCC = 'ATM Risk'` (which only tags `6011`). |
| **VISA `spdate` Format** | 7–8 digit `DDMMYYYY` (`1112026`, `10122026`) | **Mandatory 8-digit zero-padding** (`LPAD(..., 8, '0')` → `DDMMYYYY`) with regex safety guard and `spbusd` fallback. |
| **Analyst Action & Suppression** | Read-only alert ledger | **Cardholder-level `Verified` (`Yes`/`No`) + `Remark`** stored in PostgreSQL; verified cardholders are excluded from active/future alert previews. |

---

## 2. Enriched Dataset Verification & V1 vs. V2 Schema Diff

All statistics below were verified across 100% of rows in `data/downloaded_data/enriched_data/`:

| Provider | Enriched Export File | Rows | V1 Cols | V2 Cols | Added | Removed / Renamed | Observed Date Range |
|---|---|---|---|---|---|---|---|
| **PineLabs** | `PineLabs_t2l2_view_20261214.xlsx` | `34,988` | `68` | **`92`** | `+24` | `0` | `2025-07-24` to `2026-12-11` (`Transaction Date`) |
| **Vegapay** | `Vegapay_spend_view_20261214.xlsx` | `1,002` | `61` | **`75`** | `+14` | `0` | `2026-10-01` to `2026-12-11` (`Transaction Date`) |
| **VISA** | `VISA_spend_view_20261214.xlsx` | `215,634` | `29` | **`49`** | `+21` | `1` (`sputa` → `spputa`) | `2026-11-01` to `2026-12-10` (`spdate` & `spbusd`) |

### 2.1 Verified Baseline TMS-ATM Results on Enriched Exports

Running the finalized V2 TMS-ATM rule (`MCC IN ('6011','6010','6050','6051')`, `COUNT(*) > 3` AND `SUM(ABS(usd_amount)) > 1500.00` per cardholder per calendar day, keeping `BALANCE_ENQUIRY`):

| Provider | Total Rows | ATM MCC Rows | Non-USD Rows Covered by `USD VALUE` / `spmusa` | Flagged Account-Days | Distinct Flagged Accounts | Notes |
|---|---|---|---|---|---|---|
| **VISA** | `215,634` | `8,618` | All (`spmusa` always USD) | **`52`** | **`40`** | `spdate` parsed 100% (`135,164` 8-digit + `80,470` 7-digit) |
| **PineLabs** | `34,988` | `3,443` | `201` ATM (`4,568` total) | **`10`** | **`6`** | Up from `4` alerts under USD-only; down from `308` false positives under `Wallet Number` |
| **Vegapay** | `1,002` | `71` | `27` ATM (`543` total) | **`1`** | **`1`** (`1000000000000040`, `JODIN GEORGE`) | `2026-11-03`: `4` txns, `$1,548.73` |

### 2.2 New & Changed Columns Per Provider

#### PineLabs (`+24` added, `0` removed)
- **Customer & KYC Identity:** `PAXNAME` (`0.01%` null), `PASSPORT NO` (`0.01%` null), `PAN NO` (`0.01%` null), `DOB` (`0.01%` null), `MOB` (`0.01%` null), `EMAIL` (`0.01%` null)
- **Origination & Program Context:** `PURPOSE`, `Segment`, `City Originated`, `State Originated`, `Region`, `Cluster`, `Branch Name`, `Financial Year`, `Type` (`Spend`)
- **Normalized Merchant & Risk Enrichment:** `mcc_codes` (clean 4-digit MCC, `0.00%` null), `Country`, `Merchant`, `City` (`23.89%` null), `Channel`, `Risky MCC`, `Country Risk`
- **Financial & USD Conversion:** `Settlement Amount Adj` (negative on reversals/CR), **`USD VALUE`** (`0.00%` null, unsigned positive across all `34,988` rows and all currencies)

#### Vegapay (`+14` added, `0` removed)
- **Customer & Program Context:** `PAN` (`0.00%` null), `PURPOSE`, `Segment`, `City Originated`, `State Originated`, `Region`, `Cluster`, `Branch Name`, `Financial Year`
- **Normalized Merchant & Risk Enrichment:** `Country`, `MCC Desc`, `Risky MCC`, `Country Risk`
- **Financial & USD Conversion:** **`USD VALUE`** (`0.00%` null across all `1,002` rows; `0.0` on `18` `BALANCE_ENQUIRY` rows)

#### VISA (`+21` added, `1` renamed)
- **Renamed Column:** `sputa` → **`spputa`** (posted currency amount)
- **Customer & Program Context:** `PAN` (`0.00%` null), `PURPOSE OF TRAVEL`, `Segment`, `City Originated`, `State Originated`, `Region`, `Cluster`, `Branch Name`, `Financial Year`
- **Normalized Merchant & Risk Enrichment:** `Description` (MCC description), `CountryCode`, `Country` (`20.38%` null), `Merchant`, `City` (`20.58%` null), `Spend Description`, `Transaction Type` (`20.38%` null), `Transaction Type - Detail` (`20.38%` null), `Risky MCC`, `Country Risk`
- **Financial:** **`spmusa_adj`** (signed USD amount: matches `spmusa` on `DB`, negative on `CR` rows — `1,176 / 215,634` rows)

### 2.3 Updated Cross-Card Equivalent Columns Matrix (V2)

| Business Concept | VISA | PineLabs | Vegapay | V2 Implementation Notes |
|---|---|---|---|---|
| **Primary Individual / Pack Key** | `spacct` | **`Card Pack Id`** *(was `Wallet Number`)* | `Account Number` | `0.00%` null across all 3 feeds. |
| **Secondary Tax / KYC Key** | `PAN` / `spczid` | `PAN NO` / `PASSPORT NO` | `PAN` / `Customer ID` | Display & cross-pack correlation. |
| **Cardholder Name** | `spname` | **`PAXNAME`** *(new)* | `Card Holder Name` | PineLabs `PAXNAME` has `2` nulls; coalesce to `Card Pack Id` / `Device Number` for display. |
| **Masked Card Number** | `spcard` | `Device Number` | `Card Number` | Masked PAN for UI display. |
| **Primary Monitoring Date** | `spdate` *(fallback `spbusd`)* | `Transaction Date` *(fallback `Value Date`)* | `Transaction Date` *(fallback `Business Date`)* | Handle `10122026` / `1112026` in VISA and `'--2026'` malformed string in Vegapay. |
| **4-Digit MCC Code** | `spmcat` | **`mcc_codes`** *(new, clean)* | `MCC` | Always filter `IN ('6011', '6010', '6050', '6051')`. |
| **USD Equivalent Amount** | `spmusa` *(unsigned)* / `spmusa_adj` *(signed)* | **`USD VALUE`** *(all currencies)* | **`USD VALUE`** *(all currencies)* | No `Billing Currency = 'USD'` filter needed. |

---

## 3. PineLabs `Card Pack Id` Validation Proof

**Verdict: `Card Pack Id` is verified safe as the primary PineLabs monitoring key**, with two minor operational nuances to accommodate in SQL and UI display.

### 3.1 Why `Wallet Number` Was Broken vs. `Card Pack Id`
1. **Mask Collisions in `Wallet Number`:** `Wallet Number` is masked (`201113XXXXXX0022`), producing only `353` distinct values across `3,945` distinct cardholders (`PAXNAME`). **112 of 353** `Wallet Number`s map to multiple people—up to **218 distinct `PAXNAME`s** and **219 `Card Pack Id`s** sharing one masked wallet string—causing **308 false-positive alerts** instead of **10**.
2. **`Card Pack Id` Completeness & Uniqueness:**
   - **0.00% Null Rate:** `34,988 / 34,988` rows (`3,987` distinct `Card Pack Id`s). By comparison, `PAXNAME`, `PAN NO`, and `PASSPORT NO` are `NULL` on `2` real `6011` ATM withdrawal rows on `07/12/2026` (`Card Pack Id = ECSC010000024927`).
   - **Strict 1-to-1 Identity Mapping:**
     - `Card Pack Id → PAXNAME`: max `1` (`0 / 3,986` collisions)
     - `Card Pack Id → PAN NO`: max `1` (`0 / 3,986` collisions)
     - `Card Pack Id → PASSPORT NO`: max `1` (`0 / 3,986` collisions)
     - `Card Pack Id → Device Number`: max `1` (`0 / 3,987` collisions)
     - `Card Pack Id → EMAIL`: max `1` (`0 / 3,986` collisions)
   - **Alert Parity with `PAN NO`:** Grouping PineLabs ATM activity by `Card Pack Id` produces the exact same **10 alerts** (`6` individuals, including `ECSC010000023548` / `AYUSH ANAND KHARE` with a **4-day consecutive streak** `2026-11-02` through `2026-11-05` plus `2026-11-09`) as grouping by `PAN NO`.

### 3.2 Two Minor Nuances to Handle Cleanly
1. **Rare Multi-Pack Cardholders (`~0.15%`):** `6 / 3,980` `PAN NO`s (`5 / 3,981` `PASSPORT NO`s) held **2** `Card Pack Id`s. Store `pan_no` alongside `account_number` (`Card Pack Id`) in `tms_daily_flags` and `cardholder_verification` so analysts can see if a verified `PAN NO` holds another pack.
2. **2 Null-KYC Rows:** Never `INNER JOIN` or filter `WHERE "PAXNAME" IS NOT NULL`—use `COALESCE(MAX("PAXNAME"), MAX("Card Pack Id"))` for display so `ECSC010000024927` and similar rows are never dropped.

---

## 4. PostgreSQL Normalization & Data Quality Guards

PostgreSQL has **no `TRY_CONVERT`**. Any malformed string in `TO_DATE()` or `::numeric` aborts the entire query. Real anomalies observed in the enriched exports **require** defensive parsing:

### 4.1 Real Date Anomalies Observed & Required SQL Expressions

1. **VISA `spdate` (7-digit & 8-digit integers/strings):**
   - Observed: `135,164` rows with 8 digits (`10112026`, `10122026`) and `80,470` rows with 7 digits (`1112026` = `01/11/2026`, leading zero stripped).
   - **PostgreSQL Expression:**
     ```sql
     COALESCE(
         CASE
             WHEN TRIM(spdate::text) ~ '^\d{7,8}$'
             THEN TO_DATE(LPAD(TRIM(spdate::text), 8, '0'), 'DDMMYYYY')
         END,
         CASE
             WHEN TRIM(spbusd::text) ~ '^\d{4}-\d{2}-\d{2}'
             THEN TO_DATE(LEFT(TRIM(spbusd::text), 10), 'YYYY-MM-DD')
         END
     )
     ```

2. **PineLabs `Transaction Date` (`DD/MM/YYYY HH:MM:SS`):**
   - Observed: `34,988 / 34,988` rows match `^\d{2}/\d{2}/\d{4}` (`19` chars). Fallback to `Value Date`.
   - **PostgreSQL Expression:**
     ```sql
     COALESCE(
         CASE
             WHEN TRIM("Transaction Date"::text) ~ '^\d{2}/\d{2}/\d{4}'
             THEN TO_DATE(LEFT(TRIM("Transaction Date"::text), 10), 'DD/MM/YYYY')
         END,
         CASE
             WHEN TRIM("Value Date"::text) ~ '^\d{2}/\d{2}/\d{4}'
             THEN TO_DATE(LEFT(TRIM("Value Date"::text), 10), 'DD/MM/YYYY')
         END
     )
     ```

3. **Vegapay `Transaction Date` (`DD-MM-YYYY` + Malformed `'--2026'` Row):**
   - Observed: `1,001 / 1,002` rows match `^\d{2}-\d{2}-\d{4}$`, **and row 513 contains `'--2026'`** (`Business Date = '2026-11-12'`). Without a regex guard, `TO_DATE` crashes.
   - **PostgreSQL Expression (with `Business Date` fallback):**
     ```sql
     COALESCE(
         CASE
             WHEN TRIM("Transaction Date"::text) ~ '^\d{2}-\d{2}-\d{4}$'
             THEN TO_DATE(TRIM("Transaction Date"::text), 'DD-MM-YYYY')
         END,
         CASE
             WHEN TRIM("Business Date"::text) ~ '^\d{4}-\d{2}-\d{2}'
             THEN TO_DATE(LEFT(TRIM("Business Date"::text), 10), 'YYYY-MM-DD')
         END
     )
     ```

### 4.2 Other SQL Implementation Rules
- **MCC Filter:** Always filter `TRIM(spmcat::text) IN ('6011','6010','6050','6051')` (VISA), `TRIM(mcc_codes::text) IN ('6011','6010','6050','6051')` (PineLabs), and `TRIM("MCC"::text) IN ('6011','6010','6050','6051')` (Vegapay).
- **Balance Enquiries:** Keep Vegapay `BALANCE_ENQUIRY` (`MCC 6011`, `USD VALUE = 0.0`) rows in `COUNT(*)` as confirmed; the `AND SUM(usd_amount) > 1500.00` condition gates alerts to true high-value ATM sessions.
- **Reversals / `CR` Rows:**
  - PineLabs `USD VALUE` is unsigned positive on all rows (even `104` `CR`/`Reversal` rows, `26` in ATM MCCs).
  - VISA `spmusa` is unsigned positive, whereas `spmusa_adj` is negative on `1,176` `CR` rows.
  - Using `ABS(usd_amount)` preserves V1 parity (gross ATM cash-out activity). If compliance later requests net-of-reversals, switch VISA to `SUM(spmusa_adj)` and PineLabs to `CASE WHEN "DR/CR to Cardholder" = 'CR' THEN -"USD VALUE" ELSE "USD VALUE" END`.
- **IST Timezone for "Yesterday":** Always compute yesterday in Asia/Kolkata:
  `(NOW() AT TIME ZONE 'Asia/Kolkata')::date - 1`.

---

## 5. V2 Web Application Architecture ("For What, From Where, For Who, How")

| Dimension | CardLyze V2 Answer |
|---|---|
| **For What?** | Automated daily surveillance & analyst triage of high-risk ATM cash-out behavior (`MCC 6010/6011/6050/6051`, daily frequency `> 3` **AND** daily USD total `> $1,500`), enabling analysts to verify legitimate cardholders (`Yes`/`No` + `Remark`), suppress future noise for verified accounts, and export audit-ready reports. |
| **From Where?** | Directly from **PostgreSQL** — querying the 3 enriched spend views/tables (`visa_spend_view`, `pinelabs_t2l2_view`, `vegapay_spend_view`) alongside two TMS state tables (`tms_daily_flags` and `cardholder_verification`). Zero Excel/S3 file storage. |
| **For Who?** | **Compliance / TMS Operations Analysts** (reviewing yesterday's flags, inspecting cardholder histories, verifying/unverifying cardholders with remarks, extracting reports) and **Management / Auditors** (standardized SQL rule outputs and downloadable reports). |
| **How?** | 1. **Daily Cron (IST):** Runs after midnight IST on yesterday's transactions and upserts flagged cardholders into `tms_daily_flags`.<br>2. **Frontend Auto-Load:** Automatically queries yesterday's unverified flags (`v_active_daily_flags`).<br>3. **Interactive Previews & Actions:** Supports date/date-range selection, cardholder lookup, all flagged transactions (excluding verified cardholders), full cardholder transaction history, verified cardholders directory, and `Verified (Yes/No) + Remark` updates.<br>4. **In-Memory Streaming Export:** FastAPI executes the active preview SQL and streams `.xlsx` / `.csv` directly to the browser. |

---

## 6. PostgreSQL Schema & Predefined SQL Blueprint

> **Why Tables + Views (not a View alone):** A standard SQL `VIEW` is stateless and cannot accept `INSERT`/`UPDATE` for `Verified (Yes/No)` or `Remark`. Pre-aggregating daily cron results into `tms_daily_flags` also avoids re-scanning 6 months (~1.2M+ rows) on every dashboard load.

### 6.1 Core Tables & Indexes

```sql
-- 1. Daily TMS-ATM Flags (populated by daily cron job; replaces alert_ledger.json)
CREATE TABLE IF NOT EXISTS tms_daily_flags (
    flag_date              DATE NOT NULL,
    card_provider          VARCHAR(20) NOT NULL CHECK (card_provider IN ('visa', 'pinelabs', 'vegapay')),
    account_number         VARCHAR(100) NOT NULL, -- spacct / Card Pack Id / Account Number
    individual_name        VARCHAR(255),
    pan_no                 VARCHAR(30),
    masked_card_number     VARCHAR(50),
    transaction_frequency  INTEGER NOT NULL,
    total_usd_equivalent   NUMERIC(18, 2) NOT NULL,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (flag_date, card_provider, account_number)
);

CREATE INDEX IF NOT EXISTS idx_tms_daily_flags_acct
    ON tms_daily_flags (card_provider, account_number, flag_date DESC);

-- 2. Cardholder Verification State (updated by Web UI / FastAPI)
CREATE TABLE IF NOT EXISTS cardholder_verification (
    card_provider          VARCHAR(20) NOT NULL CHECK (card_provider IN ('visa', 'pinelabs', 'vegapay')),
    account_number         VARCHAR(100) NOT NULL,
    individual_name        VARCHAR(255),
    pan_no                 VARCHAR(30),
    is_verified            BOOLEAN NOT NULL DEFAULT FALSE, -- TRUE = Verified ('Yes'), FALSE = Not Verified ('No')
    remark                 TEXT,
    verified_by            VARCHAR(100),
    verified_at            TIMESTAMPTZ,
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (card_provider, account_number)
);

-- 3. Optional Audit Trail (tracks every Yes <-> No toggle & remark edit)
CREATE TABLE IF NOT EXISTS cardholder_verification_audit (
    audit_id               BIGSERIAL PRIMARY KEY,
    card_provider          VARCHAR(20) NOT NULL,
    account_number         VARCHAR(100) NOT NULL,
    previous_verified      BOOLEAN,
    new_verified           BOOLEAN NOT NULL,
    remark                 TEXT,
    changed_by             VARCHAR(100),
    changed_at             TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 6.2 Supporting SQL Views

```sql
-- Active Flagged Cardholders (automatically excludes Verified = TRUE)
CREATE OR REPLACE VIEW v_active_daily_flags AS
SELECT
    f.flag_date,
    f.card_provider,
    f.account_number,
    f.individual_name,
    COALESCE(f.pan_no, v.pan_no) AS pan_no,
    f.masked_card_number,
    f.transaction_frequency,
    f.total_usd_equivalent,
    COALESCE(v.is_verified, FALSE) AS is_verified,
    v.remark,
    v.verified_at
FROM tms_daily_flags f
LEFT JOIN cardholder_verification v
  ON f.card_provider = v.card_provider
 AND f.account_number = v.account_number
WHERE COALESCE(v.is_verified, FALSE) = FALSE;

-- Unified Normalized Transaction View (for cross-card UI previews & cardholder history)
-- Note: Replace source view/table names with exact PostgreSQL names upon DB load.
CREATE OR REPLACE VIEW v_unified_transactions AS
SELECT
    'visa'::varchar(20) AS card_provider,
    TRIM(spacct::text) AS account_number,
    TRIM(spname::text) AS individual_name,
    TRIM("PAN"::text) AS pan_no,
    TRIM(spcard::text) AS masked_card_number,
    COALESCE(
        CASE WHEN TRIM(spdate::text) ~ '^\d{7,8}$' THEN TO_DATE(LPAD(TRIM(spdate::text), 8, '0'), 'DDMMYYYY') END,
        CASE WHEN TRIM(spbusd::text) ~ '^\d{4}-\d{2}-\d{2}' THEN TO_DATE(LEFT(TRIM(spbusd::text), 10), 'YYYY-MM-DD') END
    ) AS tx_date,
    TRIM(spmcat::text) AS mcc_code,
    ABS(NULLIF(REPLACE(TRIM(spmusa::text), ',', ''), '')::numeric(18,2)) AS usd_amount,
    "Transaction Type" AS transaction_type,
    "Merchant" AS merchant_name,
    "Country" AS merchant_country,
    spdbcr AS dr_cr,
    source_file
FROM visa_spend_view
UNION ALL
SELECT
    'pinelabs'::varchar(20) AS card_provider,
    TRIM("Card Pack Id"::text) AS account_number,
    COALESCE(NULLIF(TRIM("PAXNAME"::text), ''), TRIM("Card Pack Id"::text)) AS individual_name,
    NULLIF(TRIM("PAN NO"::text), '') AS pan_no,
    TRIM("Device Number"::text) AS masked_card_number,
    COALESCE(
        CASE WHEN TRIM("Transaction Date"::text) ~ '^\d{2}/\d{2}/\d{4}' THEN TO_DATE(LEFT(TRIM("Transaction Date"::text), 10), 'DD/MM/YYYY') END,
        CASE WHEN TRIM("Value Date"::text) ~ '^\d{2}/\d{2}/\d{4}' THEN TO_DATE(LEFT(TRIM("Value Date"::text), 10), 'DD/MM/YYYY') END
    ) AS tx_date,
    TRIM(mcc_codes::text) AS mcc_code,
    ABS(NULLIF(REPLACE(TRIM("USD VALUE"::text), ',', ''), '')::numeric(18,2)) AS usd_amount,
    "Transaction Type" AS transaction_type,
    "Merchant" AS merchant_name,
    "Country" AS merchant_country,
    "DR/CR to Cardholder" AS dr_cr,
    source_file
FROM pinelabs_t2l2_view
UNION ALL
SELECT
    'vegapay'::varchar(20) AS card_provider,
    TRIM("Account Number"::text) AS account_number,
    TRIM("Card Holder Name"::text) AS individual_name,
    TRIM("PAN"::text) AS pan_no,
    TRIM("Card Number"::text) AS masked_card_number,
    COALESCE(
        CASE WHEN TRIM("Transaction Date"::text) ~ '^\d{2}-\d{2}-\d{4}$' THEN TO_DATE(TRIM("Transaction Date"::text), 'DD-MM-YYYY') END,
        CASE WHEN TRIM("Business Date"::text) ~ '^\d{4}-\d{2}-\d{2}' THEN TO_DATE(LEFT(TRIM("Business Date"::text), 10), 'YYYY-MM-DD') END
    ) AS tx_date,
    TRIM("MCC"::text) AS mcc_code,
    ABS(NULLIF(REPLACE(TRIM("USD VALUE"::text), ',', ''), '')::numeric(18,2)) AS usd_amount,
    "Transaction Code Narration" AS transaction_type,
    "Merchant Name" AS merchant_name,
    "Country" AS merchant_country,
    "Dr/Cr" AS dr_cr,
    source_file
FROM vegapay_spend_view;
```

### 6.3 Predefined Queries Mapping to Every Requirement

1. **Daily Cron Job (Run for Yesterday IST or `:target_date`):**
   ```sql
   WITH target AS (
       SELECT COALESCE(:target_date::date, (NOW() AT TIME ZONE 'Asia/Kolkata')::date - 1) AS dt
   )
   INSERT INTO tms_daily_flags (
       flag_date, card_provider, account_number, individual_name,
       pan_no, masked_card_number, transaction_frequency, total_usd_equivalent
   )
   SELECT
       t.tx_date AS flag_date,
       t.card_provider,
       t.account_number,
       MAX(t.individual_name) AS individual_name,
       MAX(t.pan_no) AS pan_no,
       MAX(t.masked_card_number) AS masked_card_number,
       COUNT(*) AS transaction_frequency,
       SUM(t.usd_amount) AS total_usd_equivalent
   FROM v_unified_transactions t
   CROSS JOIN target
   WHERE t.tx_date = target.dt
     AND t.mcc_code IN ('6011', '6010', '6050', '6051')
   GROUP BY t.tx_date, t.card_provider, t.account_number
   HAVING COUNT(*) > 3
      AND SUM(t.usd_amount) > 1500.00
   ON CONFLICT (flag_date, card_provider, account_number)
   DO UPDATE SET
       individual_name       = EXCLUDED.individual_name,
       pan_no                = EXCLUDED.pan_no,
       masked_card_number    = EXCLUDED.masked_card_number,
       transaction_frequency = EXCLUDED.transaction_frequency,
       total_usd_equivalent  = EXCLUDED.total_usd_equivalent;
   ```
   *(Note: Recording breaches in `tms_daily_flags` even for verified accounts—and filtering `is_verified = FALSE` in `v_active_daily_flags`—preserves audit history if an analyst later reverts a cardholder from `Verified = Yes` back to `No`.)*

2. **Preview 1 & 2 — Yesterday's Status / Specific Date or Date Range + Optional Cardholder Filter:**
   ```sql
   SELECT *
   FROM v_active_daily_flags
   WHERE flag_date BETWEEN :start_date AND :end_date
     AND (:card_provider IS NULL OR card_provider = :card_provider)
     AND (:account_number IS NULL OR account_number = :account_number)
   ORDER BY flag_date DESC, total_usd_equivalent DESC;
   ```

3. **Preview 3 — All Flagged Transactions (Breaking TMS Rules, Excluding Verified Cardholders):**
   ```sql
   SELECT t.*
   FROM v_unified_transactions t
   INNER JOIN v_active_daily_flags f
      ON t.tx_date = f.flag_date
     AND t.card_provider = f.card_provider
     AND t.account_number = f.account_number
   WHERE f.flag_date BETWEEN :start_date AND :end_date
     AND t.mcc_code IN ('6011', '6010', '6050', '6051')
     AND (:card_provider IS NULL OR t.card_provider = :card_provider)
     AND (:account_number IS NULL OR t.account_number = :account_number)
   ORDER BY t.tx_date DESC, t.account_number;
   ```
   *(For zero-column-modification raw exports of `49` / `92` / `75` original columns, join `v_active_daily_flags` back to each provider's enriched table individually.)*

4. **Preview 4 — Specific Cardholder All Transactions (Full History, All MCCs):**
   ```sql
   SELECT *
   FROM v_unified_transactions
   WHERE card_provider = :card_provider
     AND account_number = :account_number
     AND (:start_date IS NULL OR tx_date >= :start_date)
     AND (:end_date IS NULL OR tx_date <= :end_date)
   ORDER BY tx_date DESC;
   ```

5. **Preview 5 & Action — View All Verified Cardholders & Toggle `Verified (Yes/No)` + `Remark`:**
   ```sql
   -- List verified cardholders
   SELECT card_provider, account_number, individual_name, pan_no, is_verified, remark, verified_by, verified_at, updated_at
   FROM cardholder_verification
   WHERE is_verified = TRUE
   ORDER BY updated_at DESC;

   -- Upsert analyst decision (Yes = TRUE / No = FALSE)
   INSERT INTO cardholder_verification (
       card_provider, account_number, individual_name, pan_no,
       is_verified, remark, verified_by, verified_at, updated_at
   )
   VALUES (
       :card_provider, :account_number, :individual_name, :pan_no,
       :is_verified, :remark, :verified_by,
       CASE WHEN :is_verified THEN NOW() ELSE NULL END,
       NOW()
   )
   ON CONFLICT (card_provider, account_number)
   DO UPDATE SET
       is_verified = EXCLUDED.is_verified,
       remark      = EXCLUDED.remark,
       verified_by = EXCLUDED.verified_by,
       verified_at = CASE WHEN EXCLUDED.is_verified THEN NOW() ELSE cardholder_verification.verified_at END,
       updated_at  = NOW();
   ```

6. **Cumulative 3+ Consecutive Back-to-Back Days Watchlist (PostgreSQL):**
   ```sql
   WITH streaks AS (
       SELECT
           card_provider,
           account_number,
           individual_name,
           flag_date,
           flag_date - (ROW_NUMBER() OVER (PARTITION BY card_provider, account_number ORDER BY flag_date))::int AS streak_grp
       FROM v_active_daily_flags
   ),
   grp_counts AS (
       SELECT card_provider, account_number, streak_grp, COUNT(*) AS streak_len
       FROM streaks
       GROUP BY card_provider, account_number, streak_grp
   )
   SELECT
       s.card_provider,
       s.account_number,
       MAX(s.individual_name) AS individual_name,
       COUNT(DISTINCT s.flag_date) AS cumulative_alert_days,
       MAX(g.streak_len) AS max_consecutive_streak,
       MIN(s.flag_date) AS first_flagged_date,
       MAX(s.flag_date) AS last_flagged_date
   FROM streaks s
   INNER JOIN grp_counts g
      ON s.card_provider = g.card_provider
     AND s.account_number = g.account_number
     AND s.streak_grp = g.streak_grp
   GROUP BY s.card_provider, s.account_number
   HAVING MAX(g.streak_len) >= 3
   ORDER BY max_consecutive_streak DESC, cumulative_alert_days DESC;
   ```

---

## 7. Performance & Development Readiness Checklist

Before moving into implementation with 6 months of mock/live data in Docker PostgreSQL:

1. **Performance Indexing on 6-Month Scale (~1.2M+ rows):** If the 3 enriched tables/views store `spdate` / `Transaction Date` as raw text, create **functional/expression indexes** on the exact `tx_date`, `mcc_code`, and `account_number` expressions—or store materialized/typed `DATE` and `NUMERIC(18,2)` columns alongside the raw fields.
2. **Column Name Standardization:** Decide whether PostgreSQL tables preserve exact Excel headers (`"Card Pack Id"`, `"USD VALUE"`) or lowercase `snake_case` (`card_pack_id`, `usd_value`) and align the view definitions above before running DDL.
3. **Backfill Historical 6 Months on Setup:** Once the 6-month data is loaded, run the daily flag query grouped across the full 6-month range (`WHERE t.tx_date BETWEEN :hist_start AND :hist_end`) once to seed `tms_daily_flags`, then let the daily cron run for `(NOW() AT TIME ZONE 'Asia/Kolkata')::date - 1` going forward.
4. **FastAPI Cutover:** Replace `SQLDatabaseProvider` (`mssql+pyodbc`) with a PostgreSQL driver (`psycopg` / `psycopg2`), wire endpoints to the 5 preview queries + verification upsert, and stream exports directly via `StreamingResponse` (zero disk/S3 files).

---

## 8. Implemented V2 Artifacts & Integration Map

All items in Section 7 have been implemented and verified against live PostgreSQL 19 (`cardlyze_v2`) using the `20261214` enriched datasets:

| Layer | File Path | Responsibility |
|---|---|---|
| **DDL & Views** | `sql/v2_schema.sql` | Creates `visa_spend_view` (`49` cols), `pinelabs_t2l2_view` (`92` cols), `vegapay_spend_view` (`75` cols), expression indexes, `tms_daily_flags`, `cardholder_verification`, `cardholder_verification_audit`, `v_active_daily_flags`, and `v_unified_transactions`. |
| **Data Loader CLI** | `app/db/load_enriched.py` | Applies `sql/v2_schema.sql`, bulk-loads enriched `.xlsx` files via `psycopg` `COPY ... FROM STDIN`, and backfills `tms_daily_flags`. |
| **Configuration** | `app/config.py`, `.env.example` | Adds `PG_DSN` / `CARDLYZE_PG_*` settings (`get_pg_dsn()`). |
| **Service Layer** | `app/services/tms_cron_and_queries.py` | `V2PostgreSQLService` implementing health/freshness, daily IST cron (`run_daily_tms_cron`), backfill, Previews 1–5, customer search, SQL parity proof (`get_sql_verification_proof`), verification upsert + audit log, and 3+ day consecutive watchlist. |
| **API Router** | `app/routers/v2.py` | Exposes `/api/v2/health`, `/summary`, `/flags`, `/flagged-transactions`, `/customers/search`, `/cardholder-history`, `/verified`, `/verify`, `/watchlist`, `/sql-proof`, `/cron/run`, and in-memory `/export` (`.xlsx` / `.csv`). |
| **Web Portal UI** | `app/static/v2.html`, `app/static/css/v2.css`, `app/static/js/v2.js`, `app/static/index.html` | CSP-compliant FRM-inspired portal with Top Data Freshness Strip, Alerts & Verification, Flagged Transactions, Customer Lookup, Watchlist & Verified, Cron & SQL Proof (with post-cron execution breakdown), **TMS Logic SQL Queries** copy-paste showcase, **Data Flow & Schema** diagram, and Slide-Over History Drawer. |
| **Containerization** | `docker-compose.yml`, `Dockerfile` | Runs `postgres:17-alpine` (mapped to host `5434:5432`) + `cardlyze` (`8000:8000`). |
| **Setup & Ops Guide** | `docs/POSTGRES_DOCKER_SETUP_GUIDE.md` | Windows PostgreSQL 19 & Docker Desktop setup, `pgAdmin 4` usage, and troubleshooting. |
| **Tests** | `tests/test_v2.py` | Schema DDL checks, provider validation, CSP/security header hygiene, and mocked API + export tests. |

### Verified Live PostgreSQL 19 Parity Output
- `visa_spend_view`: `215,634` rows → `52` flagged account-days (`40` distinct accounts, `$142,639.88`)
- `pinelabs_t2l2_view`: `34,988` rows → `10` flagged account-days (`6` distinct accounts, `$19,314.78`)
- `vegapay_spend_view`: `1,002` rows → `1` flagged account-day (`1` distinct account, `$1,548.73`)
- `tms_daily_flags` vs `v_unified_transactions` parity: **`63` = `63` (`parity_match: True`)**
- `get_consecutive_watchlist(3)`: **`2`** accounts (`ECSC010000023548` / `AYUSH ANAND KHARE` streak `4`; `P000000000002524505` / `FARAMROZ IRANI` streak `3`).
