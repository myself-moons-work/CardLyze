"""Zero-Dependency Local S3 Mock Server for CardLyze.

Simulates AWS S3 on http://127.0.0.1:4566 without requiring Docker or LocalStack.
Compatible with boto3.client('s3', endpoint_url='http://127.0.0.1:4566').

Supports:
- HeadBucket / HeadObject (returns 404 when missing, Content-Length & ETag when present)
- CreateBucket / PutObject (handles Content-Length, Transfer-Encoding: chunked, and aws-chunked)
- GetObject / ListObjects & ListObjectsV2 XML responses

Usage:
    python tools/mock_s3_server.py
"""

from datetime import datetime, timezone
import http.server
import logging
import os
import socketserver
import sys
import urllib.parse
import xml.sax.saxutils as xml_utils

PORT = 4566
STORAGE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".s3_mock_storage")

logging.basicConfig(level=logging.INFO, format="%(asctime)s [MOCK-S3] %(message)s")
logger = logging.getLogger("MockS3")


def _parse_bucket_and_key(raw_request_path: str):
    parsed = urllib.parse.urlsplit(raw_request_path)
    raw_path = urllib.parse.unquote(parsed.path.lstrip("/"))
    parts = raw_path.split("/", 1)
    bucket = parts[0] if parts and parts[0] else ""
    key = parts[1] if len(parts) > 1 else ""
    query = urllib.parse.parse_qs(parsed.query)
    return bucket, key, query


def _safe_dest_path(bucket: str, key: str) -> str:
    base = os.path.abspath(os.path.join(STORAGE_DIR, bucket))
    target = os.path.abspath(os.path.join(base, key.replace("/", os.sep)))
    if not (target == base or target.startswith(base + os.sep)):
        raise ValueError("Invalid S3 key path")
    return target


def _decode_aws_chunked(raw_stream_bytes: bytes) -> bytes:
    """Decode AWS SigV4 streaming (aws-chunked) payload if present."""
    pos = 0
    out = bytearray()
    n = len(raw_stream_bytes)
    while pos < n:
        crlf = raw_stream_bytes.find(b"\r\n", pos)
        if crlf == -1:
            break
        header_line = raw_stream_bytes[pos:crlf].decode("ascii", errors="replace")
        size_hex = header_line.split(";", 1)[0].strip()
        try:
            chunk_len = int(size_hex, 16)
        except ValueError:
            return raw_stream_bytes
        pos = crlf + 2
        if chunk_len == 0:
            break
        out.extend(raw_stream_bytes[pos : pos + chunk_len])
        pos += chunk_len + 2  # skip trailing \r\n
    return bytes(out)


class MockS3Handler(http.server.BaseHTTPRequestHandler):
    """Handles basic S3 REST requests: HEAD, PUT, GET, and DELETE."""

    protocol_version = "HTTP/1.1"

    def end_headers(self):
        self.send_header("Connection", "close")
        self.close_connection = True
        super().end_headers()

    def _read_request_body(self) -> bytes:
        transfer_encoding = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in transfer_encoding:
            buf = bytearray()
            while True:
                line = self.rfile.readline()
                if not line:
                    break
                size_str = line.strip().split(b";", 1)[0]
                try:
                    chunk_size = int(size_str, 16)
                except ValueError:
                    break
                if chunk_size == 0:
                    # Consume trailing headers/blank line
                    while True:
                        trailer = self.rfile.readline()
                        if not trailer or trailer in (b"\r\n", b"\n"):
                            break
                    break
                buf.extend(self.rfile.read(chunk_size))
                self.rfile.read(2)  # \r\n
            raw_bytes = bytes(buf)
        else:
            content_length = int(self.headers.get("Content-Length", 0) or 0)
            raw_bytes = self.rfile.read(content_length) if content_length > 0 else b""

        content_encoding = (self.headers.get("Content-Encoding") or "").lower()
        sha_hdr = (self.headers.get("x-amz-content-sha256") or "").upper()
        if "aws-chunked" in content_encoding or sha_hdr.startswith("STREAMING-"):
            return _decode_aws_chunked(raw_bytes)
        return raw_bytes

    def do_HEAD(self):
        bucket, key, _ = _parse_bucket_and_key(self.path)
        if not bucket:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if not key:
            bucket_dir = os.path.join(STORAGE_DIR, bucket)
            if os.path.isdir(bucket_dir):
                self.send_response(200)
                self.send_header("Content-Type", "application/xml")
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
            return

        try:
            target_path = _safe_dest_path(bucket, key)
        except ValueError:
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if os.path.isfile(target_path):
            size = os.path.getsize(target_path)
            self.send_response(200)
            self.send_header("Content-Length", str(size))
            self.send_header("ETag", '"mock-s3-etag-ok"')
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def do_PUT(self):
        bucket, key, _ = _parse_bucket_and_key(self.path)
        body = self._read_request_body()

        if not bucket:
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if not key:
            bucket_dir = os.path.join(STORAGE_DIR, bucket)
            os.makedirs(bucket_dir, exist_ok=True)
            logger.info("Created S3 bucket: s3://%s", bucket)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        try:
            dest_path = _safe_dest_path(bucket, key)
        except ValueError:
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        with open(dest_path, "wb") as f:
            f.write(body)

        logger.info("Successfully received: s3://%s/%s (%d bytes)", bucket, key, len(body))
        self.send_response(200)
        self.send_header("ETag", '"mock-s3-etag-ok"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        bucket, key, query = _parse_bucket_and_key(self.path)
        if not bucket:
            self.send_response(200)
            self.send_header("Content-Type", "application/xml")
            payload = b"<ListAllMyBucketsResult></ListAllMyBucketsResult>"
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if not key:
            bucket_dir = os.path.join(STORAGE_DIR, bucket)
            if not os.path.isdir(bucket_dir):
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            prefix = query.get("prefix", [""])[0]
            contents_xml = []
            for root, _, files in os.walk(bucket_dir):
                for fname in sorted(files):
                    full = os.path.join(root, fname)
                    rel_key = os.path.relpath(full, bucket_dir).replace(os.sep, "/")
                    if prefix and not rel_key.startswith(prefix):
                        continue
                    stat = os.stat(full)
                    mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%S.000Z"
                    )
                    contents_xml.append(
                        f"<Contents>"
                        f"<Key>{xml_utils.escape(rel_key)}</Key>"
                        f"<LastModified>{mtime}</LastModified>"
                        f"<ETag>\"mock-s3-etag-ok\"</ETag>"
                        f"<Size>{stat.st_size}</Size>"
                        f"</Contents>"
                    )

            xml_body = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                f"<Name>{xml_utils.escape(bucket)}</Name>"
                f"<Prefix>{xml_utils.escape(prefix)}</Prefix>"
                f"<KeyCount>{len(contents_xml)}</KeyCount>"
                f"<IsTruncated>false</IsTruncated>"
                f"{''.join(contents_xml)}"
                "</ListBucketResult>"
            ).encode("utf-8")

            self.send_response(200)
            self.send_header("Content-Type", "application/xml")
            self.send_header("Content-Length", str(len(xml_body)))
            self.end_headers()
            self.wfile.write(xml_body)
            return

        try:
            target_path = _safe_dest_path(bucket, key)
        except ValueError:
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if os.path.isfile(target_path):
            with open(target_path, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("ETag", '"mock-s3-etag-ok"')
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()
            self.wfile.write(content)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, format, *args):
        # Suppress noisy default HTTP request log
        pass


def main():
    os.makedirs(STORAGE_DIR, exist_ok=True)
    server_address = ("127.0.0.1", PORT)

    class ReusableTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
        allow_reuse_address = True
        daemon_threads = True

    try:
        with ReusableTCPServer(server_address, MockS3Handler) as httpd:
            print("=" * 70)
            print(f"CardLyze Zero-Dependency Local S3 Mock Server running on http://127.0.0.1:{PORT}")
            print(f"Uploaded S3 objects stored locally at: {STORAGE_DIR}")
            print("Press CTRL+C to stop.")
            print("=" * 70)
            httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Mock S3 Server.")
    except Exception as exc:
        print(f"Failed to start server on port {PORT}: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
