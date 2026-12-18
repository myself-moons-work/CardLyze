"""Unit and API tests for CardLyze V2 PostgreSQL TMS-ATM architecture."""

from datetime import date
import io
from pathlib import Path
import re

from fastapi.testclient import TestClient
import openpyxl
import pytest

from app.main import app
from app.services.tms_cron_and_queries import (
    ACTIVE_DAILY_FLAGS_CTE,
    UNIFIED_TRANSACTIONS_CTE,
    VERIFIED_DAILY_FLAGS_CTE,
    V2PostgreSQLService,
    _validate_provider,
)


client = TestClient(app)


def test_v2_schema_sql_contains_all_core_objects():
    """Verify sql/v2_schema.sql defines enriched tables, state tables, and SQL views."""
    schema_path = Path(__file__).resolve().parents[1] / "sql" / "v2_schema.sql"
    sql_text = schema_path.read_text(encoding="utf-8")

    for obj in (
        "visa_spend_view",
        "pinelabs_t2l2_view",
        "vegapay_spend_view",
        "tms_daily_flags",
        "cardholder_verification",
        "cardholder_verification_audit",
    ):
        assert obj in sql_text

    assert "CREATE OR REPLACE VIEW v_unified_transactions" in sql_text
    assert "CREATE OR REPLACE VIEW v_active_daily_flags" in sql_text

    # Confirm V2 enriched columns & normalization logic live in Python CTEs
    assert '"Card Pack Id"' in UNIFIED_TRANSACTIONS_CTE
    assert '"USD VALUE"' in UNIFIED_TRANSACTIONS_CTE
    assert "spmusa" in UNIFIED_TRANSACTIONS_CTE
    assert "mcc_codes" in UNIFIED_TRANSACTIONS_CTE
    assert "COALESCE(v.is_verified, FALSE) = FALSE" in ACTIVE_DAILY_FLAGS_CTE
    assert "v.is_verified = TRUE" in VERIFIED_DAILY_FLAGS_CTE
    assert "is_post_verification" in VERIFIED_DAILY_FLAGS_CTE


def test_v2_provider_validation():
    assert _validate_provider(None) is None
    assert _validate_provider("") is None
    assert _validate_provider("all") is None
    assert _validate_provider("VISA") == "visa"
    assert _validate_provider("PineLabs") == "pinelabs"
    assert _validate_provider("vegapay") == "vegapay"
    with pytest.raises(ValueError):
        _validate_provider("amex")


def test_v2_static_page_and_js_csp_hygiene():
    """Verify /, v2.html, v2.js, and v2.css are served with security headers and zero CSP violations."""
    for path in ("/", "/v2.html"):
        resp_html = client.get(path)
        assert resp_html.status_code == 200
        assert resp_html.headers.get("Cache-Control") == "no-store"
        assert resp_html.headers.get("Referrer-Policy") == "no-referrer"
        assert resp_html.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp_html.headers.get("Content-Security-Policy") == "default-src 'self'"

        html = resp_html.text
        assert not re.search(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE)
        assert not re.search(r"\bstyle\s*=", html, flags=re.IGNORECASE)
        assert "<style" not in html.lower()

    assert "<script src=\"/js/v2.js\"></script>" in client.get("/v2.html").text

    resp_js = client.get("/js/v2.js")
    assert resp_js.status_code == 200
    assert "innerHTML" not in resp_js.text
    assert "localStorage" not in resp_js.text
    assert "sessionStorage" not in resp_js.text

    resp_css = client.get("/css/v2.css")
    assert resp_css.status_code == 200


def test_health_and_host_binding_guard(monkeypatch):
    """Verify /api/health and non-loopback host refusal."""
    import app.main as main_mod
    from dataclasses import replace

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    bad_settings = replace(main_mod.settings, HOST="0.0.0.0", ALLOW_NON_LOOPBACK=False)
    monkeypatch.setattr(main_mod, "settings", bad_settings)
    with pytest.raises(RuntimeError, match="Refusing to start on non-loopback host"):
        main_mod.check_host_binding()


def test_v2_api_endpoints_with_mocked_service(monkeypatch):
    """Exercise V2 summary, flags, transactions, history, verify, watchlist, cron, and exports."""
    import app.routers.v2 as v2_router

    monkeypatch.setattr(
        v2_router.v2_tms_service,
        "check_db_health",
        lambda: {"connected": True, "yesterday_ist": "2026-12-13", "table_counts": {"tms_daily_flags": 12}},
    )
    monkeypatch.setattr(
        v2_router.v2_tms_service,
        "get_v2_summary",
        lambda target_date=None: {
            "active_date": "2026-12-13",
            "latest_flag_date": "2026-12-10",
            "total_active_flags": 2,
            "total_active_usd": 4200.50,
            "by_provider": {},
            "verified_cardholders_count": 1,
            "watchlist_count": 1,
        },
    )
    monkeypatch.setattr(
        v2_router.v2_tms_service,
        "get_daily_flags",
        lambda **kwargs: [
            {
                "flag_date": "2026-12-10",
                "card_provider": "pinelabs",
                "account_number": "ECSC010000023548",
                "individual_name": "AYUSH ANAND KHARE",
                "pan_no": "ABCDE1234F",
                "masked_card_number": "541778XXXXXX0001",
                "transaction_frequency": 5,
                "total_usd_equivalent": 2100.0,
                "is_verified": False,
            }
        ],
    )
    monkeypatch.setattr(
        v2_router.v2_tms_service,
        "set_cardholder_verification",
        lambda **kwargs: {
            "card_provider": kwargs["card_provider"],
            "account_number": kwargs["account_number"],
            "is_verified": kwargs["is_verified"],
            "remark": kwargs["remark"],
        },
    )
    monkeypatch.setattr(
        v2_router.v2_tms_service,
        "get_consecutive_watchlist",
        lambda min_streak=3: [
            {
                "card_provider": "pinelabs",
                "account_number": "ECSC010000023548",
                "cumulative_alert_days": 5,
                "max_consecutive_streak": 4,
            }
        ],
    )
    monkeypatch.setattr(
        v2_router.v2_tms_service,
        "backfill_tms_flags",
        lambda start_date=None, end_date=None: {
            "start_date": "2026-10-01",
            "end_date": "2026-12-11",
            "flags_upserted": 63,
        },
    )

    assert client.get("/api/v2/health").json()["connected"] is True
    assert client.get("/api/v2/summary").json()["total_active_flags"] == 2

    flags_resp = client.get("/api/v2/flags?start_date=2026-12-01&end_date=2026-12-10")
    assert flags_resp.status_code == 200
    assert flags_resp.json()["count"] == 1
    assert flags_resp.json()["rows"][0]["account_number"] == "ECSC010000023548"

    verify_resp = client.post(
        "/api/v2/verify",
        json={
            "card_provider": "pinelabs",
            "account_number": "ECSC010000023548",
            "is_verified": True,
            "remark": "Verified corporate travel",
        },
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["record"]["is_verified"] is True

    wl_resp = client.get("/api/v2/watchlist")
    assert wl_resp.status_code == 200
    assert wl_resp.json()["rows"][0]["max_consecutive_streak"] == 4

    cron_resp = client.post("/api/v2/cron/run", json={"backfill": True})
    assert cron_resp.status_code == 200
    assert cron_resp.json()["flags_upserted"] == 63

    monkeypatch.setattr(
        v2_router.v2_tms_service,
        "search_customers",
        lambda **kwargs: [
            {
                "card_provider": "pinelabs",
                "account_number": "ECSC010000023548",
                "individual_name": "AYUSH ANAND KHARE",
                "pan_no": "OULPK4773H",
                "total_transactions": 12,
                "atm_transactions": 10,
                "is_verified": False,
            }
        ],
    )
    cust_resp = client.get("/api/v2/customers/search?q=AYUSH")
    assert cust_resp.status_code == 200
    assert cust_resp.json()["rows"][0]["account_number"] == "ECSC010000023548"

    monkeypatch.setattr(
        v2_router.v2_tms_service,
        "get_sql_verification_proof",
        lambda: {
            "flags_by_provider": [{"card_provider": "visa", "flagged_account_days": 52}],
            "live_rule_count": 63,
            "stored_flags_count": 63,
            "parity_match": True,
            "recent_cron_dates": [],
        },
    )
    proof_resp = client.get("/api/v2/sql-proof")
    assert proof_resp.status_code == 200
    assert proof_resp.json()["parity_match"] is True

    # Export XLSX & CSV in-memory
    xlsx_resp = client.get("/api/v2/export?preview=flags&fmt=xlsx&start_date=2026-12-01&end_date=2026-12-10")
    assert xlsx_resp.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content))
    ws = wb.active
    assert ws.cell(row=2, column=3).value == "ECSC010000023548"

    csv_resp = client.get("/api/v2/export?preview=flags&fmt=csv&start_date=2026-12-01&end_date=2026-12-10")
    assert csv_resp.status_code == 200
    assert "ECSC010000023548" in csv_resp.text

    monkeypatch.setattr(
        v2_router.v2_tms_service,
        "get_verified_consecutive_watchlist",
        lambda min_streak=3, post_verification_only=False: [
            {
                "card_provider": "visa",
                "account_number": "P000000000002524505",
                "is_verified": True,
                "cumulative_alert_days": 4,
                "post_verification_days": 3,
                "max_consecutive_streak": 3,
            }
        ],
    )
    ver_wl_resp = client.get("/api/v2/verified-watchlist?post_verification_only=true")
    assert ver_wl_resp.status_code == 200
    assert ver_wl_resp.json()["count"] == 1
    assert ver_wl_resp.json()["rows"][0]["post_verification_days"] == 3

    monkeypatch.setattr(
        v2_router.v2_tms_service,
        "get_verified_flagged_transactions",
        lambda **kwargs: {
            "total_rows": 1,
            "rows": [
                {
                    "tx_date": "2026-12-19",
                    "card_provider": "visa",
                    "account_number": "P000000000002524505",
                    "mcc_code": "6011",
                    "usd_amount": 600.0,
                    "is_verified": True,
                    "is_post_verification": True,
                }
            ],
        },
    )
    ver_tx_resp = client.get("/api/v2/verified-flagged-transactions?post_verification_only=true")
    assert ver_tx_resp.status_code == 200
    assert ver_tx_resp.json()["total_rows"] == 1
    assert ver_tx_resp.json()["rows"][0]["is_post_verification"] is True

    ver_csv_resp = client.get("/api/v2/export?preview=verified_flagged_transactions&fmt=csv&post_verification_only=true")
    assert ver_csv_resp.status_code == 200
    assert "P000000000002524505" in ver_csv_resp.text


def test_v2_health_graceful_when_postgres_offline():
    """Verify V2PostgreSQLService.check_db_health returns connected=False instead of crashing."""
    svc = V2PostgreSQLService(dsn="postgresql://invalid:invalid@127.0.0.1:59999/nonexistent")
    res = svc.check_db_health()
    assert res["connected"] is False
    assert "error" in res
