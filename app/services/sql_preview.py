"""CardLyze V2 SQL Preview Service.

Builds readable, runnable PostgreSQL queries corresponding to every KPI card,
freshness indicator, table preview, drawer history, and cron/proof panel
displayed in the V2 UI.

NOTE: Literal formatting in this module is strictly for read-only display in the
UI SQL inspection modal and is NEVER executed against PostgreSQL.
"""

from datetime import date
from typing import Any, Dict, List, Optional

from app.config import settings
from app.services.tms_cron_and_queries import (
    ACTIVE_DAILY_FLAGS_CTE,
    UNIFIED_TRANSACTIONS_CTE,
    VERIFIED_DAILY_FLAGS_CTE,
    _validate_provider,
)


def _sql_literal(value: Any, cast: Optional[str] = None) -> str:
    """Format a Python value as a readable SQL literal for display only."""
    if value is None:
        return f"NULL::{cast}" if cast else "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, date):
        return f"'{value.isoformat()}'::date"
    text = str(value).replace("\x00", "").replace("'", "''")
    suffix = f"::{cast}" if cast else ""
    return f"'{text}'{suffix}"


def _indent_cte(cte_sql: str, spaces: int = 4) -> str:
    pad = " " * spaces
    lines = [line.rstrip() for line in cte_sql.strip().splitlines()]
    return "\n".join(f"{pad}{line}" if line else "" for line in lines)


def build_sql_preview(
    preview_key: str,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    card_provider: Optional[str] = None,
    account_number: Optional[str] = None,
    mcc_code: Optional[str] = None,
    mcc_filter: Optional[str] = "all",
    include_verified: bool = False,
    q: Optional[str] = None,
    min_streak: Optional[int] = None,
    limit: int = 500,
    offset: int = 0,
    target_date: Optional[date] = None,
    cron_mode: Optional[str] = "single",
    post_verification_only: bool = False,
) -> Dict[str, Any]:
    """Return metadata and runnable PostgreSQL query text for a UI preview."""
    key = (preview_key or "").strip().lower()
    provider = _validate_provider(card_provider) if card_provider else None
    acct = account_number.strip() if account_number and account_number.strip() else None
    mcc = mcc_code.strip() if mcc_code and mcc_code.strip() else None
    streak_threshold = min_streak if min_streak is not None else settings.CUMULATIVE_ALERT_THRESHOLD

    unified_cte = _indent_cte(UNIFIED_TRANSACTIONS_CTE)
    active_cte = _indent_cte(ACTIVE_DAILY_FLAGS_CTE)
    verified_cte = _indent_cte(VERIFIED_DAILY_FLAGS_CTE)

    if key in ("freshness_visa", "freshness_pinelabs", "freshness_vegapay", "freshness_all"):
        provider_map = {
            "freshness_visa": ("visa", "Euronet (VISA)", "visa_spend_view"),
            "freshness_pinelabs": ("pinelabs", "PineLabs (Mastercard)", "pinelabs_t2l2_view"),
            "freshness_vegapay": ("vegapay", "VegaPay (Mastercard)", "vegapay_spend_view"),
        }
        if key == "freshness_all":
            sql = f"""WITH unified_transactions AS (
{unified_cte}
)
SELECT
    card_provider,
    COUNT(*) AS row_count,
    MIN(tx_date) AS min_date,
    MAX(tx_date) AS max_date
FROM unified_transactions
GROUP BY card_provider;"""
            return {
                "preview_key": key,
                "title": "Latest Transaction Data Loaded (All Providers)",
                "description": "Counts total loaded rows and finds the earliest/latest transaction dates across all 3 provider tables.",
                "sources": ["visa_spend_view", "pinelabs_t2l2_view", "vegapay_spend_view"],
                "sql": sql,
            }

        p_key, p_label, p_table = provider_map[key]
        sql = f"""WITH unified_transactions AS (
{unified_cte}
)
SELECT
    card_provider,
    COUNT(*) AS row_count,
    MIN(tx_date) AS min_date,
    MAX(tx_date) AS max_date
FROM unified_transactions
WHERE card_provider = {_sql_literal(p_key)}
GROUP BY card_provider;"""
        return {
            "preview_key": key,
            "title": f"Latest Transaction Data Loaded — {p_label}",
            "description": f"Computes row count and latest transaction date from {p_table} via the unified transaction normalization query.",
            "sources": [p_table],
            "sql": sql,
        }

    if key == "kpi_total_flags":
        sql = """SELECT
    COUNT(*) AS total_all_flags,
    MIN(flag_date) AS earliest_flag_date,
    MAX(flag_date) AS latest_flag_date
FROM tms_daily_flags;"""
        return {
            "preview_key": key,
            "title": "KPI: Flagged Days (All Time)",
            "description": "Counts all stored daily ATM limit breaches (cardholder-days) and determines the earliest and latest flagged dates in tms_daily_flags.",
            "sources": ["tms_daily_flags"],
            "sql": sql,
        }

    if key == "kpi_total_usd":
        sql = """SELECT
    COALESCE(SUM(total_usd_equivalent), 0)::numeric(18,2) AS total_all_usd,
    COUNT(*) AS total_all_flags
FROM tms_daily_flags;"""
        return {
            "preview_key": key,
            "title": "KPI: Total Flagged Amount (USD)",
            "description": "Sums the combined USD equivalent across all flagged cardholder-days stored in tms_daily_flags.",
            "sources": ["tms_daily_flags"],
            "sql": sql,
        }

    if key in ("kpi_watchlist", "watchlist"):
        sql = f"""WITH active_daily_flags AS (
{active_cte}
),
streaks AS (
    SELECT
        card_provider,
        account_number,
        individual_name,
        pan_no,
        flag_date,
        flag_date - (ROW_NUMBER() OVER (PARTITION BY card_provider, account_number ORDER BY flag_date))::int AS streak_grp
    FROM active_daily_flags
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
    MAX(s.pan_no) AS pan_no,
    COUNT(DISTINCT s.flag_date)::integer AS cumulative_alert_days,
    MAX(g.streak_len)::integer AS max_consecutive_streak,
    MIN(s.flag_date) AS first_flagged_date,
    MAX(s.flag_date) AS last_flagged_date
FROM streaks s
INNER JOIN grp_counts g
  ON s.card_provider = g.card_provider
 AND s.account_number = g.account_number
 AND s.streak_grp = g.streak_grp
GROUP BY s.card_provider, s.account_number
HAVING MAX(g.streak_len) >= {_sql_literal(streak_threshold)}
ORDER BY max_consecutive_streak DESC, cumulative_alert_days DESC;"""
        title = (
            "KPI: 3+ Days in a Row (Watchlist)"
            if key == "kpi_watchlist"
            else "Preview: 3+ Days in a Row Watchlist"
        )
        return {
            "preview_key": key,
            "title": title,
            "description": f"Uses a gaps-and-islands ROW_NUMBER() window function on unverified daily flags to find customers flagged on {streak_threshold}+ consecutive calendar days.",
            "sources": ["tms_daily_flags", "cardholder_verification"],
            "sql": sql,
        }

    if key == "kpi_verified":
        sql = """SELECT COUNT(*) AS cnt
FROM cardholder_verification
WHERE is_verified = TRUE;"""
        return {
            "preview_key": key,
            "title": "KPI: Verified Safe Customers",
            "description": "Counts distinct cardholders marked as Verified Safe (is_verified = TRUE), who are hidden from active alerts.",
            "sources": ["cardholder_verification"],
            "sql": sql,
        }

    if key == "alerts_flags":
        s_lit = _sql_literal(start_date, "date") if start_date else "(SELECT MIN(flag_date) FROM tms_daily_flags)"
        e_lit = _sql_literal(end_date, "date") if end_date else "(SELECT MAX(flag_date) FROM tms_daily_flags)"
        p_cond = _sql_literal(provider, "varchar")
        p_eq = _sql_literal(provider)
        a_cond = _sql_literal(acct, "varchar")
        a_eq = _sql_literal(acct)

        if include_verified:
            sql = f"""SELECT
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
WHERE f.flag_date BETWEEN {s_lit} AND {e_lit}
  AND ({p_cond} IS NULL OR f.card_provider = {p_eq})
  AND ({a_cond} IS NULL OR f.account_number = {a_eq})
ORDER BY f.flag_date DESC, f.total_usd_equivalent DESC;"""
        else:
            sql = f"""WITH active_daily_flags AS (
{active_cte}
)
SELECT
    flag_date,
    card_provider,
    account_number,
    individual_name,
    pan_no,
    masked_card_number,
    transaction_frequency,
    total_usd_equivalent,
    is_verified,
    remark,
    verified_at
FROM active_daily_flags
WHERE flag_date BETWEEN {s_lit} AND {e_lit}
  AND ({p_cond} IS NULL OR card_provider = {p_eq})
  AND ({a_cond} IS NULL OR account_number = {a_eq})
ORDER BY flag_date DESC, total_usd_equivalent DESC;"""
        return {
            "preview_key": key,
            "title": "Preview: Unreviewed Flagged Days",
            "description": "Queries tms_daily_flags left-joined with cardholder_verification (excluding verified safe customers) for the active date range, provider, and account filters.",
            "sources": ["tms_daily_flags", "cardholder_verification"],
            "sql": sql,
        }

    if key == "flagged_transactions":
        s_lit = _sql_literal(start_date, "date") if start_date else "(SELECT MIN(flag_date) FROM tms_daily_flags)"
        e_lit = _sql_literal(end_date, "date") if end_date else "(SELECT MAX(flag_date) FROM tms_daily_flags)"
        p_cond = _sql_literal(provider, "varchar")
        p_eq = _sql_literal(provider)
        a_cond = _sql_literal(acct, "varchar")
        a_eq = _sql_literal(acct)
        m_cond = _sql_literal(mcc, "varchar")
        m_eq = _sql_literal(mcc)

        sql = f"""WITH unified_transactions AS (
{unified_cte}
),
active_daily_flags AS (
{active_cte}
)
SELECT
    t.*,
    f.transaction_frequency AS daily_flag_frequency,
    f.total_usd_equivalent AS daily_flag_usd,
    f.is_verified
FROM unified_transactions t
INNER JOIN active_daily_flags f
   ON t.tx_date = f.flag_date
  AND t.card_provider = f.card_provider
  AND t.account_number = f.account_number
WHERE f.flag_date BETWEEN {s_lit} AND {e_lit}
  AND t.mcc_code IN ('6011', '6010', '6050', '6051')
  AND ({p_cond} IS NULL OR t.card_provider = {p_eq})
  AND ({a_cond} IS NULL OR t.account_number = {a_eq})
  AND ({m_cond} IS NULL OR t.mcc_code = {m_eq})
ORDER BY t.tx_date DESC, t.card_provider, t.account_number
LIMIT {int(limit)} OFFSET {int(offset)};"""
        return {
            "preview_key": key,
            "title": "Preview: Individual Flagged ATM Withdrawals",
            "description": "Joins all normalized transactions against unreviewed active_daily_flags to show every individual ATM withdrawal behind the daily alerts.",
            "sources": [
                "visa_spend_view",
                "pinelabs_t2l2_view",
                "vegapay_spend_view",
                "tms_daily_flags",
                "cardholder_verification",
            ],
            "sql": sql,
        }

    if key == "customer_search":
        search_q = (q or "").strip()
        pattern = f"%{search_q}%"
        p_cond = _sql_literal(provider, "varchar")
        p_eq = _sql_literal(provider)
        pat_lit = _sql_literal(pattern)
        sql = f"""WITH unified_transactions AS (
{unified_cte}
),
matched AS (
    SELECT
        t.card_provider,
        t.account_number,
        MAX(t.individual_name) AS individual_name,
        MAX(t.pan_no) AS pan_no,
        MAX(t.masked_card_number) AS masked_card_number,
        COUNT(*)::integer AS total_transactions,
        COUNT(*) FILTER (WHERE t.mcc_code IN ('6011', '6010', '6050', '6051'))::integer AS atm_transactions,
        MIN(t.tx_date) AS first_tx_date,
        MAX(t.tx_date) AS last_tx_date
    FROM unified_transactions t
    WHERE ({p_cond} IS NULL OR t.card_provider = {p_eq})
      AND (
          t.account_number ILIKE {pat_lit}
          OR COALESCE(t.pan_no, '') ILIKE {pat_lit}
          OR COALESCE(t.individual_name, '') ILIKE {pat_lit}
          OR COALESCE(t.masked_card_number, '') ILIKE {pat_lit}
      )
    GROUP BY t.card_provider, t.account_number
    ORDER BY total_transactions DESC
    LIMIT {int(limit) if limit != 500 else 50}
)
SELECT
    m.*,
    COALESCE(v.is_verified, FALSE) AS is_verified,
    v.remark
FROM matched m
LEFT JOIN cardholder_verification v
  ON m.card_provider = v.card_provider
 AND m.account_number = v.account_number;"""
        return {
            "preview_key": key,
            "title": "Preview: Customer Lookup Search",
            "description": "Searches across all 3 providers by account/pack ID, PAN, customer name, or masked card number and joins analyst verification status.",
            "sources": [
                "visa_spend_view",
                "pinelabs_t2l2_view",
                "vegapay_spend_view",
                "cardholder_verification",
            ],
            "sql": sql,
        }

    if key == "cardholder_history":
        p_lit = _sql_literal(provider or "")
        a_lit = _sql_literal(acct or "")
        s_cond = _sql_literal(start_date, "date")
        s_val = _sql_literal(start_date)
        e_cond = _sql_literal(end_date, "date")
        e_val = _sql_literal(end_date)

        mcc_mode = (mcc_filter or "all").strip().lower()
        if mcc_mode in ("", "all"):
            mcc_clause = ""
        elif mcc_mode == "atm_risk":
            mcc_clause = "\n  AND mcc_code IN ('6011', '6010', '6050', '6051')"
        else:
            mcc_clause = f"\n  AND mcc_code = {_sql_literal(mcc_filter.strip())}"

        sql = f"""WITH unified_transactions AS (
{unified_cte}
)
SELECT *
FROM unified_transactions
WHERE card_provider = {p_lit}
  AND account_number = {a_lit}
  AND ({s_cond} IS NULL OR tx_date >= {s_val})
  AND ({e_cond} IS NULL OR tx_date <= {e_val}){mcc_clause}
ORDER BY tx_date DESC
LIMIT {int(limit)} OFFSET {int(offset)};"""
        return {
            "preview_key": key,
            "title": "Preview: Cardholder Full Transaction History",
            "description": "Fetches all matching purchases and ATM withdrawals for the selected cardholder from the unified provider tables.",
            "sources": ["visa_spend_view", "pinelabs_t2l2_view", "vegapay_spend_view"],
            "sql": sql,
        }

    if key == "verified_list":
        sql = """SELECT
    card_provider,
    account_number,
    individual_name,
    pan_no,
    is_verified,
    remark,
    verified_by,
    verified_at,
    updated_at
FROM cardholder_verification
WHERE is_verified = TRUE
ORDER BY updated_at DESC;"""
        return {
            "preview_key": key,
            "title": "Preview: Verified Safe Customers",
            "description": "Lists all cardholders marked Verified Safe (is_verified = TRUE) along with analyst remarks and timestamps.",
            "sources": ["cardholder_verification"],
            "sql": sql,
        }

    if key == "verified_watchlist":
        pv_lit = _sql_literal(post_verification_only)
        sql = f"""WITH verified_daily_flags AS (
{verified_cte}
),
scoped_flags AS (
    SELECT *
    FROM verified_daily_flags
    WHERE ({pv_lit} = FALSE OR is_post_verification = TRUE)
),
streaks AS (
    SELECT
        card_provider,
        account_number,
        individual_name,
        pan_no,
        verified_at,
        remark,
        is_post_verification,
        flag_date,
        flag_date - (ROW_NUMBER() OVER (PARTITION BY card_provider, account_number ORDER BY flag_date))::int AS streak_grp
    FROM scoped_flags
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
    MAX(s.pan_no) AS pan_no,
    TRUE AS is_verified,
    COUNT(DISTINCT s.flag_date)::integer AS cumulative_alert_days,
    COUNT(DISTINCT s.flag_date) FILTER (WHERE s.is_post_verification)::integer AS post_verification_days,
    MAX(g.streak_len)::integer AS max_consecutive_streak,
    MIN(s.flag_date) AS first_flagged_date,
    MAX(s.flag_date) AS last_flagged_date,
    MAX(s.verified_at) AS verified_at,
    MAX(s.remark) AS remark
FROM streaks s
INNER JOIN grp_counts g
  ON s.card_provider = g.card_provider
 AND s.account_number = g.account_number
 AND s.streak_grp = g.streak_grp
GROUP BY s.card_provider, s.account_number
HAVING MAX(g.streak_len) >= {_sql_literal(streak_threshold)}
ORDER BY max_consecutive_streak DESC, post_verification_days DESC, cumulative_alert_days DESC;"""
        return {
            "preview_key": key,
            "title": "Preview: Verified Customers — 3+ Days in a Row Watchlist",
            "description": f"Uses a gaps-and-islands ROW_NUMBER() window function on verified customers' daily flags to detect {streak_threshold}+ consecutive breach days (including post-verification streaks).",
            "sources": ["tms_daily_flags", "cardholder_verification"],
            "sql": sql,
        }

    if key == "verified_flagged_transactions":
        s_cond = _sql_literal(start_date, "date")
        s_val = _sql_literal(start_date)
        e_cond = _sql_literal(end_date, "date")
        e_val = _sql_literal(end_date)
        p_cond = _sql_literal(provider, "varchar")
        p_eq = _sql_literal(provider)
        a_cond = _sql_literal(acct, "varchar")
        a_eq = _sql_literal(acct)
        m_cond = _sql_literal(mcc, "varchar")
        m_eq = _sql_literal(mcc)
        pv_lit = _sql_literal(post_verification_only)

        sql = f"""WITH unified_transactions AS (
{unified_cte}
),
verified_daily_flags AS (
{verified_cte}
)
SELECT
    t.*,
    f.transaction_frequency AS daily_flag_frequency,
    f.total_usd_equivalent AS daily_flag_usd,
    f.is_verified,
    f.verified_at,
    f.is_post_verification,
    f.remark
FROM unified_transactions t
INNER JOIN verified_daily_flags f
   ON t.tx_date = f.flag_date
  AND t.card_provider = f.card_provider
  AND t.account_number = f.account_number
WHERE t.mcc_code IN ('6011', '6010', '6050', '6051')
  AND ({s_cond} IS NULL OR f.flag_date >= {s_val})
  AND ({e_cond} IS NULL OR f.flag_date <= {e_val})
  AND ({p_cond} IS NULL OR t.card_provider = {p_eq})
  AND ({a_cond} IS NULL OR t.account_number = {a_eq})
  AND ({m_cond} IS NULL OR t.mcc_code = {m_eq})
  AND ({pv_lit} = FALSE OR f.is_post_verification = TRUE)
ORDER BY t.tx_date DESC, t.card_provider, t.account_number
LIMIT {int(limit)} OFFSET {int(offset)};"""
        return {
            "preview_key": key,
            "title": "Preview: Verified Customers — Individual Transaction Breaches",
            "description": "Joins normalized ATM withdrawals against verified_daily_flags to audit every individual transaction breach by verified safe customers.",
            "sources": [
                "visa_spend_view",
                "pinelabs_t2l2_view",
                "vegapay_spend_view",
                "tms_daily_flags",
                "cardholder_verification",
            ],
            "sql": sql,
        }

    if key == "proof_live_count":
        sql = f"""WITH unified_transactions AS (
{unified_cte}
),
live_flags AS (
    SELECT tx_date, card_provider, account_number
    FROM unified_transactions
    WHERE mcc_code IN ('6011', '6010', '6050', '6051')
    GROUP BY tx_date, card_provider, account_number
    HAVING COUNT(*) > {settings.FREQUENCY_THRESHOLD}
       AND SUM(usd_amount) > {settings.USD_THRESHOLD}
)
SELECT COUNT(*)::integer AS live_rule_count
FROM live_flags;"""
        return {
            "preview_key": key,
            "title": "Data Check: Live Count from Raw Data",
            "description": f"Re-computes the TMS-ATM rule (> {settings.FREQUENCY_THRESHOLD} withdrawals AND > ${settings.USD_THRESHOLD:,.2f} USD/day) directly from raw provider tables.",
            "sources": ["visa_spend_view", "pinelabs_t2l2_view", "vegapay_spend_view"],
            "sql": sql,
        }

    if key == "proof_stored_count":
        sql = """SELECT COUNT(*)::integer AS stored_flags_count
FROM tms_daily_flags;"""
        return {
            "preview_key": key,
            "title": "Data Check: Saved Daily Alerts Count",
            "description": "Counts total pre-aggregated daily alerts persisted in tms_daily_flags.",
            "sources": ["tms_daily_flags"],
            "sql": sql,
        }

    if key == "proof_parity_status":
        sql = f"""WITH unified_transactions AS (
{unified_cte}
),
live_flags AS (
    SELECT tx_date, card_provider, account_number
    FROM unified_transactions
    WHERE mcc_code IN ('6011', '6010', '6050', '6051')
    GROUP BY tx_date, card_provider, account_number
    HAVING COUNT(*) > {settings.FREQUENCY_THRESHOLD}
       AND SUM(usd_amount) > {settings.USD_THRESHOLD}
)
SELECT
    (SELECT COUNT(*)::integer FROM live_flags) AS live_rule_count,
    (SELECT COUNT(*)::integer FROM tms_daily_flags) AS stored_flags_count,
    ((SELECT COUNT(*)::integer FROM live_flags) = (SELECT COUNT(*)::integer FROM tms_daily_flags)) AS parity_match;"""
        return {
            "preview_key": key,
            "title": "Data Check: Raw Data vs. Saved Alerts Parity",
            "description": "Compares the live count computed from raw transaction tables against stored rows in tms_daily_flags to verify 100% parity.",
            "sources": [
                "visa_spend_view",
                "pinelabs_t2l2_view",
                "vegapay_spend_view",
                "tms_daily_flags",
            ],
            "sql": sql,
        }

    if key == "proof_by_provider":
        sql = """SELECT
    card_provider,
    COUNT(*)::integer AS flagged_account_days,
    COUNT(DISTINCT account_number)::integer AS distinct_accounts,
    COALESCE(SUM(total_usd_equivalent), 0)::numeric(18,2) AS total_usd
FROM tms_daily_flags
GROUP BY card_provider
ORDER BY flagged_account_days DESC;"""
        return {
            "preview_key": key,
            "title": "Data Check: Stored Flags by Card Provider",
            "description": "Aggregates flagged cardholder-days, distinct accounts, and total USD per card provider in tms_daily_flags.",
            "sources": ["tms_daily_flags"],
            "sql": sql,
        }

    if key == "cron_recent_dates":
        sql = """SELECT
    flag_date,
    COUNT(*)::integer AS flag_count,
    COALESCE(SUM(total_usd_equivalent), 0)::numeric(18,2) AS total_usd,
    MAX(created_at) AS last_updated_at
FROM tms_daily_flags
GROUP BY flag_date
ORDER BY flag_date DESC
LIMIT 10;"""
        return {
            "preview_key": key,
            "title": "Daily Scan History: Recent Flagged Dates",
            "description": "Shows the 10 most recent flagged dates stored in tms_daily_flags along with daily alert counts and timestamps.",
            "sources": ["tms_daily_flags"],
            "sql": sql,
        }

    if key == "cron_run_result":
        mode = (cron_mode or "single").strip().lower()
        if mode == "backfill":
            s_cond = _sql_literal(start_date, "date")
            e_cond = _sql_literal(end_date, "date")
            sql = f"""WITH unified_transactions AS (
{unified_cte}
),
bounds AS (
    SELECT
        COALESCE({s_cond}, MIN(tx_date)) AS dt_start,
        COALESCE({e_cond}, MAX(tx_date)) AS dt_end
    FROM unified_transactions
    WHERE tx_date IS NOT NULL
),
upserted AS (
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
        COUNT(*)::integer AS transaction_frequency,
        SUM(t.usd_amount)::numeric(18,2) AS total_usd_equivalent
    FROM unified_transactions t
    CROSS JOIN bounds b
    WHERE b.dt_start IS NOT NULL
      AND t.tx_date BETWEEN b.dt_start AND b.dt_end
      AND t.mcc_code IN ('6011', '6010', '6050', '6051')
    GROUP BY t.tx_date, t.card_provider, t.account_number
    HAVING COUNT(*) > {settings.FREQUENCY_THRESHOLD}
       AND SUM(t.usd_amount) > {settings.USD_THRESHOLD}
    ON CONFLICT (flag_date, card_provider, account_number)
    DO UPDATE SET
        individual_name       = EXCLUDED.individual_name,
        pan_no                = EXCLUDED.pan_no,
        masked_card_number    = EXCLUDED.masked_card_number,
        transaction_frequency = EXCLUDED.transaction_frequency,
        total_usd_equivalent  = EXCLUDED.total_usd_equivalent,
        created_at            = NOW()
    RETURNING flag_date, card_provider, account_number
)
SELECT
    (SELECT dt_start FROM bounds) AS start_date,
    (SELECT dt_end FROM bounds) AS end_date,
    COUNT(*) AS flags_upserted
FROM upserted;"""
            return {
                "preview_key": key,
                "title": "Latest Scan Result: Historical Backfill Upsert",
                "description": "Scans all available transaction dates and upserts daily ATM limit breaches into tms_daily_flags.",
                "sources": [
                    "visa_spend_view",
                    "pinelabs_t2l2_view",
                    "vegapay_spend_view",
                    "tms_daily_flags",
                ],
                "sql": sql,
            }

        t_cond = _sql_literal(target_date, "date")
        sql = f"""WITH target AS (
    SELECT COALESCE({t_cond}, (NOW() AT TIME ZONE 'Asia/Kolkata')::date - 1) AS dt
),
unified_transactions AS (
{unified_cte}
),
upserted AS (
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
        COUNT(*)::integer AS transaction_frequency,
        SUM(t.usd_amount)::numeric(18,2) AS total_usd_equivalent
    FROM unified_transactions t
    CROSS JOIN target
    WHERE t.tx_date = target.dt
      AND t.mcc_code IN ('6011', '6010', '6050', '6051')
    GROUP BY t.tx_date, t.card_provider, t.account_number
    HAVING COUNT(*) > {settings.FREQUENCY_THRESHOLD}
       AND SUM(t.usd_amount) > {settings.USD_THRESHOLD}
    ON CONFLICT (flag_date, card_provider, account_number)
    DO UPDATE SET
        individual_name       = EXCLUDED.individual_name,
        pan_no                = EXCLUDED.pan_no,
        masked_card_number    = EXCLUDED.masked_card_number,
        transaction_frequency = EXCLUDED.transaction_frequency,
        total_usd_equivalent  = EXCLUDED.total_usd_equivalent,
        created_at            = NOW()
    RETURNING flag_date, card_provider, account_number, individual_name, transaction_frequency, total_usd_equivalent, created_at
)
SELECT
    (SELECT dt FROM target) AS target_date,
    u.flag_date,
    u.card_provider,
    u.account_number,
    u.individual_name,
    u.transaction_frequency,
    u.total_usd_equivalent,
    COALESCE(v.is_verified, FALSE) AS is_verified_suppressed,
    u.created_at
FROM (SELECT 1) dummy
LEFT JOIN upserted u ON TRUE
LEFT JOIN cardholder_verification v
  ON u.card_provider = v.card_provider
 AND u.account_number = v.account_number;"""
        return {
            "preview_key": key,
            "title": "Latest Scan Result: Daily IST Scan Upsert",
            "description": "Scans the selected date (or yesterday IST if blank) and upserts ATM limit breaches into tms_daily_flags.",
            "sources": [
                "visa_spend_view",
                "pinelabs_t2l2_view",
                "vegapay_spend_view",
                "tms_daily_flags",
                "cardholder_verification",
            ],
            "sql": sql,
        }

    raise ValueError(f"Unknown preview_key '{preview_key}'.")
