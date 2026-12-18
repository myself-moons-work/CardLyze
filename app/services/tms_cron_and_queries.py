"""CardLyze V2 PostgreSQL TMS-ATM Service.

Implements the SQL-first PostgreSQL workflow defined in
docs/CARDLYZE_V2_ENRICHED_SQL_ARCHITECTURE.md:
- Daily IST cron flag aggregation into `tms_daily_flags`
- Historical backfill into `tms_daily_flags`
- Previews 1-5 (`v_active_daily_flags`, `v_unified_transactions`, `cardholder_verification`)
- Analyst verification (`Yes`/`No` + `Remark`) with audit trail
- Cumulative 3+ consecutive back-to-back days watchlist
"""

from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
import logging
from typing import Any, Dict, Iterable, List, Optional

from app.config import settings

logger = logging.getLogger(__name__)

VALID_PROVIDERS = ("visa", "pinelabs", "vegapay")
ATM_MCCS = ("6011", "6010", "6050", "6051")

ACTIVE_DAILY_FLAGS_CTE = """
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
WHERE COALESCE(v.is_verified, FALSE) = FALSE
"""

VERIFIED_DAILY_FLAGS_CTE = """
SELECT
    f.flag_date,
    f.card_provider,
    f.account_number,
    f.individual_name,
    COALESCE(f.pan_no, v.pan_no) AS pan_no,
    f.masked_card_number,
    f.transaction_frequency,
    f.total_usd_equivalent,
    v.is_verified,
    v.remark,
    v.verified_by,
    v.verified_at,
    (f.flag_date > (v.verified_at AT TIME ZONE 'Asia/Kolkata')::date) AS is_post_verification
FROM tms_daily_flags f
INNER JOIN cardholder_verification v
  ON f.card_provider = v.card_provider
 AND f.account_number = v.account_number
WHERE v.is_verified = TRUE
"""

UNIFIED_TRANSACTIONS_CTE = """
SELECT
    'visa'::varchar(20) AS card_provider,
    TRIM(spacct::text) AS account_number,
    TRIM(spname::text) AS individual_name,
    NULLIF(TRIM("PAN"::text), '') AS pan_no,
    TRIM(spcard::text) AS masked_card_number,
    COALESCE(
        CASE WHEN TRIM(spdate::text) ~ '^\\d{7,8}$' THEN TO_DATE(LPAD(TRIM(spdate::text), 8, '0'), 'DDMMYYYY') END,
        CASE WHEN TRIM(spbusd::text) ~ '^\\d{4}-\\d{2}-\\d{2}' THEN TO_DATE(LEFT(TRIM(spbusd::text), 10), 'YYYY-MM-DD') END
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
        CASE WHEN TRIM("Transaction Date"::text) ~ '^\\d{2}/\\d{2}/\\d{4}' THEN TO_DATE(LEFT(TRIM("Transaction Date"::text), 10), 'DD/MM/YYYY') END,
        CASE WHEN TRIM("Value Date"::text) ~ '^\\d{2}/\\d{2}/\\d{4}' THEN TO_DATE(LEFT(TRIM("Value Date"::text), 10), 'DD/MM/YYYY') END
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
        CASE WHEN TRIM("Transaction Date"::text) ~ '^\\d{2}-\\d{2}-\\d{4}$' THEN TO_DATE(TRIM("Transaction Date"::text), 'DD-MM-YYYY') END,
        CASE WHEN TRIM("Business Date"::text) ~ '^\\d{4}-\\d{2}-\\d{2}' THEN TO_DATE(LEFT(TRIM("Business Date"::text), 10), 'YYYY-MM-DD') END
    ) AS tx_date,
    TRIM("MCC"::text) AS mcc_code,
    ABS(NULLIF(REPLACE(TRIM("USD VALUE"::text), ',', ''), '')::numeric(18,2)) AS usd_amount,
    "Transaction Code Narration" AS transaction_type,
    "Merchant Name" AS merchant_name,
    "Country" AS merchant_country,
    "Dr/Cr" AS dr_cr,
    source_file
FROM vegapay_spend_view
"""


def _import_psycopg():
    """Import psycopg lazily so non-DB unit tests still run if driver is absent."""
    import psycopg
    from psycopg.rows import dict_row

    return psycopg, dict_row


def _serialize_value(val: Any) -> Any:
    """Convert PostgreSQL types (date, datetime, Decimal) to JSON-safe Python values."""
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, Decimal):
        return float(val)
    return val


def _serialize_rows(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{k: _serialize_value(v) for k, v in row.items()} for row in rows]


def _validate_provider(card_provider: Optional[str]) -> Optional[str]:
    if card_provider is None or str(card_provider).strip() == "" or str(card_provider).strip().lower() == "all":
        return None
    normalized = str(card_provider).strip().lower()
    if normalized not in VALID_PROVIDERS:
        raise ValueError(f"Unsupported card_provider '{card_provider}'. Expected one of {VALID_PROVIDERS}.")
    return normalized


class V2PostgreSQLService:
    """PostgreSQL-backed TMS-ATM service for CardLyze Version 2."""

    def __init__(self, dsn: Optional[str] = None):
        self._dsn = dsn

    @property
    def dsn(self) -> str:
        return self._dsn or settings.get_pg_dsn()

    @contextmanager
    def _connection(self):
        psycopg, dict_row = _import_psycopg()
        conn = psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def check_db_health(self) -> Dict[str, Any]:
        """Verify PostgreSQL connectivity and report V2 table/view row counts."""
        try:
            with self._connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT version() AS pg_version, (NOW() AT TIME ZONE 'Asia/Kolkata')::date - 1 AS yesterday_ist")
                    meta = cur.fetchone()
                    counts: Dict[str, Optional[int]] = {}
                    for table in (
                        "visa_spend_view",
                        "pinelabs_t2l2_view",
                        "vegapay_spend_view",
                        "tms_daily_flags",
                        "cardholder_verification",
                    ):
                        try:
                            cur.execute(f"SELECT COUNT(*) AS cnt FROM {table}")
                            counts[table] = int(cur.fetchone()["cnt"])
                        except Exception:
                            conn.rollback()
                            counts[table] = None
                    return {
                        "connected": True,
                        "pg_version": meta["pg_version"],
                        "yesterday_ist": _serialize_value(meta["yesterday_ist"]),
                        "table_counts": counts,
                    }
        except Exception as exc:
            return {
                "connected": False,
                "error": str(exc),
                "table_counts": {},
            }

    # -------------------------------------------------------------------------
    # Daily IST Cron Job (called on-demand via POST /api/v2/cron/run)
    # -------------------------------------------------------------------------
    def run_daily_tms_cron(self, target_date: Optional[date] = None) -> Dict[str, Any]:
        """Aggregate ATM breaches for target_date (default: yesterday IST) into tms_daily_flags."""
        sql = f"""
        WITH target AS (
            SELECT COALESCE(%s::date, (NOW() AT TIME ZONE 'Asia/Kolkata')::date - 1) AS dt
        ),
        unified_transactions AS (
            {UNIFIED_TRANSACTIONS_CTE}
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
            HAVING COUNT(*) > %s
               AND SUM(t.usd_amount) > %s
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
         AND u.account_number = v.account_number;
        """
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, (target_date, settings.FREQUENCY_THRESHOLD, settings.USD_THRESHOLD))
                rows = cur.fetchall()
                dt_val = _serialize_value(rows[0]["target_date"]) if rows else _serialize_value(target_date)
                upserted_rows = [
                    {
                        "flag_date": _serialize_value(r["flag_date"]),
                        "card_provider": r["card_provider"],
                        "account_number": r["account_number"],
                        "individual_name": r["individual_name"],
                        "transaction_frequency": int(r["transaction_frequency"]),
                        "total_usd_equivalent": float(r["total_usd_equivalent"]),
                        "is_verified_suppressed": bool(r["is_verified_suppressed"]),
                    }
                    for r in rows
                    if r["account_number"] is not None
                ]
                suppressed = sum(1 for r in upserted_rows if r["is_verified_suppressed"])
                total_usd = round(sum(r["total_usd_equivalent"] for r in upserted_rows), 2)
                return {
                    "target_date": dt_val,
                    "flags_upserted": len(upserted_rows),
                    "active_unverified_count": len(upserted_rows) - suppressed,
                    "suppressed_verified_count": suppressed,
                    "total_usd": total_usd,
                    "upserted_rows": upserted_rows,
                }

    def backfill_tms_flags(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> Dict[str, Any]:
        """Seed tms_daily_flags across a historical date range (or all available dates)."""
        sql = f"""
        WITH unified_transactions AS (
            {UNIFIED_TRANSACTIONS_CTE}
        ),
        bounds AS (
            SELECT
                COALESCE(%s::date, MIN(tx_date)) AS dt_start,
                COALESCE(%s::date, MAX(tx_date)) AS dt_end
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
            HAVING COUNT(*) > %s
               AND SUM(t.usd_amount) > %s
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
        FROM upserted;
        """
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, (start_date, end_date, settings.FREQUENCY_THRESHOLD, settings.USD_THRESHOLD))
                row = cur.fetchone()
                return {
                    "start_date": _serialize_value(row["start_date"]),
                    "end_date": _serialize_value(row["end_date"]),
                    "flags_upserted": int(row["flags_upserted"]),
                }

    def get_v2_summary(self, target_date: Optional[date] = None) -> Dict[str, Any]:
        """Return dashboard KPIs for target_date (defaults to yesterday IST, with latest flag date info)."""
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        COALESCE(%s::date, (NOW() AT TIME ZONE 'Asia/Kolkata')::date - 1) AS active_date,
                        (SELECT MAX(flag_date) FROM tms_daily_flags) AS latest_flag_date,
                        (SELECT MIN(flag_date) FROM tms_daily_flags) AS earliest_flag_date
                    """,
                    (target_date,),
                )
                dates_row = cur.fetchone()
                active_date = dates_row["active_date"]

                cur.execute(
                    f"""
                    WITH active_daily_flags AS (
                        {ACTIVE_DAILY_FLAGS_CTE}
                    )
                    SELECT
                        card_provider,
                        COUNT(*) AS flag_count,
                        COALESCE(SUM(total_usd_equivalent), 0)::numeric(18,2) AS total_usd
                    FROM active_daily_flags
                    WHERE flag_date = %s
                    GROUP BY card_provider
                    """,
                    (active_date,),
                )
                by_provider = {p: {"flag_count": 0, "total_usd": 0.0} for p in VALID_PROVIDERS}
                for row in cur.fetchall():
                    by_provider[row["card_provider"]] = {
                        "flag_count": int(row["flag_count"]),
                        "total_usd": float(row["total_usd"]),
                    }

                cur.execute("SELECT COUNT(*) AS cnt FROM cardholder_verification WHERE is_verified = TRUE")
                verified_count = int(cur.fetchone()["cnt"])

                cur.execute(
                    """
                    SELECT
                        COUNT(*) AS total_all_flags,
                        COALESCE(SUM(total_usd_equivalent), 0)::numeric(18,2) AS total_all_usd,
                        MAX(created_at) AS last_cron_at
                    FROM tms_daily_flags
                    """
                )
                all_meta = cur.fetchone()

                cur.execute(
                    f"""
                    WITH unified_transactions AS (
                        {UNIFIED_TRANSACTIONS_CTE}
                    )
                    SELECT
                        card_provider,
                        COUNT(*) AS row_count,
                        MIN(tx_date) AS min_date,
                        MAX(tx_date) AS max_date
                    FROM unified_transactions
                    GROUP BY card_provider
                    """
                )
                freshness = {p: {"row_count": 0, "min_date": None, "max_date": None} for p in VALID_PROVIDERS}
                for row in cur.fetchall():
                    freshness[row["card_provider"]] = {
                        "row_count": int(row["row_count"]),
                        "min_date": _serialize_value(row["min_date"]),
                        "max_date": _serialize_value(row["max_date"]),
                    }

                watchlist = self.get_consecutive_watchlist(min_streak=settings.CUMULATIVE_ALERT_THRESHOLD)

                return {
                    "active_date": _serialize_value(active_date),
                    "latest_flag_date": _serialize_value(dates_row["latest_flag_date"]),
                    "earliest_flag_date": _serialize_value(dates_row["earliest_flag_date"]),
                    "total_active_flags": sum(v["flag_count"] for v in by_provider.values()),
                    "total_active_usd": round(sum(v["total_usd"] for v in by_provider.values()), 2),
                    "total_all_flags": int(all_meta["total_all_flags"]),
                    "total_all_usd": float(all_meta["total_all_usd"]),
                    "last_cron_at": _serialize_value(all_meta["last_cron_at"]),
                    "by_provider": by_provider,
                    "provider_freshness": freshness,
                    "verified_cardholders_count": verified_count,
                    "watchlist_count": len(watchlist),
                }

    def get_daily_flags(
        self,
        start_date: date,
        end_date: date,
        card_provider: Optional[str] = None,
        account_number: Optional[str] = None,
        include_verified: bool = False,
    ) -> List[Dict[str, Any]]:
        """Preview 1 & 2: Active (or all) flagged cardholders in date range."""
        provider = _validate_provider(card_provider)
        acct = account_number.strip() if account_number and account_number.strip() else None

        if include_verified:
            sql = """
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
            WHERE f.flag_date BETWEEN %s AND %s
              AND (%s::varchar IS NULL OR f.card_provider = %s)
              AND (%s::varchar IS NULL OR f.account_number = %s)
            ORDER BY f.flag_date DESC, f.total_usd_equivalent DESC
            """
        else:
            sql = f"""
            WITH active_daily_flags AS (
                {ACTIVE_DAILY_FLAGS_CTE}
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
            WHERE flag_date BETWEEN %s AND %s
              AND (%s::varchar IS NULL OR card_provider = %s)
              AND (%s::varchar IS NULL OR account_number = %s)
            ORDER BY flag_date DESC, total_usd_equivalent DESC
            """

        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, (start_date, end_date, provider, provider, acct, acct))
                return _serialize_rows(cur.fetchall())

    def get_flagged_transactions(
        self,
        start_date: date,
        end_date: date,
        card_provider: Optional[str] = None,
        account_number: Optional[str] = None,
        mcc_code: Optional[str] = None,
        limit: int = 500,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Preview 3: All ATM transactions breaking TMS rules (excluding verified cardholders)."""
        provider = _validate_provider(card_provider)
        acct = account_number.strip() if account_number and account_number.strip() else None
        mcc = mcc_code.strip() if mcc_code and mcc_code.strip() else None

        count_sql = f"""
        WITH unified_transactions AS (
            {UNIFIED_TRANSACTIONS_CTE}
        ),
        active_daily_flags AS (
            {ACTIVE_DAILY_FLAGS_CTE}
        )
        SELECT COUNT(*) AS cnt
        FROM unified_transactions t
        INNER JOIN active_daily_flags f
           ON t.tx_date = f.flag_date
          AND t.card_provider = f.card_provider
          AND t.account_number = f.account_number
        WHERE f.flag_date BETWEEN %s AND %s
          AND t.mcc_code IN ('6011', '6010', '6050', '6051')
          AND (%s::varchar IS NULL OR t.card_provider = %s)
          AND (%s::varchar IS NULL OR t.account_number = %s)
          AND (%s::varchar IS NULL OR t.mcc_code = %s)
        """
        data_sql = f"""
        WITH unified_transactions AS (
            {UNIFIED_TRANSACTIONS_CTE}
        ),
        active_daily_flags AS (
            {ACTIVE_DAILY_FLAGS_CTE}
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
        WHERE f.flag_date BETWEEN %s AND %s
          AND t.mcc_code IN ('6011', '6010', '6050', '6051')
          AND (%s::varchar IS NULL OR t.card_provider = %s)
          AND (%s::varchar IS NULL OR t.account_number = %s)
          AND (%s::varchar IS NULL OR t.mcc_code = %s)
        ORDER BY t.tx_date DESC, t.card_provider, t.account_number
        LIMIT %s OFFSET %s
        """
        with self._connection() as conn:
            with conn.cursor() as cur:
                params_base = (start_date, end_date, provider, provider, acct, acct, mcc, mcc)
                cur.execute(count_sql, params_base)
                total = int(cur.fetchone()["cnt"])
                cur.execute(data_sql, (*params_base, limit, offset))
                return {
                    "total_rows": total,
                    "rows": _serialize_rows(cur.fetchall()),
                }

    def get_cardholder_history(
        self,
        card_provider: str,
        account_number: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        mcc_filter: Optional[str] = None,
        limit: int = 500,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Preview 4: Full transaction history for a specific cardholder with optional date & MCC filters."""
        provider = _validate_provider(card_provider)
        if not provider:
            raise ValueError("card_provider is required for cardholder history.")
        acct = account_number.strip()
        if not acct:
            raise ValueError("account_number is required for cardholder history.")

        mcc_mode = (mcc_filter or "all").strip().lower()
        if mcc_mode in ("", "all"):
            mcc_clause = ""
            mcc_params: tuple = ()
        elif mcc_mode == "atm_risk":
            mcc_clause = "AND mcc_code IN ('6011', '6010', '6050', '6051')"
            mcc_params = ()
        else:
            mcc_clause = "AND mcc_code = %s"
            mcc_params = (mcc_filter.strip(),)

        count_sql = f"""
        WITH unified_transactions AS (
            {UNIFIED_TRANSACTIONS_CTE}
        )
        SELECT COUNT(*) AS cnt
        FROM unified_transactions
        WHERE card_provider = %s
          AND account_number = %s
          AND (%s::date IS NULL OR tx_date >= %s)
          AND (%s::date IS NULL OR tx_date <= %s)
          {mcc_clause}
        """
        data_sql = f"""
        WITH unified_transactions AS (
            {UNIFIED_TRANSACTIONS_CTE}
        )
        SELECT *
        FROM unified_transactions
        WHERE card_provider = %s
          AND account_number = %s
          AND (%s::date IS NULL OR tx_date >= %s)
          AND (%s::date IS NULL OR tx_date <= %s)
          {mcc_clause}
        ORDER BY tx_date DESC
        LIMIT %s OFFSET %s
        """
        with self._connection() as conn:
            with conn.cursor() as cur:
                params_base = (provider, acct, start_date, start_date, end_date, end_date, *mcc_params)
                cur.execute(count_sql, params_base)
                total = int(cur.fetchone()["cnt"])
                cur.execute(data_sql, (*params_base, limit, offset))
                return {
                    "total_rows": total,
                    "rows": _serialize_rows(cur.fetchall()),
                }

    def list_verified_cardholders(self) -> List[Dict[str, Any]]:
        """Preview 5: List all verified cardholders."""
        sql = """
        SELECT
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
        ORDER BY updated_at DESC
        """
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                return _serialize_rows(cur.fetchall())

    def set_cardholder_verification(
        self,
        card_provider: str,
        account_number: str,
        is_verified: bool,
        remark: Optional[str] = None,
        verified_by: Optional[str] = None,
        individual_name: Optional[str] = None,
        pan_no: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Upsert cardholder Verified (Yes/No) + Remark and record an audit trail row."""
        provider = _validate_provider(card_provider)
        if not provider:
            raise ValueError("card_provider is required.")
        acct = account_number.strip()
        if not acct:
            raise ValueError("account_number is required.")

        clean_remark = (remark or "").strip() or None
        clean_actor = (verified_by or "analyst").strip()

        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT is_verified, individual_name, pan_no
                    FROM cardholder_verification
                    WHERE card_provider = %s AND account_number = %s
                    """,
                    (provider, acct),
                )
                prev_row = cur.fetchone()
                prev_verified = bool(prev_row["is_verified"]) if prev_row else None

                # Backfill name/PAN from tms_daily_flags if not supplied by caller
                if not individual_name or not pan_no:
                    cur.execute(
                        """
                        SELECT MAX(individual_name) AS individual_name, MAX(pan_no) AS pan_no
                        FROM tms_daily_flags
                        WHERE card_provider = %s AND account_number = %s
                        """,
                        (provider, acct),
                    )
                    flag_meta = cur.fetchone()
                    if flag_meta:
                        individual_name = individual_name or flag_meta["individual_name"]
                        pan_no = pan_no or flag_meta["pan_no"]

                cur.execute(
                    """
                    INSERT INTO cardholder_verification (
                        card_provider, account_number, individual_name, pan_no,
                        is_verified, remark, verified_by, verified_at, updated_at
                    )
                    VALUES (
                        %s, %s, %s, %s,
                        %s, %s, %s,
                        CASE WHEN %s THEN NOW() ELSE NULL END,
                        NOW()
                    )
                    ON CONFLICT (card_provider, account_number)
                    DO UPDATE SET
                        individual_name = COALESCE(EXCLUDED.individual_name, cardholder_verification.individual_name),
                        pan_no          = COALESCE(EXCLUDED.pan_no, cardholder_verification.pan_no),
                        is_verified     = EXCLUDED.is_verified,
                        remark          = EXCLUDED.remark,
                        verified_by     = EXCLUDED.verified_by,
                        verified_at     = CASE WHEN EXCLUDED.is_verified THEN NOW() ELSE cardholder_verification.verified_at END,
                        updated_at      = NOW()
                    RETURNING card_provider, account_number, individual_name, pan_no, is_verified, remark, verified_by, verified_at, updated_at
                    """,
                    (provider, acct, individual_name, pan_no, is_verified, clean_remark, clean_actor, is_verified),
                )
                updated = cur.fetchone()

                cur.execute(
                    """
                    INSERT INTO cardholder_verification_audit (
                        card_provider, account_number, previous_verified, new_verified, remark, changed_by
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (provider, acct, prev_verified, is_verified, clean_remark, clean_actor),
                )
                return _serialize_rows([updated])[0]

    def get_consecutive_watchlist(self, min_streak: int = 3) -> List[Dict[str, Any]]:
        """Return unverified cardholders with >= min_streak consecutive back-to-back flagged days."""
        sql = f"""
        WITH active_daily_flags AS (
            {ACTIVE_DAILY_FLAGS_CTE}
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
        HAVING MAX(g.streak_len) >= %s
        ORDER BY max_consecutive_streak DESC, cumulative_alert_days DESC
        """
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, (min_streak,))
                return _serialize_rows(cur.fetchall())

    def get_verified_consecutive_watchlist(
        self,
        min_streak: int = 3,
        post_verification_only: bool = False,
    ) -> List[Dict[str, Any]]:
        """Return verified cardholders with >= min_streak consecutive flagged days."""
        sql = f"""
        WITH verified_daily_flags AS (
            {VERIFIED_DAILY_FLAGS_CTE}
        ),
        scoped_flags AS (
            SELECT *
            FROM verified_daily_flags
            WHERE (%s = FALSE OR is_post_verification = TRUE)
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
        HAVING MAX(g.streak_len) >= %s
        ORDER BY max_consecutive_streak DESC, post_verification_days DESC, cumulative_alert_days DESC
        """
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, (post_verification_only, min_streak))
                return _serialize_rows(cur.fetchall())

    def get_verified_flagged_transactions(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        card_provider: Optional[str] = None,
        account_number: Optional[str] = None,
        mcc_code: Optional[str] = None,
        post_verification_only: bool = False,
        limit: int = 500,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Individual ATM transactions on flagged days for verified safe cardholders."""
        provider = _validate_provider(card_provider)
        acct = account_number.strip() if account_number and account_number.strip() else None
        mcc = mcc_code.strip() if mcc_code and mcc_code.strip() else None

        base_cte = f"""
        WITH unified_transactions AS (
            {UNIFIED_TRANSACTIONS_CTE}
        ),
        verified_daily_flags AS (
            {VERIFIED_DAILY_FLAGS_CTE}
        ),
        matched_tx AS (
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
              AND (%s::date IS NULL OR f.flag_date >= %s)
              AND (%s::date IS NULL OR f.flag_date <= %s)
              AND (%s::varchar IS NULL OR t.card_provider = %s)
              AND (%s::varchar IS NULL OR t.account_number = %s)
              AND (%s::varchar IS NULL OR t.mcc_code = %s)
              AND (%s = FALSE OR f.is_post_verification = TRUE)
        )
        """
        count_sql = f"{base_cte} SELECT COUNT(*) AS cnt FROM matched_tx"
        data_sql = f"""
        {base_cte}
        SELECT *
        FROM matched_tx
        ORDER BY tx_date DESC, card_provider, account_number
        LIMIT %s OFFSET %s
        """
        with self._connection() as conn:
            with conn.cursor() as cur:
                params_base = (
                    start_date,
                    start_date,
                    end_date,
                    end_date,
                    provider,
                    provider,
                    acct,
                    acct,
                    mcc,
                    mcc,
                    post_verification_only,
                )
                cur.execute(count_sql, params_base)
                total = int(cur.fetchone()["cnt"])
                cur.execute(data_sql, (*params_base, limit, offset))
                return {
                    "total_rows": total,
                    "rows": _serialize_rows(cur.fetchall()),
                }

    def search_customers(
        self,
        query: str,
        card_provider: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Search cardholders by account_number, PAN, name, or masked card across unified transactions."""
        q = (query or "").strip()
        if len(q) < 2:
            raise ValueError("Search query must be at least 2 characters.")
        provider = _validate_provider(card_provider)
        pattern = f"%{q}%"

        sql = f"""
        WITH unified_transactions AS (
            {UNIFIED_TRANSACTIONS_CTE}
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
            WHERE (%s::varchar IS NULL OR t.card_provider = %s)
              AND (
                  t.account_number ILIKE %s
                  OR COALESCE(t.pan_no, '') ILIKE %s
                  OR COALESCE(t.individual_name, '') ILIKE %s
                  OR COALESCE(t.masked_card_number, '') ILIKE %s
              )
            GROUP BY t.card_provider, t.account_number
            ORDER BY total_transactions DESC
            LIMIT %s
        )
        SELECT
            m.*,
            COALESCE(v.is_verified, FALSE) AS is_verified,
            v.remark
        FROM matched m
        LEFT JOIN cardholder_verification v
          ON m.card_provider = v.card_provider
         AND m.account_number = v.account_number
        """
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, (provider, provider, pattern, pattern, pattern, pattern, limit))
                return _serialize_rows(cur.fetchall())

    def get_sql_verification_proof(self) -> Dict[str, Any]:
        """Run live SQL parity & rule verification checks against PostgreSQL."""
        with self._connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        card_provider,
                        COUNT(*)::integer AS flagged_account_days,
                        COUNT(DISTINCT account_number)::integer AS distinct_accounts,
                        COALESCE(SUM(total_usd_equivalent), 0)::numeric(18,2) AS total_usd
                    FROM tms_daily_flags
                    GROUP BY card_provider
                    ORDER BY flagged_account_days DESC
                    """
                )
                flags_by_provider = _serialize_rows(cur.fetchall())

                cur.execute(
                    f"""
                    WITH unified_transactions AS (
                        {UNIFIED_TRANSACTIONS_CTE}
                    ),
                    live_flags AS (
                        SELECT tx_date, card_provider, account_number
                        FROM unified_transactions
                        WHERE mcc_code IN ('6011', '6010', '6050', '6051')
                        GROUP BY tx_date, card_provider, account_number
                        HAVING COUNT(*) > %s AND SUM(usd_amount) > %s
                    )
                    SELECT
                        (SELECT COUNT(*)::integer FROM live_flags) AS live_rule_count,
                        (SELECT COUNT(*)::integer FROM tms_daily_flags) AS stored_flags_count
                    """,
                    (settings.FREQUENCY_THRESHOLD, settings.USD_THRESHOLD),
                )
                parity = cur.fetchone()

                cur.execute(
                    """
                    SELECT
                        flag_date,
                        COUNT(*)::integer AS flag_count,
                        COALESCE(SUM(total_usd_equivalent), 0)::numeric(18,2) AS total_usd,
                        MAX(created_at) AS last_updated_at
                    FROM tms_daily_flags
                    GROUP BY flag_date
                    ORDER BY flag_date DESC
                    LIMIT 10
                    """
                )
                recent_dates = _serialize_rows(cur.fetchall())

                return {
                    "flags_by_provider": flags_by_provider,
                    "live_rule_count": int(parity["live_rule_count"]),
                    "stored_flags_count": int(parity["stored_flags_count"]),
                    "parity_match": int(parity["live_rule_count"]) == int(parity["stored_flags_count"]),
                    "recent_cron_dates": recent_dates,
                }


v2_tms_service = V2PostgreSQLService()
