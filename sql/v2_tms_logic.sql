-- Contains the actual TMS-ATM Logic queries (MCCs 6011, 6010, 6050, 6051; daily count > 3 AND total USD > 1500.00)
-- Queries the assumed enriched database views directly (visa_spend_view, pinelabs_t2l2_view; Vegapay is in v2_schema.sql)
-- Note: These standalone queries still include cardholders who are already marked as verified (is_verified = TRUE),
-- because they do not check cardholder_verification. In the V2 pipeline (sql/v2_schema.sql), every rule breach is
-- still saved to tms_daily_flags, and verified cardholders are simply hidden from active alerts via v_active_daily_flags.
-- That way, their full breach history stays intact if they are ever unverified later.


-- VISA Logic
WITH visa_atm AS (
    SELECT
        TRIM(spacct::text) AS account_number,
        TRIM(spname::text) AS individual_name,
        NULLIF(TRIM("PAN"::text), '') AS pan_no,
        TRIM(spcard::text) AS masked_card_number,
        COALESCE(
            CASE WHEN TRIM(spdate::text) ~ '^\d{7,8}$' THEN TO_DATE(LPAD(TRIM(spdate::text), 8, '0'), 'DDMMYYYY') END,
            CASE WHEN TRIM(spbusd::text) ~ '^\d{4}-\d{2}-\d{2}' THEN TO_DATE(LEFT(TRIM(spbusd::text), 10), 'YYYY-MM-DD') END
        ) AS tx_date,
        TRIM(spmcat::text) AS mcc_code,
        ABS(NULLIF(REPLACE(TRIM(spmusa::text), ',', ''), '')::numeric(18,2)) AS usd_amount
    FROM visa_spend_view
    WHERE TRIM(spmcat::text) IN ('6011', '6010', '6050', '6051')
)
SELECT
    tx_date AS flag_date,
    account_number,
    MAX(individual_name) AS individual_name,
    MAX(pan_no) AS pan_no,
    MAX(masked_card_number) AS masked_card_number,
    COUNT(*) AS transaction_frequency,
    SUM(usd_amount) AS total_usd_equivalent
FROM visa_atm
WHERE tx_date IS NOT NULL
GROUP BY tx_date, account_number
HAVING COUNT(*) > 3 AND SUM(usd_amount) > 1500.00
ORDER BY tx_date DESC, total_usd_equivalent DESC;

-- Pinelabs Logic
WITH pinelabs_atm AS (
    SELECT
        TRIM("Card Pack Id"::text) AS card_pack_id,
        COALESCE(NULLIF(TRIM("PAXNAME"::text), ''), TRIM("Card Pack Id"::text)) AS individual_name,
        NULLIF(TRIM("PAN NO"::text), '') AS pan_no,
        TRIM("Device Number"::text) AS masked_card_number,
        COALESCE(
            CASE WHEN TRIM("Transaction Date"::text) ~ '^\d{2}/\d{2}/\d{4}' THEN TO_DATE(LEFT(TRIM("Transaction Date"::text), 10), 'DD/MM/YYYY') END,
            CASE WHEN TRIM("Value Date"::text) ~ '^\d{2}/\d{2}/\d{4}' THEN TO_DATE(LEFT(TRIM("Value Date"::text), 10), 'DD/MM/YYYY') END
        ) AS tx_date,
        TRIM(mcc_codes::text) AS mcc_code,
        ABS(NULLIF(REPLACE(TRIM("USD VALUE"::text), ',', ''), '')::numeric(18,2)) AS usd_amount
    FROM pinelabs_t2l2_view
    WHERE TRIM(mcc_codes::text) IN ('6011', '6010', '6050', '6051')
)
SELECT
    tx_date AS flag_date,
    card_pack_id,
    MAX(individual_name) AS individual_name,
    MAX(pan_no) AS pan_no,
    MAX(masked_card_number) AS masked_card_number,
    COUNT(*) AS transaction_frequency,
    SUM(usd_amount) AS total_usd_equivalent
FROM pinelabs_atm
WHERE tx_date IS NOT NULL
GROUP BY tx_date, card_pack_id
HAVING COUNT(*) > 3 AND SUM(usd_amount) > 1500.00
ORDER BY tx_date DESC, total_usd_equivalent DESC;


-- Vegapay Logic
WITH vegapay_atm AS (
    SELECT
        TRIM("Account Number"::text) AS account_number,
        TRIM("Card Holder Name"::text) AS individual_name,
        NULLIF(TRIM("PAN"::text), '') AS pan_no,
        TRIM("Card Number"::text) AS masked_card_number,
        COALESCE(
            CASE WHEN TRIM("Transaction Date"::text) ~ '^\d{2}-\d{2}-\d{4}$' THEN TO_DATE(TRIM("Transaction Date"::text), 'DD-MM-YYYY') END,
            CASE WHEN TRIM("Business Date"::text) ~ '^\d{4}-\d{2}-\d{2}' THEN TO_DATE(LEFT(TRIM("Business Date"::text), 10), 'YYYY-MM-DD') END
        ) AS tx_date,
        TRIM("MCC"::text) AS mcc_code,
        ABS(NULLIF(REPLACE(TRIM("USD VALUE"::text), ',', ''), '')::numeric(18,2)) AS usd_amount
    FROM vegapay_spend_view
    WHERE TRIM("MCC"::text) IN ('6011', '6010', '6050', '6051')
)
SELECT
    tx_date AS flag_date,
    account_number,
    MAX(individual_name) AS individual_name,
    MAX(pan_no) AS pan_no,
    MAX(masked_card_number) AS masked_card_number,
    COUNT(*) AS transaction_frequency,
    SUM(usd_amount) AS total_usd_equivalent
FROM vegapay_atm
WHERE tx_date IS NOT NULL
GROUP BY tx_date, account_number
HAVING COUNT(*) > 3 AND SUM(usd_amount) > 1500.00
ORDER BY tx_date DESC, total_usd_equivalent DESC;

