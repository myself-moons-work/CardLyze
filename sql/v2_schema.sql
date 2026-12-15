-- =============================================================================
-- CardLyze V2 — PostgreSQL Enriched Schema, TMS State Tables & Views
-- Aligned with docs/CARDLYZE_V2_ENRICHED_SQL_ARCHITECTURE.md
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Enriched Source Tables (49 VISA, 92 PineLabs, 75 Vegapay columns)
--    If your production environment already exposes these as SQL views,
--    skip or comment out this section and point v_unified_transactions to them.
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS visa_spend_view (
    spbusd TEXT,
    spbin TEXT,
    spdesc TEXT,
    spacct TEXT,
    spname TEXT,
    spctyp TEXT,
    spcnam TEXT,
    spcard TEXT,
    spczid TEXT,
    spmcat TEXT,
    "SPTRN$" TEXT,
    sptrcc TEXT,
    spdbcr TEXT,
    sppucc TEXT,
    spputa TEXT,
    spfeam TEXT,
    spfgst TEXT,
    spmrkp TEXT,
    spmgst TEXT,
    spptam TEXT,
    spmusa TEXT,
    sptdes TEXT,
    spldes TEXT,
    spstan TEXT,
    spdate TEXT,
    sptime TEXT,
    spcaid TEXT,
    spcati TEXT,
    source_file TEXT,
    "Description" TEXT,
    "CountryCode" TEXT,
    "Country" TEXT,
    "Merchant" TEXT,
    "City" TEXT,
    "PURPOSE OF TRAVEL" TEXT,
    "Segment" TEXT,
    "PAN" TEXT,
    "City Originated" TEXT,
    "State Originated" TEXT,
    "Region" TEXT,
    "Cluster" TEXT,
    "Branch Name" TEXT,
    "Spend Description" TEXT,
    spmusa_adj TEXT,
    "Financial Year" TEXT,
    "Transaction Type" TEXT,
    "Transaction Type - Detail" TEXT,
    "Risky MCC" TEXT,
    "Country Risk" TEXT
);

CREATE TABLE IF NOT EXISTS pinelabs_t2l2_view (
    "Product Type" TEXT,
    "Value Date" TEXT,
    "Program Name" TEXT,
    channel TEXT,
    "Transaction Origin" TEXT,
    "Transaction Code" TEXT,
    "Transaction Type" TEXT,
    "Device Type" TEXT,
    "Device Number" TEXT,
    "Authorization Number" TEXT,
    arn TEXT,
    "Transaction Currency" TEXT,
    "Transaction Amount" TEXT,
    "Settlement Currency" TEXT,
    "Settlement Amount" TEXT,
    "Billing Currency" TEXT,
    "Billing Amount" TEXT,
    "Conversion Rate" TEXT,
    "Transaction Date" TEXT,
    "Markup Fee" TEXT,
    "Card Acceptor ID" TEXT,
    "Total Fees Currency" TEXT,
    "Total Fees & Charges" TEXT,
    "Reversal Flag" TEXT,
    "Terminal ID" TEXT,
    "ECOMM Indicator" TEXT,
    "UCAF Indicator" TEXT,
    "Transaction Fees" TEXT,
    "Tax Amount" TEXT,
    mcc TEXT,
    "Tolerance Type" TEXT,
    "Tolerance Unit" TEXT,
    "CBS Transaction ID" TEXT,
    "Foreign Currency Transaction" TEXT,
    "Agent Entity Name" TEXT,
    "Branch Entity ID" TEXT,
    "Branch Entity Name" TEXT,
    "Agency Name" TEXT,
    "Wallet Number" TEXT,
    "Trace Audit Number" TEXT,
    "Merchant Name & Location" TEXT,
    "Settlement Date" TEXT,
    "MultiClearing Indicator" TEXT,
    "MultiClearing Total Amount" TEXT,
    "MultiClearing Seq No" TEXT,
    "MultiClearing Seq Count" TEXT,
    "DR/CR to Cardholder" TEXT,
    "DCC Pre-Conversion Amount" TEXT,
    "DCC Pre-Conversion Currency" TEXT,
    "Corporate Name" TEXT,
    "Transaction Originated From" TEXT,
    "Device Number Alias" TEXT,
    memo TEXT,
    "Virtual Card Number" TEXT,
    "Cashback Amount" TEXT,
    "Cashback Currency" TEXT,
    "Partial Approval" TEXT,
    "Card Pack Id" TEXT,
    "Corporate Id" TEXT,
    "Travel Type" TEXT,
    "Token Transaction Type" TEXT,
    "Loyalty Points Earned" TEXT,
    "CUSTOM DATA 1" TEXT,
    "CUSTOM DATA 2" TEXT,
    "Reference Number" TEXT,
    "State/Province" TEXT,
    "Recurring Additional Data" TEXT,
    source_file TEXT,
    "Type" TEXT,
    "Country" TEXT,
    mcc_codes TEXT,
    "Merchant" TEXT,
    "City" TEXT,
    "PURPOSE" TEXT,
    "Segment" TEXT,
    "PAXNAME" TEXT,
    "PASSPORT NO" TEXT,
    "PAN NO" TEXT,
    "DOB" TEXT,
    "MOB" TEXT,
    "EMAIL" TEXT,
    "City Originated" TEXT,
    "State Originated" TEXT,
    "Region" TEXT,
    "Cluster" TEXT,
    "Branch Name" TEXT,
    "Channel" TEXT,
    "Settlement Amount Adj" TEXT,
    "Financial Year" TEXT,
    "Risky MCC" TEXT,
    "Country Risk" TEXT,
    "USD VALUE" TEXT
);

CREATE TABLE IF NOT EXISTS vegapay_spend_view (
    "Business Date" TEXT,
    "Customer ID" TEXT,
    "BIN" TEXT,
    "Product Description" TEXT,
    "AccountId" TEXT,
    "Account Number" TEXT,
    "Transaction Number" TEXT,
    "Card Holder Name" TEXT,
    "DOB" TEXT,
    "Passport Number" TEXT,
    "Cardholder Type" TEXT,
    "Corporate Name" TEXT,
    "Card Number" TEXT,
    "Card proxy Id" TEXT,
    "MCC" TEXT,
    "MCC Description" TEXT,
    "Mastercard Date" TEXT,
    "Mastercard Time" TEXT,
    "Days count" TEXT,
    "Transaction Amount" TEXT,
    "Transaction Currency" TEXT,
    "Dr/Cr" TEXT,
    "Posted Wallet Currency" TEXT,
    "Posted Transaction Wallet Amount" TEXT,
    "Posted Fee Amount" TEXT,
    "Posted Fee GST" TEXT,
    "Posted Markup Fee" TEXT,
    "Posted Markup Fee GST" TEXT,
    "Total CPF Posted Wallet Amount" TEXT,
    "Transaction Description" TEXT,
    "Decline Reason" TEXT,
    "Merchant Name" TEXT,
    "Long Adjustment Description" TEXT,
    "Transaction Id" TEXT,
    "Authorization Number" TEXT,
    "Mer Code" TEXT,
    "Merchant City" TEXT,
    "Merchant Country" TEXT,
    "RRN" TEXT,
    "Settlement Amount" TEXT,
    "Settlement Currency" TEXT,
    "Billing Amount" TEXT,
    "Billing Currency" TEXT,
    "Transaction Code" TEXT,
    "Transaction Code Narration" TEXT,
    "Terminal ID" TEXT,
    "Transaction Date" TEXT,
    "Transaction Time" TEXT,
    "ARN" TEXT,
    "MultiClearing Indicator" TEXT,
    "Transaction Type" TEXT,
    "Settlement Date" TEXT,
    "Settlement Time" TEXT,
    "Reversal Flag" TEXT,
    "ISIC Serial Number" TEXT,
    source_file TEXT,
    "Balance Enquiry Fee" TEXT,
    "Balance Enquiry Fee GST" TEXT,
    "Cash Withdrawal fee" TEXT,
    "Cash Withdrawal Fee GST" TEXT,
    program TEXT,
    "PAN" TEXT,
    "PURPOSE" TEXT,
    "Segment" TEXT,
    "City Originated" TEXT,
    "State Originated" TEXT,
    "Region" TEXT,
    "Cluster" TEXT,
    "Branch Name" TEXT,
    "Country" TEXT,
    "MCC Desc" TEXT,
    "Financial Year" TEXT,
    "Risky MCC" TEXT,
    "Country Risk" TEXT,
    "USD VALUE" TEXT
);

-- Expression indexes for 6-month scale queries
CREATE INDEX IF NOT EXISTS idx_visa_mcc ON visa_spend_view (TRIM(spmcat));
CREATE INDEX IF NOT EXISTS idx_visa_acct ON visa_spend_view (TRIM(spacct));
CREATE INDEX IF NOT EXISTS idx_pinelabs_mcc ON pinelabs_t2l2_view (TRIM(mcc_codes));
CREATE INDEX IF NOT EXISTS idx_pinelabs_pack ON pinelabs_t2l2_view (TRIM("Card Pack Id"));
CREATE INDEX IF NOT EXISTS idx_vegapay_mcc ON vegapay_spend_view (TRIM("MCC"));
CREATE INDEX IF NOT EXISTS idx_vegapay_acct ON vegapay_spend_view (TRIM("Account Number"));

-- -----------------------------------------------------------------------------
-- 2. Core TMS State Tables
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS tms_daily_flags (
    flag_date              DATE NOT NULL,
    card_provider          VARCHAR(20) NOT NULL CHECK (card_provider IN ('visa', 'pinelabs', 'vegapay')),
    account_number         VARCHAR(100) NOT NULL,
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

CREATE TABLE IF NOT EXISTS cardholder_verification (
    card_provider          VARCHAR(20) NOT NULL CHECK (card_provider IN ('visa', 'pinelabs', 'vegapay')),
    account_number         VARCHAR(100) NOT NULL,
    individual_name        VARCHAR(255),
    pan_no                 VARCHAR(30),
    is_verified            BOOLEAN NOT NULL DEFAULT FALSE,
    remark                 TEXT,
    verified_by            VARCHAR(100),
    verified_at            TIMESTAMPTZ,
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (card_provider, account_number)
);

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

-- =============================================================================
-- 4. SQL Views (Unified Transactions & Active Surveillance Feed)
-- =============================================================================

CREATE OR REPLACE VIEW v_unified_transactions AS
SELECT
    'visa'::varchar(20) AS card_provider,
    TRIM(spacct::text) AS account_number,
    TRIM(spname::text) AS individual_name,
    NULLIF(TRIM("PAN"::text), '') AS pan_no,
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
    NULLIF(TRIM("PAN"::text), '') AS pan_no,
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
