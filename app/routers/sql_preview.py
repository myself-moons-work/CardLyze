"""CardLyze V2 SQL Preview Router.

Exposes read-only SQL inspection endpoints for UI previews.
"""

from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, status

from app.services.sql_preview import build_sql_preview

router = APIRouter(prefix="/api/v2", tags=["v2-sql-preview"])


@router.get("/sql-preview")
async def v2_sql_preview(
    preview_key: str = Query(..., min_length=1, max_length=64),
    start_date: Optional[date] = Query(None),
    end_date: Optional[date] = Query(None),
    card_provider: Optional[str] = Query(None),
    account_number: Optional[str] = Query(None),
    mcc_code: Optional[str] = Query(None),
    mcc_filter: Optional[str] = Query("all"),
    include_verified: bool = Query(False),
    q: Optional[str] = Query(None),
    min_streak: Optional[int] = Query(None, ge=1, le=365),
    limit: int = Query(500, ge=1, le=50000),
    offset: int = Query(0, ge=0),
    target_date: Optional[date] = Query(None),
    cron_mode: Optional[str] = Query("single"),
    post_verification_only: bool = Query(False),
):
    """Return the exact PostgreSQL query backing a specific UI preview."""
    try:
        return build_sql_preview(
            preview_key=preview_key,
            start_date=start_date,
            end_date=end_date,
            card_provider=card_provider,
            account_number=account_number,
            mcc_code=mcc_code,
            mcc_filter=mcc_filter,
            include_verified=include_verified,
            q=q,
            min_streak=min_streak,
            limit=limit,
            offset=offset,
            target_date=target_date,
            cron_mode=cron_mode,
            post_verification_only=post_verification_only,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
