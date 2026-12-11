-- ==============================================================================
-- Task 1: TMS-ATM High-Risk Transaction Monitoring Alert Logic (T-SQL / MS SQL Server)
-- ==============================================================================
-- Card Providers: VISA, PineLabs, Vegapay
-- ATM MCCs: 6011 (Automated Cash), 6010 (Manual Cash), 6050 (Quasi-Cash), 6051 (Foreign Currency / Money Orders)
-- Primary Monitoring Date: Cardholder Transaction Date (spdate, Transaction Date, Transaction Date)
-- Alert Rule: Transaction Frequency > 3 AND Total USD Equivalent > $1500 per individual per day.
-- Currency Rule: For PineLabs and Vegapay, Non-USD transactions are excluded (only Billing Currency = 'USD' is processed).
-- Cumulative Watchlist Rule: >= 3 Consecutive Back-to-Back Flagged Days (handles month/year boundaries).
-- Output: 
--   1. Flagged individuals (+1 Alert with Date, Frequency, Total USD Equivalent)
--   2. Unmodified raw source records for all flagged individuals (or a selected individual).
--   3. 3-Day Consecutive Back-to-Back Watchlist & Full Transaction History Dossiers (Section 4).
-- ==============================================================================

-- ==============================================================================
-- 1. VISA SPEND TABLE
-- ==============================================================================
-- Assumed Table: [dbo].[visa_spend]
-- Primary Date: spdate (Format: DDMMYYYY / YYYY-MM-DD)
-- Target Date Parameter (Leave NULL to automatically run for yesterday in IST, or set 'YYYY-MM-DD'):
DECLARE @VisaTargetDate DATE = NULL; -- e.g. '2026-12-01'
SET @VisaTargetDate = COALESCE(
    @VisaTargetDate,
    CAST(DATEADD(DAY, -1, SYSDATETIMEOFFSET() AT TIME ZONE 'India Standard Time') AS DATE)
);
-- Optional Filter: Set to a specific Account Number for an individual report, or NULL for all flagged individuals:
DECLARE @VisaIndividualAccount VARCHAR(50) = NULL; -- e.g. 'P00000000002496445'

-- Query 1A: Flagged Individuals Alert Summary
;WITH VisaAtmFiltered AS (
    SELECT 
        spacct,
        spname,
        COALESCE(
            TRY_CONVERT(DATE, 
                LEFT(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 2) + '/' +
                SUBSTRING(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 3, 2) + '/' +
                RIGHT(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 4), 
                103
            ),
            TRY_CONVERT(DATE, spdate, 120),
            TRY_CONVERT(DATE, spdate)
        ) AS tx_date_normalized,
        ABS(TRY_CAST(REPLACE(CAST(spmusa AS VARCHAR(50)), ',', '') AS DECIMAL(18, 2))) AS usd_amount
    FROM [dbo].[visa_spend]
    WHERE COALESCE(
            TRY_CONVERT(DATE, 
                LEFT(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 2) + '/' +
                SUBSTRING(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 3, 2) + '/' +
                RIGHT(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 4), 
                103
            ),
            TRY_CONVERT(DATE, spdate, 120),
            TRY_CONVERT(DATE, spdate)
          ) = @VisaTargetDate
      AND LTRIM(RTRIM(CAST(spmcat AS VARCHAR(10)))) IN ('6011', '6010', '6050', '6051')
),
VisaFlaggedIndividuals AS (
    SELECT 
        spacct AS account_number,
        MAX(spname) AS individual_name,
        tx_date_normalized AS alert_date,
        COUNT(*) AS transaction_frequency,
        SUM(usd_amount) AS total_usd_equivalent,
        1 AS alert_count
    FROM VisaAtmFiltered
    GROUP BY spacct, tx_date_normalized
    HAVING COUNT(*) > 3 
       AND SUM(usd_amount) > 1500.00
)
SELECT * FROM VisaFlaggedIndividuals
ORDER BY total_usd_equivalent DESC;

-- Query 1B: Retrieve Full Unmodified Transactions for Flagged Individuals (All or Specific)
;WITH VisaFlaggedList AS (
    SELECT spacct
    FROM [dbo].[visa_spend]
    WHERE COALESCE(
            TRY_CONVERT(DATE, 
                LEFT(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 2) + '/' +
                SUBSTRING(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 3, 2) + '/' +
                RIGHT(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 4), 
                103
            ),
            TRY_CONVERT(DATE, spdate, 120),
            TRY_CONVERT(DATE, spdate)
          ) = @VisaTargetDate
      AND LTRIM(RTRIM(CAST(spmcat AS VARCHAR(10)))) IN ('6011', '6010', '6050', '6051')
    GROUP BY spacct
    HAVING COUNT(*) > 3 
       AND SUM(ABS(TRY_CAST(REPLACE(CAST(spmusa AS VARCHAR(50)), ',', '') AS DECIMAL(18, 2)))) > 1500.00
)
SELECT v.*
FROM [dbo].[visa_spend] v
INNER JOIN VisaFlaggedList f ON v.spacct = f.spacct
WHERE COALESCE(
        TRY_CONVERT(DATE, 
            LEFT(RIGHT('00000000' + LTRIM(RTRIM(CAST(v.spdate AS VARCHAR(8)))), 8), 2) + '/' +
            SUBSTRING(RIGHT('00000000' + LTRIM(RTRIM(CAST(v.spdate AS VARCHAR(8)))), 8), 3, 2) + '/' +
            RIGHT(RIGHT('00000000' + LTRIM(RTRIM(CAST(v.spdate AS VARCHAR(8)))), 8), 4), 
            103
        ),
        TRY_CONVERT(DATE, v.spdate, 120),
        TRY_CONVERT(DATE, v.spdate)
      ) = @VisaTargetDate
  AND LTRIM(RTRIM(CAST(v.spmcat AS VARCHAR(10)))) IN ('6011', '6010', '6050', '6051')
  AND (@VisaIndividualAccount IS NULL OR v.spacct = @VisaIndividualAccount)
ORDER BY v.spacct, v.sptime;
GO

-- ==============================================================================
-- 2. PINELABS SPEND TABLE
-- ==============================================================================
-- Assumed Table: [dbo].[pinelabs_spend]
-- Primary Date: [Transaction Date] (Format: 'DD/MM/YYYY HH:MM:SS', 'DD/MM/YYYY', or native DATETIME)
DECLARE @PineLabsTargetDate DATE = NULL; -- Leave NULL for yesterday (IST), or set 'YYYY-MM-DD'
SET @PineLabsTargetDate = COALESCE(
    @PineLabsTargetDate,
    CAST(DATEADD(DAY, -1, SYSDATETIMEOFFSET() AT TIME ZONE 'India Standard Time') AS DATE)
);
-- Optional Filter: Set to a specific Wallet Number for an individual report, or NULL for all flagged individuals:
DECLARE @PineLabsIndividualWallet VARCHAR(50) = NULL; -- e.g. '250602XXXXXX9022'

-- Query 2A: Flagged Individuals Alert Summary
;WITH PineAtmFiltered AS (
    SELECT 
        [Wallet Number] AS wallet_number,
        [Device Number] AS device_number,
        COALESCE(
            TRY_CONVERT(DATE, LEFT([Transaction Date], 10), 103),
            TRY_CONVERT(DATE, [Transaction Date], 120),
            TRY_CONVERT(DATE, [Transaction Date])
        ) AS tx_date_normalized,
        ABS(TRY_CAST(REPLACE([Billing Amount], ',', '') AS DECIMAL(18, 2))) AS usd_amount
    FROM [dbo].[pinelabs_spend]
    WHERE COALESCE(
            TRY_CONVERT(DATE, LEFT([Transaction Date], 10), 103),
            TRY_CONVERT(DATE, [Transaction Date], 120),
            TRY_CONVERT(DATE, [Transaction Date])
          ) = @PineLabsTargetDate
      AND LEFT(LTRIM(RTRIM([mcc])), 4) IN ('6011', '6010', '6050', '6051')
      AND UPPER(LTRIM(RTRIM(CAST([Billing Currency] AS VARCHAR(10))))) = 'USD'
),
PineFlaggedIndividuals AS (
    SELECT 
        wallet_number AS account_number,
        MAX(device_number) AS sample_masked_pan,
        tx_date_normalized AS alert_date,
        COUNT(*) AS transaction_frequency,
        SUM(usd_amount) AS total_usd_equivalent,
        1 AS alert_count
    FROM PineAtmFiltered
    GROUP BY wallet_number, tx_date_normalized
    HAVING COUNT(*) > 3 
       AND SUM(usd_amount) > 1500.00
)
SELECT * FROM PineFlaggedIndividuals
ORDER BY total_usd_equivalent DESC;

-- Query 2B: Retrieve Full Unmodified Transactions for Flagged Individuals (All or Specific)
;WITH PineFlaggedList AS (
    SELECT [Wallet Number] AS wallet_number
    FROM [dbo].[pinelabs_spend]
    WHERE COALESCE(
            TRY_CONVERT(DATE, LEFT([Transaction Date], 10), 103),
            TRY_CONVERT(DATE, [Transaction Date], 120),
            TRY_CONVERT(DATE, [Transaction Date])
          ) = @PineLabsTargetDate
      AND LEFT(LTRIM(RTRIM([mcc])), 4) IN ('6011', '6010', '6050', '6051')
      AND UPPER(LTRIM(RTRIM(CAST([Billing Currency] AS VARCHAR(10))))) = 'USD'
    GROUP BY [Wallet Number]
    HAVING COUNT(*) > 3 
       AND SUM(ABS(TRY_CAST(REPLACE([Billing Amount], ',', '') AS DECIMAL(18, 2)))) > 1500.00
)
SELECT p.*
FROM [dbo].[pinelabs_spend] p
INNER JOIN PineFlaggedList f ON p.[Wallet Number] = f.wallet_number
WHERE COALESCE(
        TRY_CONVERT(DATE, LEFT(p.[Transaction Date], 10), 103),
        TRY_CONVERT(DATE, p.[Transaction Date], 120),
        TRY_CONVERT(DATE, p.[Transaction Date])
      ) = @PineLabsTargetDate
  AND LEFT(LTRIM(RTRIM(p.[mcc])), 4) IN ('6011', '6010', '6050', '6051')
  AND UPPER(LTRIM(RTRIM(CAST(p.[Billing Currency] AS VARCHAR(10))))) = 'USD'
  AND (@PineLabsIndividualWallet IS NULL OR p.[Wallet Number] = @PineLabsIndividualWallet)
ORDER BY p.[Wallet Number], p.[Transaction Date];
GO

-- ==============================================================================
-- 3. VEGAPAY SPEND TABLE
-- ==============================================================================
-- Assumed Table: [dbo].[vegapay_spend]
-- Primary Date: [Transaction Date] (Format: 'DD-MM-YYYY', 'DD/MM/YYYY', or 'YYYY-MM-DD')
DECLARE @VegapayTargetDate DATE = NULL; -- Leave NULL for yesterday (IST), or set 'YYYY-MM-DD'
SET @VegapayTargetDate = COALESCE(
    @VegapayTargetDate,
    CAST(DATEADD(DAY, -1, SYSDATETIMEOFFSET() AT TIME ZONE 'India Standard Time') AS DATE)
);
-- Optional Filter: Set to a specific Account Number for an individual report, or NULL for all flagged individuals:
DECLARE @VegapayIndividualAccount VARCHAR(50) = NULL;

-- Query 3A: Flagged Individuals Alert Summary
;WITH VegapayAtmFiltered AS (
    SELECT 
        [Account Number] AS account_number,
        [Customer ID] AS customer_id,
        [Card Holder Name] AS cardholder_name,
        COALESCE(
            TRY_CONVERT(DATE, [Transaction Date], 105),           -- DD-MM-YYYY
            TRY_CONVERT(DATE, LEFT([Transaction Date], 10), 103),  -- DD/MM/YYYY
            TRY_CONVERT(DATE, [Transaction Date], 120),           -- YYYY-MM-DD
            TRY_CONVERT(DATE, [Transaction Date])
        ) AS tx_date_normalized,
        ABS(TRY_CAST(REPLACE([Billing Amount], ',', '') AS DECIMAL(18, 2))) AS usd_amount
    FROM [dbo].[vegapay_spend]
    WHERE COALESCE(
            TRY_CONVERT(DATE, [Transaction Date], 105),
            TRY_CONVERT(DATE, LEFT([Transaction Date], 10), 103),
            TRY_CONVERT(DATE, [Transaction Date], 120),
            TRY_CONVERT(DATE, [Transaction Date])
          ) = @VegapayTargetDate
      AND LTRIM(RTRIM(CAST([MCC] AS VARCHAR(10)))) IN ('6011', '6010', '6050', '6051')
      AND UPPER(LTRIM(RTRIM(CAST([Billing Currency] AS VARCHAR(10))))) = 'USD'
),
VegapayFlaggedIndividuals AS (
    SELECT 
        account_number,
        MAX(customer_id) AS customer_id,
        MAX(cardholder_name) AS individual_name,
        tx_date_normalized AS alert_date,
        COUNT(*) AS transaction_frequency,
        SUM(usd_amount) AS total_usd_equivalent,
        1 AS alert_count
    FROM VegapayAtmFiltered
    GROUP BY account_number, tx_date_normalized
    HAVING COUNT(*) > 3 
       AND SUM(usd_amount) > 1500.00
)
SELECT * FROM VegapayFlaggedIndividuals
ORDER BY total_usd_equivalent DESC;

-- Query 3B: Retrieve Full Unmodified Transactions for Flagged Individuals (All or Specific)
;WITH VegapayFlaggedList AS (
    SELECT [Account Number] AS account_number
    FROM [dbo].[vegapay_spend]
    WHERE COALESCE(
            TRY_CONVERT(DATE, [Transaction Date], 105),
            TRY_CONVERT(DATE, LEFT([Transaction Date], 10), 103),
            TRY_CONVERT(DATE, [Transaction Date], 120),
            TRY_CONVERT(DATE, [Transaction Date])
          ) = @VegapayTargetDate
      AND LTRIM(RTRIM(CAST([MCC] AS VARCHAR(10)))) IN ('6011', '6010', '6050', '6051')
      AND UPPER(LTRIM(RTRIM(CAST([Billing Currency] AS VARCHAR(10))))) = 'USD'
    GROUP BY [Account Number]
    HAVING COUNT(*) > 3 
       AND SUM(ABS(TRY_CAST(REPLACE([Billing Amount], ',', '') AS DECIMAL(18, 2)))) > 1500.00
)
SELECT vg.*
FROM [dbo].[vegapay_spend] vg
INNER JOIN VegapayFlaggedList f ON vg.[Account Number] = f.account_number
WHERE COALESCE(
        TRY_CONVERT(DATE, vg.[Transaction Date], 105),
        TRY_CONVERT(DATE, LEFT(vg.[Transaction Date], 10), 103),
        TRY_CONVERT(DATE, vg.[Transaction Date], 120),
        TRY_CONVERT(DATE, vg.[Transaction Date])
      ) = @VegapayTargetDate
  AND LTRIM(RTRIM(CAST(vg.[MCC] AS VARCHAR(10)))) IN ('6011', '6010', '6050', '6051')
  AND UPPER(LTRIM(RTRIM(CAST(vg.[Billing Currency] AS VARCHAR(10))))) = 'USD'
  AND (@VegapayIndividualAccount IS NULL OR vg.[Account Number] = @VegapayIndividualAccount)
ORDER BY vg.[Account Number], vg.[Transaction Date];
GO

-- ==============================================================================
-- 4. CUMULATIVE WATCHLIST: 3+ CONSECUTIVE BACK-TO-BACK FLAGGED DAYS
-- ==============================================================================
-- Mirrors AlertLedger.compute_consecutive_streaks() in Python:
-- An account enters the High-Risk Watchlist ONLY when it has >= @ConsecutiveThreshold
-- (default 3) consecutive back-to-back calendar days flagged (naturally spans
-- month/year boundaries such as 2026-11-29, 2026-11-30, 2026-12-01).
-- Non-consecutive gap days (e.g. Nov 02, Nov 04, Nov 06) remain under observation
-- with max_consecutive_streak = 1 and do NOT trigger a Full History Dossier.
-- ==============================================================================

DECLARE @ConsecutiveThreshold INT = 3;

-- 4A. VISA Watchlist Summary & Full History Extraction
;WITH VisaDailyAlerts AS (
    SELECT
        LTRIM(RTRIM(CAST(spacct AS VARCHAR(100)))) AS account_number,
        MAX(spname) AS individual_name,
        COALESCE(
            TRY_CONVERT(DATE,
                LEFT(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 2) + '/' +
                SUBSTRING(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 3, 2) + '/' +
                RIGHT(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 4),
                103
            ),
            TRY_CONVERT(DATE, spdate, 120),
            TRY_CONVERT(DATE, spdate)
        ) AS alert_date
    FROM [dbo].[visa_spend]
    WHERE LTRIM(RTRIM(CAST(spmcat AS VARCHAR(10)))) IN ('6011', '6010', '6050', '6051')
    GROUP BY
        LTRIM(RTRIM(CAST(spacct AS VARCHAR(100)))),
        COALESCE(
            TRY_CONVERT(DATE,
                LEFT(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 2) + '/' +
                SUBSTRING(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 3, 2) + '/' +
                RIGHT(RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8), 4),
                103
            ),
            TRY_CONVERT(DATE, spdate, 120),
            TRY_CONVERT(DATE, spdate)
        )
    HAVING COUNT(*) > 3
       AND SUM(ABS(TRY_CAST(REPLACE(CAST(spmusa AS VARCHAR(50)), ',', '') AS DECIMAL(18, 2)))) > 1500.00
),
VisaStreaks AS (
    SELECT
        account_number,
        individual_name,
        alert_date,
        DATEADD(DAY, -ROW_NUMBER() OVER (PARTITION BY account_number ORDER BY alert_date), alert_date) AS streak_group
    FROM VisaDailyAlerts
    WHERE alert_date IS NOT NULL
),
VisaStreakLengths AS (
    SELECT
        account_number,
        MAX(individual_name) AS individual_name,
        streak_group,
        COUNT(*) AS streak_length,
        MIN(alert_date) AS streak_start,
        MAX(alert_date) AS streak_end
    FROM VisaStreaks
    GROUP BY account_number, streak_group
),
VisaWatchlist AS (
    SELECT
        a.account_number,
        MAX(a.individual_name) AS individual_name,
        COUNT(DISTINCT a.alert_date) AS cumulative_alerts,
        MAX(s.streak_length) AS max_consecutive_streak,
        MIN(a.alert_date) AS first_flagged_date,
        MAX(a.alert_date) AS last_flagged_date
    FROM VisaDailyAlerts a
    INNER JOIN VisaStreakLengths s ON a.account_number = s.account_number
    GROUP BY a.account_number
    HAVING MAX(s.streak_length) >= @ConsecutiveThreshold
)
SELECT * FROM VisaWatchlist
ORDER BY max_consecutive_streak DESC, cumulative_alerts DESC;

-- 4B. PineLabs Watchlist Summary (3+ Consecutive Back-to-Back Days)
;WITH PineDailyAlerts AS (
    SELECT
        LTRIM(RTRIM(CAST([Wallet Number] AS VARCHAR(100)))) AS account_number,
        MAX([Device Number]) AS individual_name,
        COALESCE(
            TRY_CONVERT(DATE, [Transaction Date], 103),
            TRY_CONVERT(DATE, TRY_CONVERT(DATETIME, [Transaction Date], 103)),
            TRY_CONVERT(DATE, LEFT(LTRIM(RTRIM(CAST([Transaction Date] AS VARCHAR(30)))), 10), 103),
            TRY_CONVERT(DATE, [Transaction Date], 120),
            TRY_CONVERT(DATE, [Transaction Date])
        ) AS alert_date
    FROM [dbo].[pinelabs_spend]
    WHERE LEFT(LTRIM(RTRIM([mcc])), 4) IN ('6011', '6010', '6050', '6051')
      AND UPPER(LTRIM(RTRIM(CAST([Billing Currency] AS VARCHAR(10))))) = 'USD'
    GROUP BY
        LTRIM(RTRIM(CAST([Wallet Number] AS VARCHAR(100)))),
        COALESCE(
            TRY_CONVERT(DATE, [Transaction Date], 103),
            TRY_CONVERT(DATE, TRY_CONVERT(DATETIME, [Transaction Date], 103)),
            TRY_CONVERT(DATE, LEFT(LTRIM(RTRIM(CAST([Transaction Date] AS VARCHAR(30)))), 10), 103),
            TRY_CONVERT(DATE, [Transaction Date], 120),
            TRY_CONVERT(DATE, [Transaction Date])
        )
    HAVING COUNT(*) > 3
       AND SUM(ABS(TRY_CAST(REPLACE([Billing Amount], ',', '') AS DECIMAL(18, 2)))) > 1500.00
),
PineStreaks AS (
    SELECT
        account_number,
        individual_name,
        alert_date,
        DATEADD(DAY, -ROW_NUMBER() OVER (PARTITION BY account_number ORDER BY alert_date), alert_date) AS streak_group
    FROM PineDailyAlerts
    WHERE alert_date IS NOT NULL
),
PineStreakLengths AS (
    SELECT
        account_number,
        streak_group,
        COUNT(*) AS streak_length
    FROM PineStreaks
    GROUP BY account_number, streak_group
),
PineWatchlist AS (
    SELECT
        a.account_number,
        MAX(a.individual_name) AS individual_name,
        COUNT(DISTINCT a.alert_date) AS cumulative_alerts,
        MAX(s.streak_length) AS max_consecutive_streak,
        MIN(a.alert_date) AS first_flagged_date,
        MAX(a.alert_date) AS last_flagged_date
    FROM PineDailyAlerts a
    INNER JOIN PineStreakLengths s ON a.account_number = s.account_number
    GROUP BY a.account_number
    HAVING MAX(s.streak_length) >= @ConsecutiveThreshold
)
SELECT * FROM PineWatchlist
ORDER BY max_consecutive_streak DESC, cumulative_alerts DESC;

-- 4C. Vegapay Watchlist Summary (3+ Consecutive Back-to-Back Days)
;WITH VegaDailyAlerts AS (
    SELECT
        LTRIM(RTRIM(CAST([Account Number] AS VARCHAR(100)))) AS account_number,
        MAX([Card Holder Name]) AS individual_name,
        COALESCE(
            TRY_CONVERT(DATE, [Transaction Date], 105),
            TRY_CONVERT(DATE, LEFT(LTRIM(RTRIM(CAST([Transaction Date] AS VARCHAR(30)))), 10), 105),
            TRY_CONVERT(DATE, LEFT(LTRIM(RTRIM(CAST([Transaction Date] AS VARCHAR(30)))), 10), 103),
            TRY_CONVERT(DATE, [Transaction Date], 120),
            TRY_CONVERT(DATE, [Transaction Date])
        ) AS alert_date
    FROM [dbo].[vegapay_spend]
    WHERE LTRIM(RTRIM(CAST([MCC] AS VARCHAR(10)))) IN ('6011', '6010', '6050', '6051')
      AND UPPER(LTRIM(RTRIM(CAST([Billing Currency] AS VARCHAR(10))))) = 'USD'
    GROUP BY
        LTRIM(RTRIM(CAST([Account Number] AS VARCHAR(100)))),
        COALESCE(
            TRY_CONVERT(DATE, [Transaction Date], 105),
            TRY_CONVERT(DATE, LEFT(LTRIM(RTRIM(CAST([Transaction Date] AS VARCHAR(30)))), 10), 105),
            TRY_CONVERT(DATE, LEFT(LTRIM(RTRIM(CAST([Transaction Date] AS VARCHAR(30)))), 10), 103),
            TRY_CONVERT(DATE, [Transaction Date], 120),
            TRY_CONVERT(DATE, [Transaction Date])
        )
    HAVING COUNT(*) > 3
       AND SUM(ABS(TRY_CAST(REPLACE([Billing Amount], ',', '') AS DECIMAL(18, 2)))) > 1500.00
),
VegaStreaks AS (
    SELECT
        account_number,
        individual_name,
        alert_date,
        DATEADD(DAY, -ROW_NUMBER() OVER (PARTITION BY account_number ORDER BY alert_date), alert_date) AS streak_group
    FROM VegaDailyAlerts
    WHERE alert_date IS NOT NULL
),
VegaStreakLengths AS (
    SELECT
        account_number,
        streak_group,
        COUNT(*) AS streak_length
    FROM VegaStreaks
    GROUP BY account_number, streak_group
),
VegaWatchlist AS (
    SELECT
        a.account_number,
        MAX(a.individual_name) AS individual_name,
        COUNT(DISTINCT a.alert_date) AS cumulative_alerts,
        MAX(s.streak_length) AS max_consecutive_streak,
        MIN(a.alert_date) AS first_flagged_date,
        MAX(a.alert_date) AS last_flagged_date
    FROM VegaDailyAlerts a
    INNER JOIN VegaStreakLengths s ON a.account_number = s.account_number
    GROUP BY a.account_number
    HAVING MAX(s.streak_length) >= @ConsecutiveThreshold
)
SELECT * FROM VegaWatchlist
ORDER BY max_consecutive_streak DESC, cumulative_alerts DESC;
GO
