"""CLI & loader to initialize CardLyze V2 PostgreSQL schema, load enriched Excel files,
and backfill `tms_daily_flags`.

Usage:
    python -m app.db.load_enriched --init-schema --truncate --backfill
"""

import argparse
import logging
import os
from pathlib import Path
from typing import Dict, Optional

import pandas as pd

from app.config import settings
from app.services.tms_cron_and_queries import v2_tms_service

logger = logging.getLogger(__name__)

DEFAULT_ENRICHED_FILES: Dict[str, str] = {
    "visa_spend_view": "data/downloaded_data/enriched_data/VISA_spend_view_20261214.xlsx",
    "pinelabs_t2l2_view": "data/downloaded_data/enriched_data/PineLabs_t2l2_view_20261214.xlsx",
    "vegapay_spend_view": "data/downloaded_data/enriched_data/Vegapay_spend_view_20261214.xlsx",
}

SCHEMA_SQL_PATH = Path(__file__).resolve().parents[2] / "sql" / "v2_schema.sql"


def apply_schema(dsn: Optional[str] = None) -> None:
    """Execute sql/v2_schema.sql against PostgreSQL."""
    import psycopg

    sql_text = SCHEMA_SQL_PATH.read_text(encoding="utf-8")
    target_dsn = dsn or settings.get_pg_dsn()
    with psycopg.connect(target_dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(sql_text)
        conn.commit()
    logger.info("Applied V2 schema from %s", SCHEMA_SQL_PATH)


def load_excel_to_table(
    table_name: str,
    excel_path: str,
    truncate: bool = False,
    dsn: Optional[str] = None,
) -> int:
    """Read an enriched .xlsx file and bulk-COPY it into a PostgreSQL table."""
    import psycopg
    from psycopg import sql as pg_sql

    if not os.path.exists(excel_path):
        raise FileNotFoundError(f"Enriched Excel file not found: {excel_path}")

    df = pd.read_excel(excel_path, dtype=str, keep_default_na=False, engine="calamine")
    df.columns = [str(c).strip() for c in df.columns]

    target_dsn = dsn or settings.get_pg_dsn()
    cols_ident = pg_sql.SQL(", ").join(pg_sql.Identifier(c) for c in df.columns)

    with psycopg.connect(target_dsn) as conn:
        with conn.cursor() as cur:
            if truncate:
                cur.execute(pg_sql.SQL("TRUNCATE TABLE {}").format(pg_sql.Identifier(table_name)))

            copy_stmt = pg_sql.SQL("COPY {} ({}) FROM STDIN").format(
                pg_sql.Identifier(table_name),
                cols_ident,
            )
            with cur.copy(copy_stmt) as copy:
                for row in df.itertuples(index=False, name=None):
                    copy.write_row(row)
        conn.commit()

    logger.info("Loaded %d rows into %s from %s", len(df), table_name, excel_path)
    return len(df)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="Initialize CardLyze V2 PostgreSQL schema and load enriched data.")
    parser.add_argument("--init-schema", action="store_true", help="Run sql/v2_schema.sql before loading.")
    parser.add_argument("--schema-only", action="store_true", help="Only run sql/v2_schema.sql and exit.")
    parser.add_argument("--truncate", action="store_true", help="Truncate enriched tables before loading.")
    parser.add_argument("--backfill", action="store_true", help="Backfill tms_daily_flags across all loaded dates.")
    parser.add_argument("--visa", default=DEFAULT_ENRICHED_FILES["visa_spend_view"], help="Path to VISA enriched xlsx.")
    parser.add_argument("--pinelabs", default=DEFAULT_ENRICHED_FILES["pinelabs_t2l2_view"], help="Path to PineLabs enriched xlsx.")
    parser.add_argument("--vegapay", default=DEFAULT_ENRICHED_FILES["vegapay_spend_view"], help="Path to Vegapay enriched xlsx.")
    args = parser.parse_args()

    if args.init_schema or args.schema_only:
        apply_schema()
        if args.schema_only:
            return

    files = {
        "visa_spend_view": args.visa,
        "pinelabs_t2l2_view": args.pinelabs,
        "vegapay_spend_view": args.vegapay,
    }
    for table, path in files.items():
        if path and os.path.exists(path):
            load_excel_to_table(table, path, truncate=args.truncate)
        else:
            logger.warning("Skipping %s; file not found at %s", table, path)

    if args.backfill:
        res = v2_tms_service.backfill_tms_flags()
        logger.info("Backfill complete: %s", res)


if __name__ == "__main__":
    main()
