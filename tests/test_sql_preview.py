"""Unit and API tests for CardLyze V2 SQL preview endpoints and CSP-safe UI."""

import re

from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)

EXPECTED_PREVIEW_KEYS = (
    "freshness_visa",
    "freshness_pinelabs",
    "freshness_vegapay",
    "freshness_all",
    "kpi_total_flags",
    "kpi_total_usd",
    "kpi_watchlist",
    "kpi_verified",
    "alerts_flags",
    "flagged_transactions",
    "customer_search",
    "cardholder_history",
    "watchlist",
    "verified_list",
    "verified_watchlist",
    "verified_flagged_transactions",
    "proof_live_count",
    "proof_stored_count",
    "proof_parity_status",
    "proof_by_provider",
    "cron_recent_dates",
    "cron_run_result",
)


def test_all_sql_preview_keys_return_valid_queries():
    """Verify every UI preview key returns structured metadata and SQL."""
    for key in EXPECTED_PREVIEW_KEYS:
        params = {"preview_key": key}
        if key == "cardholder_history":
            params.update({"card_provider": "visa", "account_number": "ACC123"})
        resp = client.get("/api/v2/sql-preview", params=params)
        assert resp.status_code == 200, f"Failed for key={key}: {resp.text}"
        body = resp.json()
        assert body["preview_key"] == key
        assert body["title"]
        assert body["description"]
        assert isinstance(body["sources"], list) and len(body["sources"]) >= 1
        assert "SELECT" in body["sql"] or "WITH" in body["sql"]


def test_sql_preview_reflects_active_filters_and_cron_modes():
    """Verify dynamic filter values and cron modes are formatted into the preview SQL."""
    alerts_resp = client.get(
        "/api/v2/sql-preview",
        params={
            "preview_key": "alerts_flags",
            "start_date": "2026-11-02",
            "end_date": "2026-12-10",
            "card_provider": "pinelabs",
            "account_number": "ECSC010000023548",
        },
    )
    assert alerts_resp.status_code == 200
    alerts_sql = alerts_resp.json()["sql"]
    assert "'2026-11-02'::date" in alerts_sql
    assert "'2026-12-10'::date" in alerts_sql
    assert "'pinelabs'" in alerts_sql
    assert "'ECSC010000023548'" in alerts_sql

    tx_resp = client.get(
        "/api/v2/sql-preview",
        params={
            "preview_key": "flagged_transactions",
            "start_date": "2026-11-02",
            "end_date": "2026-12-10",
            "mcc_code": "6011",
        },
    )
    assert tx_resp.status_code == 200
    assert "'6011'" in tx_resp.json()["sql"]

    hist_resp = client.get(
        "/api/v2/sql-preview",
        params={
            "preview_key": "cardholder_history",
            "card_provider": "vegapay",
            "account_number": "ACC999",
            "mcc_filter": "atm_risk",
        },
    )
    assert hist_resp.status_code == 200
    assert "mcc_code IN ('6011', '6010', '6050', '6051')" in hist_resp.json()["sql"]

    search_resp = client.get(
        "/api/v2/sql-preview",
        params={"preview_key": "customer_search", "q": "O'Reilly"},
    )
    assert search_resp.status_code == 200
    assert "'%O''Reilly%'" in search_resp.json()["sql"]

    backfill_resp = client.get(
        "/api/v2/sql-preview",
        params={"preview_key": "cron_run_result", "cron_mode": "backfill"},
    )
    assert backfill_resp.status_code == 200
    assert "Historical Backfill" in backfill_resp.json()["title"]
    assert "INSERT INTO tms_daily_flags" in backfill_resp.json()["sql"]

    ver_wl_resp = client.get(
        "/api/v2/sql-preview",
        params={"preview_key": "verified_watchlist", "post_verification_only": True},
    )
    assert ver_wl_resp.status_code == 200
    ver_wl_sql = ver_wl_resp.json()["sql"]
    assert "v.is_verified = TRUE" in ver_wl_sql
    assert "TRUE = FALSE OR is_post_verification = TRUE" in ver_wl_sql

    ver_tx_resp = client.get(
        "/api/v2/sql-preview",
        params={
            "preview_key": "verified_flagged_transactions",
            "card_provider": "visa",
            "mcc_code": "6011",
            "post_verification_only": True,
        },
    )
    assert ver_tx_resp.status_code == 200
    ver_tx_sql = ver_tx_resp.json()["sql"]
    assert "verified_daily_flags" in ver_tx_sql
    assert "'visa'" in ver_tx_sql
    assert "'6011'" in ver_tx_sql


def test_sql_preview_rejects_invalid_key_or_provider():
    """Verify invalid preview keys or card providers return 422."""
    bad_key = client.get("/api/v2/sql-preview", params={"preview_key": "unknown_panel"})
    assert bad_key.status_code == 422

    bad_prov = client.get(
        "/api/v2/sql-preview",
        params={"preview_key": "alerts_flags", "card_provider": "amex"},
    )
    assert bad_prov.status_code == 422


def test_v2_html_contains_all_view_sql_buttons_and_csp_hygiene():
    """Verify every UI preview has a View SQL button and strict CSP compliance."""
    html_resp = client.get("/v2.html")
    assert html_resp.status_code == 200
    html = html_resp.text

    assert '<script src="/js/sql_preview.js"></script>' in html
    assert not re.search(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE)
    assert not re.search(r"\bstyle\s*=", html, flags=re.IGNORECASE)
    assert "<style" not in html.lower()

    for key in EXPECTED_PREVIEW_KEYS:
        if key == "freshness_all":
            continue
        assert f'data-sql-preview="{key}"' in html, f"Missing View SQL button for {key}"

    js_resp = client.get("/js/sql_preview.js")
    assert js_resp.status_code == 200
    assert "innerHTML" not in js_resp.text
    assert "localStorage" not in js_resp.text
    assert "sessionStorage" not in js_resp.text
