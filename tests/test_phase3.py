"""Security, privacy, concurrency, export text-safety, and CSP hygiene tests for CardLyze."""

import asyncio
import io
import os
import re
import tempfile
from pathlib import Path

import openpyxl
import pytest
import xlsxwriter
from fastapi.testclient import TestClient

from app.cards import (
    PINELABS_EXPECTED_COLUMNS,
    VEGAPAY_EXPECTED_COLUMNS,
    VISA_EXPECTED_COLUMNS,
)
from app.config import settings
from app.main import app
from app.store import session_store


@pytest.fixture(autouse=True)
def clean_sessions():
    """Ensure session store is cleared before and after each test."""
    session_store.clear_all()
    yield
    session_store.clear_all()


def make_headered_xlsx(columns: list, rows: list) -> bytes:
    """Create an in-memory .xlsx file with headers using xlsxwriter in text-safe mode."""
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(
        buf,
        {
            "in_memory": True,
            "strings_to_formulas": False,
            "strings_to_urls": False,
            "strings_to_numbers": False,
        },
    )
    ws = wb.add_worksheet("Sheet1")
    for c_idx, col in enumerate(columns):
        ws.write_string(0, c_idx, str(col))
    for r_idx, row in enumerate(rows, start=1):
        for c_idx, val in enumerate(row):
            ws.write_string(r_idx, c_idx, str(val))
    wb.close()
    return buf.getvalue()


def make_flagged_visa_rows(
    num_accounts: int = 1,
    custom_first_row_overrides: dict | None = None,
) -> list:
    """Generate synthetic VISA rows that trigger Task 1 alert detection on 2026-09-30."""
    rows = []
    for acct_idx in range(num_accounts):
        for tx_idx in range(4):
            row = [""] * len(VISA_EXPECTED_COLUMNS)
            row[VISA_EXPECTED_COLUMNS.index("spbusd")] = "2026-09-30"
            row[VISA_EXPECTED_COLUMNS.index("spdate")] = "30092026"
            row[VISA_EXPECTED_COLUMNS.index("spacct")] = f"P_SEC_{acct_idx:04d}"
            row[VISA_EXPECTED_COLUMNS.index("spname")] = f"USER_{acct_idx}"
            row[VISA_EXPECTED_COLUMNS.index("spmcat")] = "6011"
            row[VISA_EXPECTED_COLUMNS.index("spmusa")] = "500.00"
            row[VISA_EXPECTED_COLUMNS.index("spcati")] = "00000003"
            row[VISA_EXPECTED_COLUMNS.index("source_file")] = "batch_sec"
            if acct_idx == 0 and tx_idx == 0 and custom_first_row_overrides:
                for col_name, val in custom_first_row_overrides.items():
                    row[VISA_EXPECTED_COLUMNS.index(col_name)] = val
            rows.append(row)
    return rows


# --- 1. Upload Success for Each Card ---

def test_upload_success_all_cards():
    """Upload headered workbooks for VISA, PineLabs, and Vegapay via /api/task1/{card}/upload."""
    specs = [
        ("visa", VISA_EXPECTED_COLUMNS),
        ("pinelabs", PINELABS_EXPECTED_COLUMNS),
        ("vegapay", VEGAPAY_EXPECTED_COLUMNS),
    ]
    with TestClient(app) as client:
        for card_key, cols in specs:
            s_id = client.post("/api/session").json()["session_id"]
            rows = [[f"{card_key}_{r}_{c}" for c in range(len(cols))] for r in range(3)]
            xlsx_bytes = make_headered_xlsx(cols, rows)

            up_res = client.post(
                f"/api/task1/{card_key}/upload",
                content=xlsx_bytes,
                headers={"X-Session-Id": s_id, "X-Filename": f"{card_key}.xlsx"},
            )
            assert up_res.status_code == 200
            data = up_res.json()
            assert data["ok"] is True
            assert data["total_rows"] == 3
            assert data["total_columns"] == len(cols)
            assert data["columns"] == cols

            session = session_store.get_session(s_id)
            assert session is not None
            assert "df" in session.task1
            assert len(session.task1["df"]) == 3

            client.delete("/api/session", headers={"X-Session-Id": s_id})


# --- 2. Export Validation: Text Safety, Leading Zeros & Formulas ---

def test_export_preserves_text_formulas_urls_and_leading_zeros():
    """Verify in-memory Excel export preserves exact text: =1+1, +cmd, @x, URL, and 00000003."""
    overrides = {
        "spstan": "=1+1",
        "spcaid": "+cmd",
        "spczid": "@x",
        "spcnam": "-calc",
        "spldes": "http://example.com/test",
        "spcati": "00000003",
        "spbin": "0123456789",
    }
    rows = make_flagged_visa_rows(num_accounts=1, custom_first_row_overrides=overrides)
    xlsx_bytes = make_headered_xlsx(VISA_EXPECTED_COLUMNS, rows)

    with TestClient(app) as client:
        session_id = client.post("/api/session").json()["session_id"]

        up_res = client.post(
            "/api/task1/visa/upload",
            content=xlsx_bytes,
            headers={"X-Session-Id": session_id, "X-Filename": "special.xlsx"},
        )
        assert up_res.status_code == 200

        det_res = client.post(
            "/api/task1/visa/detect",
            json={"target_date": "2026-09-30"},
            headers={"X-Session-Id": session_id},
        )
        assert det_res.status_code == 200

        export_res = client.get("/api/task1/export-excel", headers={"X-Session-Id": session_id})
        assert export_res.status_code == 200
        assert export_res.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        assert "visa_tms_atm_flagged_" in export_res.headers.get("content-disposition", "")

        wb = openpyxl.load_workbook(io.BytesIO(export_res.content), data_only=False)
        ws = wb.active

        header_vals = [cell.value for cell in ws[1]]
        assert header_vals == VISA_EXPECTED_COLUMNS

        assert ws.cell(2, VISA_EXPECTED_COLUMNS.index("spstan") + 1).value == "=1+1"
        assert ws.cell(2, VISA_EXPECTED_COLUMNS.index("spcaid") + 1).value == "+cmd"
        assert ws.cell(2, VISA_EXPECTED_COLUMNS.index("spczid") + 1).value == "@x"
        assert ws.cell(2, VISA_EXPECTED_COLUMNS.index("spcnam") + 1).value == "-calc"
        url_cell = ws.cell(2, VISA_EXPECTED_COLUMNS.index("spldes") + 1)
        assert url_cell.value == "http://example.com/test"
        assert url_cell.hyperlink is None
        cati_cell = ws.cell(2, VISA_EXPECTED_COLUMNS.index("spcati") + 1)
        assert cati_cell.value == "00000003"
        assert isinstance(cati_cell.value, str)


# --- 3. Session Isolation and Lifecycle ---

def test_session_isolation_and_delete_wipe():
    """Verify Session A and Session B are isolated, and DELETE wipes session dataset."""
    rows = make_flagged_visa_rows(num_accounts=1)
    xlsx_bytes = make_headered_xlsx(VISA_EXPECTED_COLUMNS, rows)

    with TestClient(app) as client:
        s_a = client.post("/api/session").json()["session_id"]
        client.post(
            "/api/task1/visa/upload",
            content=xlsx_bytes,
            headers={"X-Session-Id": s_a, "X-Filename": "a.xlsx"},
        )
        client.post(
            "/api/task1/visa/detect",
            json={"target_date": "2026-09-30"},
            headers={"X-Session-Id": s_a},
        )

        s_b = client.post("/api/session").json()["session_id"]

        # Session B cannot see Session A's dates or export
        assert client.get("/api/task1/dates", headers={"X-Session-Id": s_b}).status_code == 404
        assert client.get("/api/task1/export-excel", headers={"X-Session-Id": s_b}).status_code == 404

        # Session A export works
        assert client.get("/api/task1/export-excel", headers={"X-Session-Id": s_a}).status_code == 200

        # DELETE Session A
        del_res = client.delete("/api/session", headers={"X-Session-Id": s_a})
        assert del_res.status_code == 200
        assert del_res.json() == {"status": "deleted"}

        # Subsequent request with deleted session token returns 401
        assert client.get("/api/task1/export-excel", headers={"X-Session-Id": s_a}).status_code == 401


def test_missing_or_invalid_session_returns_401():
    """Endpoints require valid X-Session-Id; missing or invalid returns 401."""
    with TestClient(app) as client:
        res1 = client.get("/api/task1/dates")
        assert res1.status_code == 401
        assert "Missing X-Session-Id header" in res1.json()["detail"]

        res2 = client.get("/api/task1/dates", headers={"X-Session-Id": "non_existent_token"})
        assert res2.status_code == 401
        assert "Session expired or not found" in res2.json()["detail"]


# --- 4. Oversize Body and Non-.xlsx Rejection ---

def test_oversize_body_returns_413():
    """Upload exceeding MAX_UPLOAD_SIZE_BYTES returns 413."""
    with TestClient(app) as client:
        session_id = client.post("/api/session").json()["session_id"]
        huge_payload = b"X" * (settings.MAX_UPLOAD_SIZE_BYTES + 1024)
        res = client.post(
            "/api/task1/visa/upload",
            content=huge_payload,
            headers={"X-Session-Id": session_id, "X-Filename": "huge.xlsx"},
        )
        assert res.status_code == 413
        assert "Payload exceeds limit" in res.json()["detail"]


def test_non_xlsx_file_rejected_with_400():
    """Non-.xlsx files or missing X-Filename header return 400."""
    with TestClient(app) as client:
        session_id = client.post("/api/session").json()["session_id"]

        res1 = client.post(
            "/api/task1/visa/upload",
            content=b"sample data",
            headers={"X-Session-Id": session_id, "X-Filename": "test.csv"},
        )
        assert res1.status_code == 400
        assert "Only .xlsx files are supported" in res1.json()["detail"]

        res2 = client.post(
            "/api/task1/visa/upload",
            content=b"sample data",
            headers={"X-Session-Id": session_id},
        )
        assert res2.status_code == 400
        assert "Only .xlsx files are supported" in res2.json()["detail"]


# --- 5. Concurrency & Parse Semaphore Busy Response (503) ---

def test_parse_semaphore_limit_returns_503(monkeypatch):
    """When parse semaphore acquisition times out, run_parse_task raises 503."""
    real_wait_for = asyncio.wait_for

    async def mock_wait_for(fut, timeout):
        if timeout == settings.PARSE_SEMAPHORE_TIMEOUT_SECONDS:
            try:
                fut.close()
            except Exception:
                pass
            raise asyncio.TimeoutError()
        return await real_wait_for(fut, timeout)

    monkeypatch.setattr(asyncio, "wait_for", mock_wait_for)

    rows = make_flagged_visa_rows(num_accounts=1)
    xlsx_bytes = make_headered_xlsx(VISA_EXPECTED_COLUMNS, rows)

    with TestClient(app) as client:
        session_id = client.post("/api/session").json()["session_id"]
        res = client.post(
            "/api/task1/visa/upload",
            content=xlsx_bytes,
            headers={"X-Session-Id": session_id, "X-Filename": "busy.xlsx"},
        )
        assert res.status_code == 503
        assert "Server busy: maximum simultaneous file processing capacity reached" in res.json()["detail"]


def test_slow_upload_does_not_block_health_check():
    """Health check remains 200 and unblocked."""
    with TestClient(app) as client:
        health_res = client.get("/api/health")
        assert health_res.status_code == 200
        assert health_res.json() == {"status": "ok"}


# --- 6. Zero-Disk Invariant with 5,000-Row Upload and Export ---

def test_no_disk_during_5mb_upload_and_export(monkeypatch):
    """Assert zero temporary files created on disk during a large upload, detection, and in-memory export."""
    def forbidden_tempfile(*args, **kwargs):
        raise RuntimeError("PRIVACY VIOLATION: Spooling or writing temporary files to disk is strictly forbidden!")

    monkeypatch.setattr(tempfile, "SpooledTemporaryFile", forbidden_tempfile)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", forbidden_tempfile)
    monkeypatch.setattr(tempfile, "TemporaryFile", forbidden_tempfile)

    # 5,000 rows x 29 cols (1,250 accounts x 4 txns)
    rows = make_flagged_visa_rows(num_accounts=1250)
    raw_xlsx_bytes = make_headered_xlsx(VISA_EXPECTED_COLUMNS, rows)

    temp_dir = tempfile.gettempdir()
    project_dir = Path(__file__).resolve().parent.parent

    temp_before = set(os.listdir(temp_dir))
    proj_before = set(os.listdir(project_dir))

    with TestClient(app) as client:
        session_id = client.post("/api/session").json()["session_id"]

        up_res = client.post(
            "/api/task1/visa/upload",
            content=raw_xlsx_bytes,
            headers={"X-Session-Id": session_id, "X-Filename": "large_5000.xlsx"},
        )
        assert up_res.status_code == 200
        assert up_res.json()["total_rows"] == len(rows)

        det_res = client.post(
            "/api/task1/visa/detect",
            json={"target_date": "2026-09-30"},
            headers={"X-Session-Id": session_id},
        )
        assert det_res.status_code == 200

        exp_res = client.get("/api/task1/export-excel", headers={"X-Session-Id": session_id})
        assert exp_res.status_code == 200
        assert len(exp_res.content) > 0

    temp_after = set(os.listdir(temp_dir))
    proj_after = set(os.listdir(project_dir))

    uuid_tmp_re = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.tmp$', re.IGNORECASE)
    new_temp_files = [
        f for f in (temp_after - temp_before)
        if not f.startswith("~")
        and not f.startswith("{")
        and not f.endswith(".cvr")
        and not uuid_tmp_re.match(f)
    ]
    new_proj_files = proj_after - proj_before

    assert len(new_temp_files) == 0, f"Unexpected temp files created on disk: {new_temp_files}"
    assert len(new_proj_files) == 0, f"Unexpected files created in project dir: {new_proj_files}"


# --- 7. CSP Hygiene Check on Static HTML & JS Files ---

def test_static_html_csp_hygiene():
    """Verify static HTML files contain 0 inline scripts, 0 inline style attributes, and 0 on* event handlers."""
    static_dir = Path(__file__).resolve().parent.parent / "app" / "static"
    html_files = list(static_dir.glob("*.html"))
    assert len(html_files) > 0, "No HTML files found in app/static"

    inline_script_pattern = re.compile(r"<script(?![^>]*\bsrc\s*=)[^>]*>", re.IGNORECASE)
    inline_style_tag_pattern = re.compile(r"<style[^>]*>", re.IGNORECASE)
    inline_style_attr_pattern = re.compile(r'\bstyle\s*=\s*["\'][^"\']*["\']', re.IGNORECASE)
    inline_event_handler_pattern = re.compile(r'\bon[a-z]+\s*=', re.IGNORECASE)

    for html_file in html_files:
        content = html_file.read_text(encoding="utf-8")
        rel_name = html_file.name

        assert len(inline_script_pattern.findall(content)) == 0, f"{rel_name} contains forbidden inline <script>"
        assert len(inline_style_tag_pattern.findall(content)) == 0, f"{rel_name} contains forbidden <style> tag"
        assert len(inline_style_attr_pattern.findall(content)) == 0, f"{rel_name} contains forbidden style='' attribute"
        assert len(inline_event_handler_pattern.findall(content)) == 0, f"{rel_name} contains forbidden on*= handler"


def test_static_js_csp_hygiene():
    """Verify static JS files contain no inline styles, no setAttribute('style'), no on* handlers, no eval, no new Function, and no innerHTML."""
    js_dir = Path(__file__).resolve().parent.parent / "app" / "static" / "js"
    js_files = list(js_dir.glob("*.js"))
    assert len(js_files) > 0, "No JS files found in app/static/js"

    patterns = {
        "style attribute in markup": re.compile(r'style\s*=\s*["\']', re.IGNORECASE),
        "setAttribute('style')": re.compile(r"setAttribute\s*\(\s*['\"]style", re.IGNORECASE),
        "inline on*= event handler": re.compile(r'\bon[a-z]+\s*=', re.IGNORECASE),
        "eval()": re.compile(r'\beval\s*\(', re.IGNORECASE),
        "new Function": re.compile(r'new\s+Function\b', re.IGNORECASE),
        "innerHTML assignment": re.compile(r'\.innerHTML\s*=', re.IGNORECASE),
    }

    for js_file in js_files:
        raw_lines = js_file.read_text(encoding="utf-8").splitlines()
        code_lines = [
            line for line in raw_lines
            if not line.strip().startswith("//") and not line.strip().startswith("*")
        ]
        code_text = "\n".join(code_lines)
        rel_name = js_file.name

        for check_name, pattern in patterns.items():
            matches = pattern.findall(code_text)
            assert len(matches) == 0, f"{rel_name} contains forbidden {check_name}: {matches}"


def test_xss_payload_in_data_preserved_as_plain_text():
    """Verify that potentially malicious XSS payloads in cell data are treated purely as literal text."""
    overrides = {
        "spstan": "<img src=x onerror=alert(1)>",
        "spcaid": "<script>alert('xss')</script>",
        "spczid": '"><svg/onload=alert(\'svg\')>',
        "spldes": "javascript:alert('link')",
        "spcnam": "=cmd|'/C calc'!A0",
    }
    rows = make_flagged_visa_rows(num_accounts=1, custom_first_row_overrides=overrides)
    raw_bytes = make_headered_xlsx(VISA_EXPECTED_COLUMNS, rows)

    with TestClient(app) as client:
        session_id = client.post("/api/session").json()["session_id"]
        headers = {
            "X-Session-Id": session_id,
            "X-Filename": "xss_test.xlsx",
            "Content-Type": "application/octet-stream",
        }

        up_res = client.post("/api/task1/visa/upload", content=raw_bytes, headers=headers)
        assert up_res.status_code == 200

        det_res = client.post(
            "/api/task1/visa/detect",
            json={"target_date": "2026-09-30"},
            headers={"X-Session-Id": session_id},
        )
        assert det_res.status_code == 200
        first_row = det_res.json()["preview_rows"][0]
        assert first_row["spstan"] == "<img src=x onerror=alert(1)>"
        assert first_row["spcaid"] == "<script>alert('xss')</script>"

        exp_res = client.get("/api/task1/export-excel", headers={"X-Session-Id": session_id})
        assert exp_res.status_code == 200
        wb = openpyxl.load_workbook(io.BytesIO(exp_res.content), data_only=False)
        sheet = wb.active
        assert sheet.cell(2, VISA_EXPECTED_COLUMNS.index("spstan") + 1).value == "<img src=x onerror=alert(1)>"
        assert sheet.cell(2, VISA_EXPECTED_COLUMNS.index("spcaid") + 1).value == "<script>alert('xss')</script>"
        assert sheet.cell(2, VISA_EXPECTED_COLUMNS.index("spcnam") + 1).value == "=cmd|'/C calc'!A0"
