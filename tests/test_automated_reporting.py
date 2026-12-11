"""Unit and integration tests for TMS-ATM Automated Reporting & Cumulative Engine."""

from dataclasses import replace
from datetime import date
import os
import shutil
import tempfile
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
import app.routers.task1 as task1_router
from app.services.alert_ledger import AlertLedger, compute_consecutive_streaks
from app.services.data_provider import FileSimulationProvider, SQLDatabaseProvider
import app.services.report_engine as report_engine_mod
from app.services.report_engine import TMSReportEngine


@pytest.fixture
def temp_env():
    """Create a temporary directory structure for testing report generation."""
    temp_dir = tempfile.mkdtemp(prefix="cardlyze_test_")
    input_dir = os.path.join(temp_dir, "input_files")
    day_out_dir = os.path.join(temp_dir, "day_output")
    cum_out_dir = os.path.join(temp_dir, "cum_output")
    ledger_path = os.path.join(temp_dir, "alert_ledger.json")

    os.makedirs(input_dir, exist_ok=True)
    os.makedirs(day_out_dir, exist_ok=True)
    os.makedirs(cum_out_dir, exist_ok=True)

    # Create synthetic daily files for visa on 3 dates
    # Target individual 'ACCT_999' will be flagged on all 3 days
    for dt in ["2026-10-01", "2026-10-02", "2026-10-03"]:
        rows = [
            # 4 ATM transactions of $500 each for ACCT_999 (Frequency 4 > 3, Total USD 2000 > 1500)
            {
                "spdate": dt.replace("-", "")[6:8] + dt.replace("-", "")[4:6] + dt.replace("-", "")[:4],
                "spacct": "ACCT_999",
                "spname": "TARGET USER",
                "spmcat": "6011",
                "spmusa": "500.0",
                "sptdes": "ATM CASH",
            }
            for _ in range(4)
        ]
        # Add a benign transaction
        rows.append({
            "spdate": dt.replace("-", "")[6:8] + dt.replace("-", "")[4:6] + dt.replace("-", "")[:4],
            "spacct": "ACCT_BENIGN",
            "spname": "SAFE USER",
            "spmcat": "5411",  # Groceries
            "spmusa": "50.0",
            "sptdes": "GROCERY STORE",
        })
        df = pd.DataFrame(rows)
        df.to_excel(os.path.join(input_dir, f"visa_{dt}.xlsx"), index=False)

    yield {
        "temp_dir": temp_dir,
        "input_dir": input_dir,
        "day_out_dir": day_out_dir,
        "cum_out_dir": cum_out_dir,
        "ledger_path": ledger_path,
    }

    shutil.rmtree(temp_dir, ignore_errors=True)


def test_file_simulation_provider(temp_env):
    provider = FileSimulationProvider(
        input_files_dir=temp_env["input_dir"],
        monthly_files_dir=temp_env["temp_dir"],
    )
    df = provider.get_daily_transactions("visa", "2026-10-01")
    assert len(df) == 5
    assert "spacct" in df.columns

    dates = provider.get_available_dates("visa")
    assert dates == ["2026-10-03", "2026-10-02", "2026-10-01"]

    history = provider.get_individual_history("visa", "ACCT_999")
    # 4 rows on each of the 3 days = 12 total transactions
    assert len(history) == 12


def test_alert_ledger_idempotency_and_threshold(temp_env):
    ledger = AlertLedger(ledger_path=temp_env["ledger_path"])

    # Day 1: 1 alert
    alerts_day1 = [{
        "account_number": "ACCT_999",
        "individual_name": "TARGET USER",
        "transaction_frequency": 4,
        "total_usd_equivalent": 2000.0,
    }]
    breached = ledger.record_daily_alerts("visa", "2026-10-01", alerts_day1, threshold=3)
    assert len(breached) == 0

    state = ledger.load()
    assert state["visa:ACCT_999"]["cumulative_alerts"] == 1

    # Re-running Day 1 should NOT double-increment (Idempotent!)
    ledger.record_daily_alerts("visa", "2026-10-01", alerts_day1, threshold=3)
    state = ledger.load()
    assert state["visa:ACCT_999"]["cumulative_alerts"] == 1

    # Day 2: 2nd alert
    alerts_day2 = [{
        "account_number": "ACCT_999",
        "individual_name": "TARGET USER",
        "transaction_frequency": 4,
        "total_usd_equivalent": 2000.0,
    }]
    breached = ledger.record_daily_alerts("visa", "2026-10-02", alerts_day2, threshold=3)
    assert len(breached) == 0
    state = ledger.load()
    assert state["visa:ACCT_999"]["cumulative_alerts"] == 2

    # Day 3: 3rd alert -> THRESHOLD BREACHED!
    alerts_day3 = [{
        "account_number": "ACCT_999",
        "individual_name": "TARGET USER",
        "transaction_frequency": 4,
        "total_usd_equivalent": 2000.0,
    }]
    breached = ledger.record_daily_alerts("visa", "2026-10-03", alerts_day3, threshold=3)
    assert len(breached) == 1
    assert breached[0]["account_number"] == "ACCT_999"
    assert breached[0]["cumulative_alerts"] == 3


def test_report_engine_full_flow(temp_env):
    provider = FileSimulationProvider(
        input_files_dir=temp_env["input_dir"],
        monthly_files_dir=temp_env["temp_dir"],
    )
    ledger = AlertLedger(ledger_path=temp_env["ledger_path"])

    engine = TMSReportEngine(
        data_provider=provider,
        ledger=ledger,
        day_output_dir=temp_env["day_out_dir"],
        cumulative_output_dir=temp_env["cum_out_dir"],
    )

    # Run Day 1
    res1 = engine.generate_daily_report("visa", "2026-10-01", cumulative_threshold=3)
    assert res1["flagged_individuals_count"] == 1
    assert res1["cumulative_breached_count"] == 0
    assert os.path.exists(res1["daily_report_filepath"])

    # Run Day 2
    res2 = engine.generate_daily_report("visa", "2026-10-02", cumulative_threshold=3)
    assert res2["flagged_individuals_count"] == 1
    assert res2["cumulative_breached_count"] == 0

    # Run Day 3 -> Triggers cumulative dossier!
    res3 = engine.generate_daily_report("visa", "2026-10-03", cumulative_threshold=3)
    assert res3["flagged_individuals_count"] == 1
    assert res3["cumulative_breached_count"] == 1

    cum_report = res3["cumulative_reports"][0]
    assert cum_report["account_number"] == "ACCT_999"
    assert os.path.exists(cum_report["report_filepath"])

    # Verify daily report contains Currency Notice sheet
    day_xl = pd.ExcelFile(res1["daily_report_filepath"])
    assert "Alerts Summary" in day_xl.sheet_names
    assert "Flagged Transactions" in day_xl.sheet_names
    assert "Currency Notice" in day_xl.sheet_names

    # Verify cumulative excel workbook has all 3 sheets
    xl = pd.ExcelFile(cum_report["report_filepath"])
    assert "Dossier Overview" in xl.sheet_names
    assert "Alert Milestones" in xl.sheet_names
    assert "Full Transaction History" in xl.sheet_names

    overview_sheet = xl.parse("Dossier Overview")
    overview_fields = set(overview_sheet["Field"].astype(str))
    assert "Currency Notice" in overview_fields
    assert "Total Days Flagged" in overview_fields
    assert "Longest Back-to-Back Streak" in overview_fields
    assert "Why This Report Was Created" in overview_fields
    assert "Cumulative Alert Count" not in overview_fields
    assert "Current Consecutive Streak" not in overview_fields
    assert "Cumulative Threshold (Consecutive Days)" not in overview_fields

    history_sheet = xl.parse("Full Transaction History")
    # All 12 historical transactions must be present
    assert len(history_sheet) == 12


def test_api_automated_endpoints():
    client = TestClient(app)

    # 1. Overview
    resp = client.get("/api/task1/automated/overview")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "yesterday_date" in data
    assert "ledger_summary" in data

    # 2. Ledger endpoint
    resp_ledger = client.get("/api/task1/automated/ledger")
    assert resp_ledger.status_code == 200
    assert isinstance(resp_ledger.json(), dict)


def test_consecutive_streak_trigger_and_non_consecutive_no_trigger(temp_env):
    """3 consecutive back-to-back days trigger (including across month boundary),
    while 3 non-consecutive days do NOT trigger cumulative dossier generation."""
    # Direct streak helper check across month boundary
    curr, max_s = compute_consecutive_streaks(["2026-11-29", "2026-11-30", "2026-12-01"])
    assert curr == 3
    assert max_s == 3

    ledger = AlertLedger(ledger_path=temp_env["ledger_path"])
    non_consec_alert = [{
        "account_number": "ACCT_GAP",
        "individual_name": "GAP USER",
        "transaction_frequency": 5,
        "total_usd_equivalent": 2500.0,
    }]

    # Non-consecutive dates: Nov 01, Nov 05, Nov 10 -> 3 total alerts, max streak = 1 -> MUST NOT breach
    for dt in ("2026-11-01", "2026-11-05", "2026-11-10"):
        breached = ledger.record_daily_alerts("visa", dt, non_consec_alert, threshold=3)
        assert breached == []

    # Consecutive dates across month boundary: Nov 29, Nov 30, Dec 01 -> MUST breach on Dec 01
    consec_alert = [{
        "account_number": "ACCT_CONSEC",
        "individual_name": "STREAK USER",
        "transaction_frequency": 4,
        "total_usd_equivalent": 2200.0,
    }]
    assert ledger.record_daily_alerts("visa", "2026-11-29", consec_alert, threshold=3) == []
    assert ledger.record_daily_alerts("visa", "2026-11-30", consec_alert, threshold=3) == []
    breached = ledger.record_daily_alerts("visa", "2026-12-01", consec_alert, threshold=3)
    assert len(breached) == 1
    assert breached[0]["account_number"] == "ACCT_CONSEC"
    assert breached[0]["consecutive_streak"] == 3
    assert breached[0]["max_consecutive_streak"] == 3

    summary = ledger.get_ledger_summary()
    assert summary["total_tracked_accounts"] == 2
    assert summary["cumulative_breached_count"] == 1


def test_no_truncation_caps_in_ledger_and_overview(temp_env, monkeypatch):
    """Ensure get_ledger_summary() returns >20 accounts and overview returns >25 daily/cumulative reports."""
    ledger = AlertLedger(ledger_path=temp_env["ledger_path"])
    for i in range(25):
        ledger.record_daily_alerts(
            "visa",
            "2026-11-01",
            [{
                "account_number": f"ACCT_{i:03d}",
                "individual_name": f"USER {i}",
                "transaction_frequency": 4,
                "total_usd_equivalent": 1800.0,
            }],
            threshold=3,
        )

    summary = ledger.get_ledger_summary()
    assert summary["total_tracked_accounts"] == 25
    assert len(summary["top_flagged_accounts"]) == 25

    # Create 27 daily report files and 27 cumulative files in temp_env
    for i in range(1, 28):
        day_path = os.path.join(temp_env["day_out_dir"], f"daily_report_visa_2026-11-{i:02d}.xlsx")
        pd.DataFrame([{"Account Number": f"A{i}"}]).to_excel(day_path, index=False)
        cum_path = os.path.join(temp_env["cum_out_dir"], f"cumulative_visa_A{i:02d}_2026-11-{i:02d}.xlsx")
        pd.DataFrame([{"Field": "Account", "Value": f"A{i}"}]).to_excel(cum_path, index=False)

    test_settings = replace(
        settings,
        INPUT_FILES_DIR=temp_env["input_dir"],
        DAY_OUTPUT_DIR=temp_env["day_out_dir"],
        CUMULATIVE_OUTPUT_DIR=temp_env["cum_out_dir"],
        ALERT_LEDGER_PATH=temp_env["ledger_path"],
        SIMULATE_DATE="",
        SIMULATE_CURRENT_DATE="",
        SIMULATE_ANCHOR_DATE="",
    )
    temp_provider = FileSimulationProvider(
        input_files_dir=temp_env["input_dir"],
        monthly_files_dir=temp_env["temp_dir"],
    )
    temp_engine = TMSReportEngine(
        data_provider=temp_provider,
        ledger=ledger,
        day_output_dir=temp_env["day_out_dir"],
        cumulative_output_dir=temp_env["cum_out_dir"],
    )
    monkeypatch.setattr(TMSReportEngine, "_clock_override", None)
    monkeypatch.setattr(report_engine_mod, "settings", test_settings)
    monkeypatch.setattr(task1_router, "settings", test_settings)
    monkeypatch.setattr(task1_router, "report_engine", temp_engine)
    monkeypatch.setattr(task1_router, "alert_ledger", ledger)
    monkeypatch.setattr(task1_router, "get_data_provider", lambda: temp_provider)

    client = TestClient(app)
    resp = client.get("/api/task1/automated/overview")
    assert resp.status_code == 200
    data = resp.json()
    assert data["daily_reports_count"] == 27
    assert len(data["recent_daily_reports"]) == 27
    assert data["cumulative_reports_count"] == 27
    assert len(data["recent_cumulative_reports"]) == 27
    assert len(data["ledger_summary"]["top_flagged_accounts"]) == 25
    # Verify fallback to latest active report date & month (2026-11-27 / 2026-11)
    assert data["yesterday_date"] == "2026-11-27"
    assert data["is_fallback_date"] is True
    assert data["monthly_summary"]["current_month"] == "2026-11"


def test_file_simulation_provider_prioritizes_input_files(temp_env):
    """input_files/{card}_*.xlsx must take priority over stale monthly files in monthly_files_dir."""
    stale_dir = os.path.join(temp_env["temp_dir"], "stale_monthly")
    os.makedirs(stale_dir, exist_ok=True)
    pd.DataFrame([
        {"spdate": "01102026", "spacct": "ACCT_999", "spname": "STALE OCT", "spmcat": "6011", "spmusa": "999.0"}
    ]).to_excel(os.path.join(stale_dir, "visa_with_headers_20261028.xlsx"), index=False)

    provider = FileSimulationProvider(
        input_files_dir=temp_env["input_dir"],
        monthly_files_dir=stale_dir,
    )
    history = provider.get_individual_history("visa", "ACCT_999")
    # Should return all 12 rows from input_files/, NOT the 1 stale row from stale_dir
    assert len(history) == 12
    assert set(history["spname"]) == {"TARGET USER"}


def test_virtual_system_clock_and_skip_missing_inputs(temp_env, monkeypatch):
    """Verify SIMULATE_CURRENT_DATE + SIMULATE_ANCHOR_DATE auto-advance, present-day reset,
    and skip_missing_inputs=True handling when yesterday has no data."""
    monkeypatch.setattr(TMSReportEngine, "_clock_override", None)

    # Anchor 2026-12-10 with simulated current date 2026-12-02:
    # - On real day 2026-12-10 -> current = 2026-12-02, yesterday = 2026-12-01
    # - Next real day 2026-12-11 -> current = 2026-12-03, yesterday = 2026-12-02
    sim_settings = replace(
        settings,
        INPUT_FILES_DIR=temp_env["input_dir"],
        DAY_OUTPUT_DIR=temp_env["day_out_dir"],
        CUMULATIVE_OUTPUT_DIR=temp_env["cum_out_dir"],
        ALERT_LEDGER_PATH=temp_env["ledger_path"],
        SIMULATE_CURRENT_DATE="2026-12-02",
        SIMULATE_ANCHOR_DATE="2026-12-10",
        SIMULATE_DATE="",
    )
    monkeypatch.setattr(report_engine_mod, "settings", sim_settings)

    monkeypatch.setattr(TMSReportEngine, "_real_today", staticmethod(lambda tz=None: date(2026, 12, 10)))
    assert TMSReportEngine.get_current_date() == "2026-12-02"
    assert TMSReportEngine.get_yesterday_date() == "2026-12-01"

    monkeypatch.setattr(TMSReportEngine, "_real_today", staticmethod(lambda tz=None: date(2026, 12, 11)))
    assert TMSReportEngine.get_current_date() == "2026-12-03"
    assert TMSReportEngine.get_yesterday_date() == "2026-12-02"

    # Reset to present day ("") -> follows _real_today directly
    present_settings = replace(sim_settings, SIMULATE_CURRENT_DATE="", SIMULATE_ANCHOR_DATE="")
    monkeypatch.setattr(report_engine_mod, "settings", present_settings)
    assert TMSReportEngine.get_current_date() == "2026-12-11"
    assert TMSReportEngine.get_yesterday_date() == "2026-12-10"

    # Running daily batch with skip_missing_inputs=True when 2026-12-10 has no files skips cleanly
    provider = FileSimulationProvider(input_files_dir=temp_env["input_dir"], monthly_files_dir=temp_env["temp_dir"])
    ledger = AlertLedger(ledger_path=temp_env["ledger_path"])
    engine = TMSReportEngine(
        data_provider=provider,
        ledger=ledger,
        day_output_dir=temp_env["day_out_dir"],
        cumulative_output_dir=temp_env["cum_out_dir"],
    )
    res = engine.run_daily_batch(target_date="2026-12-10", skip_missing_inputs=True)
    assert res["status"] == "success"
    assert set(res["skipped_cards"]) == {"visa", "pinelabs", "vegapay"}
    assert not os.path.exists(os.path.join(temp_env["day_out_dir"], "daily_report_visa_2026-12-10.xlsx"))


def test_sql_database_provider_expressions():
    """Verify SQLDatabaseProvider uses safe LEFT(..., 10) date parsing for PineLabs/Vegapay."""
    pine_expr = SQLDatabaseProvider._pine_date_expr("[Transaction Date]")
    vega_expr = SQLDatabaseProvider._vega_date_expr("[Transaction Date]")
    visa_expr = SQLDatabaseProvider._visa_date_expr("spdate")
    assert "LEFT(LTRIM(RTRIM(CAST([Transaction Date] AS VARCHAR(30)))), 10), 103" in pine_expr
    assert "LEFT(LTRIM(RTRIM(CAST([Transaction Date] AS VARCHAR(30)))), 10), 105" in vega_expr
    assert "RIGHT('00000000' + LTRIM(RTRIM(CAST(spdate AS VARCHAR(8)))), 8)" in visa_expr
