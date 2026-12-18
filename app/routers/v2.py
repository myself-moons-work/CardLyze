"""CardLyze V2 Router: PostgreSQL-first TMS-ATM API & Streaming Exports."""

from datetime import date
import logging
from typing import Any, Dict, List, Optional

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.config import settings
from app.services.concurrency import run_export_task, run_parse_task
from app.services.excel_io import iter_csv_chunks, to_xlsx_buffer
from app.services.tms_cron_and_queries import v2_tms_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v2", tags=["v2"])


class VerifyRequest(BaseModel):
    card_provider: str
    account_number: str
    is_verified: bool
    remark: Optional[str] = None
    verified_by: Optional[str] = "analyst"
    individual_name: Optional[str] = None
    pan_no: Optional[str] = None


class CronRunRequest(BaseModel):
    target_date: Optional[date] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    backfill: bool = False


def _handle_pg_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ValueError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    logger.error("CardLyze V2 PostgreSQL error: %s", type(exc).__name__)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"PostgreSQL unavailable or query failed: {exc}",
    )


@router.get("/health")
async def v2_health():
    """Verify PostgreSQL connectivity and report V2 table/view row counts."""
    return await run_parse_task(v2_tms_service.check_db_health)


@router.get("/summary")
async def v2_summary(target_date: Optional[date] = Query(None)):
    """Return V2 KPI summary (defaults to yesterday IST)."""
    try:
        return await run_parse_task(lambda: v2_tms_service.get_v2_summary(target_date=target_date))
    except Exception as exc:
        raise _handle_pg_error(exc)


@router.get("/flags")
async def v2_flags(
    start_date: date = Query(...),
    end_date: date = Query(...),
    card_provider: Optional[str] = Query(None),
    account_number: Optional[str] = Query(None),
    mcc_code: Optional[str] = Query(None),
    mcc_filter: Optional[str] = Query("all"),
    include_verified: bool = Query(False),
):
    """Preview 1 & 2: Flagged cardholders for a date or date range."""
    try:
        rows = await run_parse_task(
            lambda: v2_tms_service.get_daily_flags(
                start_date=start_date,
                end_date=end_date,
                card_provider=card_provider,
                account_number=account_number,
                include_verified=include_verified,
            )
        )
        return {"count": len(rows), "rows": rows}
    except Exception as exc:
        raise _handle_pg_error(exc)


@router.get("/flagged-transactions")
async def v2_flagged_transactions(
    start_date: date = Query(...),
    end_date: date = Query(...),
    card_provider: Optional[str] = Query(None),
    account_number: Optional[str] = Query(None),
    mcc_code: Optional[str] = Query(None),
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
):
    """Preview 3: All ATM transactions breaking TMS rules (excluding verified cardholders)."""
    try:
        return await run_parse_task(
            lambda: v2_tms_service.get_flagged_transactions(
                start_date=start_date,
                end_date=end_date,
                card_provider=card_provider,
                account_number=account_number,
                mcc_code=mcc_code,
                limit=limit,
                offset=offset,
            )
        )
    except Exception as exc:
        raise _handle_pg_error(exc)


@router.get("/cardholder-history")
async def v2_cardholder_history(
    card_provider: str = Query(...),
    account_number: str = Query(...),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    mcc_filter: Optional[str] = Query("all"),
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
):
    """Preview 4: Full transaction history for a specific cardholder."""
    try:
        return await run_parse_task(
            lambda: v2_tms_service.get_cardholder_history(
                card_provider=card_provider,
                account_number=account_number,
                start_date=start_date,
                end_date=end_date,
                mcc_filter=mcc_filter,
                limit=limit,
                offset=offset,
            )
        )
    except Exception as exc:
        raise _handle_pg_error(exc)


@router.get("/verified")
async def v2_verified_list():
    """Preview 5: List all verified cardholders."""
    try:
        rows = await run_parse_task(v2_tms_service.list_verified_cardholders)
        return {"count": len(rows), "rows": rows}
    except Exception as exc:
        raise _handle_pg_error(exc)


@router.post("/verify")
async def v2_set_verification(payload: VerifyRequest):
    """Upsert cardholder verification (Yes/No + Remark) and record audit trail."""
    try:
        updated = await run_parse_task(
            lambda: v2_tms_service.set_cardholder_verification(
                card_provider=payload.card_provider,
                account_number=payload.account_number,
                is_verified=payload.is_verified,
                remark=payload.remark,
                verified_by=payload.verified_by,
                individual_name=payload.individual_name,
                pan_no=payload.pan_no,
            )
        )
        return {"status": "ok", "record": updated}
    except Exception as exc:
        raise _handle_pg_error(exc)


@router.get("/watchlist")
async def v2_watchlist(
    min_streak: int = Query(settings.CUMULATIVE_ALERT_THRESHOLD, ge=1, le=365),
):
    """Cumulative consecutive back-to-back flagged days watchlist."""
    try:
        rows = await run_parse_task(lambda: v2_tms_service.get_consecutive_watchlist(min_streak=min_streak))
        return {"count": len(rows), "rows": rows}
    except Exception as exc:
        raise _handle_pg_error(exc)


@router.get("/verified-watchlist")
async def v2_verified_watchlist(
    min_streak: int = Query(settings.CUMULATIVE_ALERT_THRESHOLD, ge=1, le=365),
    post_verification_only: bool = Query(False),
):
    """Consecutive flagged days watchlist for verified safe cardholders."""
    try:
        rows = await run_parse_task(
            lambda: v2_tms_service.get_verified_consecutive_watchlist(
                min_streak=min_streak,
                post_verification_only=post_verification_only,
            )
        )
        return {"count": len(rows), "rows": rows}
    except Exception as exc:
        raise _handle_pg_error(exc)


@router.get("/verified-flagged-transactions")
async def v2_verified_flagged_transactions(
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    card_provider: Optional[str] = Query(None),
    account_number: Optional[str] = Query(None),
    mcc_code: Optional[str] = Query(None),
    post_verification_only: bool = Query(False),
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
):
    """Individual ATM transactions on flagged days for verified safe cardholders."""
    try:
        return await run_parse_task(
            lambda: v2_tms_service.get_verified_flagged_transactions(
                start_date=start_date,
                end_date=end_date,
                card_provider=card_provider,
                account_number=account_number,
                mcc_code=mcc_code,
                post_verification_only=post_verification_only,
                limit=limit,
                offset=offset,
            )
        )
    except Exception as exc:
        raise _handle_pg_error(exc)


@router.get("/customers/search")
async def v2_customer_search(
    q: str = Query(..., min_length=2, max_length=100),
    card_provider: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
):
    """Search cardholders by account/pack ID, PAN, name, or masked card."""
    try:
        rows = await run_parse_task(
            lambda: v2_tms_service.search_customers(query=q, card_provider=card_provider, limit=limit)
        )
        return {"count": len(rows), "rows": rows}
    except Exception as exc:
        raise _handle_pg_error(exc)


@router.get("/sql-proof")
async def v2_sql_proof():
    """Return live PostgreSQL TMS rule parity and cron verification proof."""
    try:
        return await run_parse_task(v2_tms_service.get_sql_verification_proof)
    except Exception as exc:
        raise _handle_pg_error(exc)


@router.post("/cron/run")
async def v2_run_cron(payload: CronRunRequest):
    """Execute the V2 daily IST aggregation or historical backfill into tms_daily_flags."""
    try:
        if payload.backfill:
            res = await run_parse_task(
                lambda: v2_tms_service.backfill_tms_flags(
                    start_date=payload.start_date,
                    end_date=payload.end_date,
                )
            )
        else:
            res = await run_parse_task(
                lambda: v2_tms_service.run_daily_tms_cron(target_date=payload.target_date)
            )
        return {"status": "ok", **res}
    except Exception as exc:
        raise _handle_pg_error(exc)


@router.get("/export")
async def v2_export(
    preview: str = Query(..., pattern="^(flags|flagged_transactions|cardholder_history|verified|watchlist|verified_watchlist|verified_flagged_transactions)$"),
    fmt: str = Query("xlsx", pattern="^(xlsx|csv)$"),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    card_provider: Optional[str] = Query(None),
    account_number: Optional[str] = Query(None),
    mcc_code: Optional[str] = Query(None),
    mcc_filter: Optional[str] = Query("all"),
    include_verified: bool = Query(False),
    post_verification_only: bool = Query(False),
):
    """Stream any V2 preview directly to the browser as in-memory .xlsx or .csv."""

    def _fetch_rows() -> List[Dict[str, Any]]:
        if preview == "flags":
            if not start_date or not end_date:
                raise ValueError("start_date and end_date are required for flags export.")
            return v2_tms_service.get_daily_flags(
                start_date=start_date,
                end_date=end_date,
                card_provider=card_provider,
                account_number=account_number,
                include_verified=include_verified,
            )
        if preview == "flagged_transactions":
            if not start_date or not end_date:
                raise ValueError("start_date and end_date are required for flagged_transactions export.")
            return v2_tms_service.get_flagged_transactions(
                start_date=start_date,
                end_date=end_date,
                card_provider=card_provider,
                account_number=account_number,
                mcc_code=mcc_code,
                limit=50000,
                offset=0,
            )["rows"]
        if preview == "cardholder_history":
            if not card_provider or not account_number:
                raise ValueError("card_provider and account_number are required for cardholder_history export.")
            return v2_tms_service.get_cardholder_history(
                card_provider=card_provider,
                account_number=account_number,
                start_date=start_date,
                end_date=end_date,
                mcc_filter=mcc_filter,
                limit=50000,
                offset=0,
            )["rows"]
        if preview == "verified":
            return v2_tms_service.list_verified_cardholders()
        if preview == "verified_watchlist":
            return v2_tms_service.get_verified_consecutive_watchlist(
                min_streak=settings.CUMULATIVE_ALERT_THRESHOLD,
                post_verification_only=post_verification_only,
            )
        if preview == "verified_flagged_transactions":
            return v2_tms_service.get_verified_flagged_transactions(
                start_date=start_date,
                end_date=end_date,
                card_provider=card_provider,
                account_number=account_number,
                mcc_code=mcc_code,
                post_verification_only=post_verification_only,
                limit=50000,
                offset=0,
            )["rows"]
        return v2_tms_service.get_consecutive_watchlist(min_streak=settings.CUMULATIVE_ALERT_THRESHOLD)

    try:
        rows = await run_export_task(_fetch_rows)
        df = pd.DataFrame(rows)
        filename_base = f"cardlyze_v2_{preview}"

        if fmt == "csv":
            return StreamingResponse(
                iter_csv_chunks(df),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{filename_base}.csv"'},
            )

        buf = await run_export_task(lambda: to_xlsx_buffer(df))
        return StreamingResponse(
            buf,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename_base}.xlsx"'},
        )
    except Exception as exc:
        raise _handle_pg_error(exc)
