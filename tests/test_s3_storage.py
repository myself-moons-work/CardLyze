"""Unit and local mock-server integration tests for AWS S3 and LocalStack Storage Adapter."""

import os
import shutil
import socketserver
import tempfile
import threading
import pytest
from botocore.stub import Stubber

from app.services.s3_storage import S3StorageManager
import tools.mock_s3_server as mock_s3_server


def test_s3_storage_disabled_by_default():
    """Verify S3StorageManager is inactive when STORAGE_BACKEND is 'local'."""
    mgr = S3StorageManager(storage_backend="local")
    assert mgr.is_enabled is False
    # In disabled mode, upload returns None without attempting any network call
    res = mgr.upload_daily_report("nonexistent.xlsx", "visa", "2026-11-08")
    assert res is None


def test_s3_storage_upload_daily_report_mocked():
    """Test daily report upload to S3 using botocore Stubber."""
    mgr = S3StorageManager(
        storage_backend="s3",
        bucket_name="test-tms-bucket",
        region_name="ap-south-1",
        save_clean_reports=True,
    )
    assert mgr.is_enabled is True
    client = mgr._get_client()

    with Stubber(client) as stubber:
        # Mock head_bucket check
        stubber.add_response("head_bucket", {})
        # Mock put_object / upload_file
        stubber.add_response("put_object", {})

        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            tmp.write(b"MOCK_EXCEL_BYTES")
            tmp_path = tmp.name

        target_path = os.path.join(os.path.dirname(tmp_path), "daily_report_visa_2026-11-08.xlsx")
        try:
            os.replace(tmp_path, target_path)
            uri = mgr.upload_daily_report(target_path, "visa", "2026-11-08", is_clean=False)
            assert uri == "s3://test-tms-bucket/daily_reports/visa/2026-11-08/daily_report_visa_2026-11-08.xlsx"
        finally:
            if os.path.exists(target_path):
                os.remove(target_path)


def test_s3_storage_skip_clean_reports():
    """Verify that when save_clean_reports=False, clean reports with 0 alerts are not uploaded."""
    mgr = S3StorageManager(
        storage_backend="s3",
        save_clean_reports=False,
    )
    # Should skip immediately without initializing or calling S3
    uri = mgr.upload_daily_report("some_clean_report.xlsx", "visa", "2026-11-08", is_clean=True)
    assert uri is None


def test_s3_storage_ledger_sync():
    """Test alert ledger upload synchronization with S3."""
    mgr = S3StorageManager(
        storage_backend="s3",
        bucket_name="test-tms-bucket",
        region_name="ap-south-1",
    )
    client = mgr._get_client()

    with Stubber(client) as stubber:
        stubber.add_response("head_bucket", {})
        stubber.add_response("put_object", {})

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
            tmp.write(b'{"ledger": "test"}')
            tmp_path = tmp.name

        try:
            success = mgr.sync_ledger_to_s3(tmp_path)
            assert success is True
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)


def test_s3_storage_cumulative_report_upload():
    """Test cumulative full-history dossier upload to S3."""
    mgr = S3StorageManager(
        storage_backend="s3",
        bucket_name="test-tms-bucket",
        region_name="ap-south-1",
    )
    client = mgr._get_client()

    with Stubber(client) as stubber:
        stubber.add_response("head_bucket", {})
        stubber.add_response("put_object", {})

        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            tmp.write(b"DOSSIER_BYTES")
            tmp_path = tmp.name

        target_path = os.path.join(os.path.dirname(tmp_path), "cumulative_visa_P0000000001449799.xlsx")
        try:
            os.replace(tmp_path, target_path)
            uri = mgr.upload_cumulative_report(target_path, "visa", "P0000000001449799")
            assert uri == "s3://test-tms-bucket/cumulative_reports/visa/P0000000001449799/cumulative_visa_P0000000001449799.xlsx"
        finally:
            if os.path.exists(target_path):
                os.remove(target_path)


def test_mock_s3_server_roundtrip(monkeypatch):
    """Verify S3StorageManager works end-to-end against tools/mock_s3_server.py (LocalStack protocol)."""
    temp_dir = tempfile.mkdtemp(prefix="cardlyze_mock_s3_")
    monkeypatch.setattr(mock_s3_server, "STORAGE_DIR", temp_dir)

    class ReusableTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
        allow_reuse_address = True
        daemon_threads = True

    srv = ReusableTCPServer(("127.0.0.1", 0), mock_s3_server.MockS3Handler)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()

    try:
        mgr = S3StorageManager(
            storage_backend="s3",
            bucket_name="cardlyze-test-localstack",
            endpoint_url=f"http://127.0.0.1:{port}",
            region_name="ap-south-1",
            access_key_id="test",
            secret_access_key="test",
        )
        src_file = os.path.join(temp_dir, "daily_report_visa_2026-12-01.xlsx")
        payload = b"PK\x03\x04MOCK_XLSX_BINARY_PAYLOAD" * 50
        with open(src_file, "wb") as f:
            f.write(payload)

        uri = mgr.upload_daily_report(src_file, "visa", "2026-12-01", is_clean=False)
        assert uri == "s3://cardlyze-test-localstack/daily_reports/visa/2026-12-01/daily_report_visa_2026-12-01.xlsx"

        conn = mgr.check_connection()
        assert conn["reachable"] is True
        assert conn["object_count"] == 1

        dl_file = os.path.join(temp_dir, "downloaded.xlsx")
        ok = mgr.download_file("daily_reports/visa/2026-12-01/daily_report_visa_2026-12-01.xlsx", dl_file)
        assert ok is True
        with open(dl_file, "rb") as f:
            assert f.read() == payload
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(temp_dir, ignore_errors=True)
