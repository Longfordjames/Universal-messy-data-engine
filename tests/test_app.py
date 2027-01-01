"""Exercise the loopback HTTP contract without opening a browser or using the internet."""

import csv
import io
import json
import os
import subprocess
import sys
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlsplit

from messy_data import app

ROOT = Path(__file__).resolve().parents[1]
MARKER = {"X-Messy-Data": "1"}
UPLOAD = {**MARKER, "Content-Type": "application/octet-stream"}
OPTIONS = "?seed=42&percent=50&faults=whitespace,missing,swapped"
EXAMPLE = (ROOT / "examples" / "orders.csv").read_bytes()


class WorkbenchTest(unittest.TestCase):
    def setUp(self):
        server = app.AppServer()
        self.addCleanup(server.server_close)
        worker = Thread(target=server.serve_forever, args=(0.02,))
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        self.server = server

    def request(self, path, body=None, headers=None, status=200, method=None):
        conn = HTTPConnection(*self.server.server_address, timeout=8)
        try:
            method = method or ("GET" if body is None else "POST")
            conn.request(method, path, body=body, headers=UPLOAD if headers is None else headers)
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, status, data[:200])
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertEqual(int(response.getheader("Content-Length")), len(data))
            if status >= 400:
                self.assertIn("error", json.loads(data))
                self.assertNotIn(b"PRIVATE_MARKER", data)
            return data, response.headers
        finally:
            conn.close()

    def test_static_allowlist(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        page, headers = self.request("/", headers={})
        self.assertIn(b"app.js", page)
        self.assertIn(b"style.css", page)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        for path in ("/style.css", "/app.js", "/logo.svg", "/icons.svg"):
            self.assertTrue(self.request(path)[0])
        self.assertEqual(self.request("/example.csv")[0], EXAMPLE)
        for path in ("/../README.md", "/%2e%2e/README.md", "/app.py", "/api/quit", "/api/usgs"):
            self.request(path, status=404)

    def test_local_origin_host_and_header(self):
        for headers in (
            {"Host": "localhost"},
            {"Host": "127.0.0.1"},
            {"Host": f"other.example:{self.server.server_port}"},
            {"Origin": "null"},
            {"Origin": self.server.origin + ".example"},
            {"Origin": "https://other.example"},
            {"Sec-Fetch-Site": "cross-site"},
        ):
            with self.subTest(headers=headers):
                self.request("/example.csv", headers=headers, status=403)
                self.request("/api/quit", b"", {**MARKER, **headers}, 403)
        self.request("/api/preview", headers={"Origin": "null"}, method="OPTIONS", status=403)
        for path in ("/api/preview" + OPTIONS, "/api/export" + OPTIONS, "/api/usgs", "/api/quit"):
            for headers in ({}, {"X-Messy-Data": "0"}):
                self.request(path, b"", headers, 403)
        self.request("/api/preview" + OPTIONS, EXAMPLE, {**UPLOAD, "Origin": self.server.origin})

    def test_reject_invalid_bodies_and_options(self):
        path = "/api/preview" + OPTIONS
        self.request(path, EXAMPLE, MARKER, 415)
        self.request(path, EXAMPLE, {**MARKER, "Content-Type": "text/plain"}, 415)
        for headers, status in (
            ({"Content-Length": str(app.MAX_INPUT + 1)}, 413),
            ({"Content-Length": "-1"}, 400),
            ({"Transfer-Encoding": "chunked"}, 400),
            ({"Content-Encoding": "gzip"}, 400),
        ):
            self.request(path, b"", {**UPLOAD, **headers}, status)
        for suffix in (
            "", OPTIONS + "&seed=0", OPTIONS + "&format=csv", OPTIONS.replace("50", "101"),
            OPTIONS.replace("42", "1.2"), OPTIONS.replace("42", "9007199254740992"),
            OPTIONS.replace("missing", "swapped"), OPTIONS.replace("missing", "unknown"),
            "?seed=0&percent=0&faults=",
        ):
            self.request("/api/preview" + suffix, EXAMPLE, status=400)
        self.request("/api/export" + OPTIONS + "&format=txt", EXAMPLE, status=400)
        self.request("/api/export" + OPTIONS, EXAMPLE, status=400)
        for path in ("/api/usgs", "/api/quit"):
            self.request(path, EXAMPLE, MARKER, 400)
            self.request(path + "?url=other", b"", MARKER, 400)

    def test_reject_duplicate_headers(self):
        for key, value in (("Host", f"127.0.0.1:{self.server.server_port}"),
                           ("Origin", self.server.origin), ("X-Messy-Data", "1"),
                           ("Content-Length", "0")):
            conn = HTTPConnection(*self.server.server_address, timeout=5)
            try:
                conn.putrequest("POST", "/api/quit", skip_host=True)
                for name, content in (("Host", f"127.0.0.1:{self.server.server_port}"),
                                      ("Origin", self.server.origin), ("X-Messy-Data", "1"),
                                      ("Content-Length", "0"), (key, value)):
                    conn.putheader(name, content)
                conn.endheaders()
                self.assertIn(conn.getresponse().status, (400, 403))
            finally:
                conn.close()

    def test_preview_all_counts_and_exports_match_cli(self):
        raw = ('\ufeffid,field,price\r\n' + ''.join(
            f'{i:04d},"gear,\ntest",1.20\r\n' for i in range(103)
        )).encode()
        response = json.loads(self.request("/api/preview" + OPTIONS, raw)[0])
        self.assertEqual(len(response["rows"]), 100)
        self.assertEqual(response["counts"]["csv_rows"], 103)
        self.assertEqual(response["counts"]["affected_rows"], 52)
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.csv"
            source.write_bytes(raw)
            for fmt in ("jsonl", "csv"):
                target = source.with_name("output." + fmt)
                subprocess.run(
                    [sys.executable, "-B", "-m", "messy_data", "--csv", str(source),
                     "--output", str(target), "--format", fmt, "--seed", "42",
                     "--fault-percent", "50", "--faults", "whitespace,missing,swapped"],
                    cwd=ROOT, check=True, capture_output=True,
                )
                result, headers = self.request("/api/export" + OPTIONS + "&format=" + fmt, raw)
                self.assertIn("attachment", headers["Content-Disposition"])
                self.assertEqual(result, target.read_bytes())
                if fmt == "jsonl":
                    records = [json.loads(line) for line in result.splitlines()]
                    self.assertEqual(records[:100], response["rows"])
                else:
                    rows = list(csv.DictReader(io.StringIO(result.decode("utf-8-sig"), newline="")))
                    self.assertEqual(rows, [r["data"]["dirty"] for r in records])

    def test_preview_and_exports_keep_numeric_column_names_in_order(self):
        raw = b"Customer,2025,2024,Total\nA,05,01,06\n"
        headers = ["Customer", "2025", "2024", "Total"]
        preview = json.loads(self.request("/api/preview" + OPTIONS, raw)[0])
        self.assertEqual(preview["headers"], headers)
        exported = self.request("/api/export" + OPTIONS + "&format=csv", raw)[0]
        self.assertEqual(next(csv.reader(io.StringIO(exported.decode("utf-8-sig")))), headers)
        record = json.loads(self.request("/api/export" + OPTIONS + "&format=jsonl", raw)[0])
        self.assertEqual(set(record), {"case", "seed", "stage", "data"})
        self.assertEqual(list(record["data"]["clean"]), headers)
        self.assertEqual(list(record["data"]["dirty"]), headers)
        self.assertEqual(record, preview["rows"][0])

    def test_fault_subset_and_skipped_counts(self):
        for fault in ("missing", "whitespace", "swapped"):
            path = f"/api/preview?seed=-7&percent=100&faults={fault}"
            result = json.loads(self.request(path, EXAMPLE)[0])
            self.assertEqual({r["stage"] for r in result["rows"]}, {fault})
            self.assertEqual(result["counts"]["affected_rows"], 10)
        result = json.loads(self.request("/api/preview?seed=0&percent=100&faults=swapped",
                                         b"only\n001\n002\n")[0])
        self.assertEqual(result["counts"]["csv_skipped"], 2)
        self.assertEqual(result["counts"]["affected_rows"], 0)
        self.assertEqual({r["stage"] for r in result["rows"]}, {"clean"})

    def test_csv_diagnostics_are_safe_and_count_records_not_lines(self):
        limit = csv.field_size_limit()
        for raw, diagnostic in (
            (b"", "The CSV is empty."),
            (b"\nPRIVATE_MARKER\n", "The first row is blank."),
            (b"id,PRIVATE_MARKER\n", "only a header"),
            (b"PRIVATE_MARKER, ,qty\n1,2,3", "Column 2 has no name."),
            (b"PRIVATE_MARKER,x, PRIVATE_MARKER\n1,2,3", "Columns 1 and 3 have the same name"),
            (b'id,note\n1,"two\nlines"\nPRIVATE_MARKER\n', "Data record 2 has 1 field instead of 2."),
            (b"id,note\n" + b"1,x\n" * 100 + b"PRIVATE_MARKER,2,3", "Data record 101 has 3 fields"),
            (b'id,note\n1,"PRIVATE_MARKER', "Check the quotes in data record 1."),
            (b"id,note\n1,PRIVATE_MARKER\xff", "UTF-8"),
            (b"id\n" + b"x" * (limit + 1), f"data record 1 exceeds the limit of {limit}"),
        ):
            for endpoint in ("/api/preview" + OPTIONS, "/api/export" + OPTIONS + "&format=csv",
                             "/api/export" + OPTIONS + "&format=jsonl"):
                with self.subTest(diagnostic=diagnostic, endpoint=endpoint):
                    payload, headers = self.request(endpoint, raw, status=400)
                    self.assertIsNone(headers.get("Content-Disposition"))
                    self.assertEqual(set(json.loads(payload)), {"error"})
                    self.assertIn(diagnostic, json.loads(payload)["error"])
        # The same server must still accept the next valid file.
        preview = json.loads(self.request("/api/preview" + OPTIONS, EXAMPLE)[0])
        self.assertEqual(preview["counts"]["csv_rows"], 10)

    def test_unknown_errors_keep_paths_and_values_private(self):
        for error in (csv.Error, ValueError):
            with self.subTest(error=error), patch.object(
                app, "_generate", side_effect=error("/private/PRIVATE_MARKER.csv")
            ):
                self.request("/api/preview" + OPTIONS, EXAMPLE, status=400)

    def test_whitespace_stays_within_the_csv_field_limit(self):
        data = b"Notes\n" + b"x" * csv.field_size_limit() + b"\nshort\n"
        query = "?seed=9&percent=100&faults=whitespace"
        preview = json.loads(self.request("/api/preview" + query, data)[0])
        self.assertEqual(preview["counts"]["csv_skipped"], 1)
        self.assertEqual(preview["counts"]["affected_rows"], 1)
        result, _ = self.request("/api/export" + query + "&format=csv", data)
        rows = list(csv.DictReader(io.StringIO(result.decode(), newline="")))
        self.assertEqual(rows, [r["data"]["dirty"] for r in preview["rows"]])

    def test_private_temporary_files_and_no_partial_results(self):
        with TemporaryDirectory() as directory, patch("tempfile.tempdir", directory):
            original = app.cases

            def check_permissions(**kwargs):
                if os.name == "posix":
                    self.assertEqual(kwargs["csv_path"].stat().st_mode & 0o077, 0)
                return original(**kwargs)

            with patch.object(app, "cases", side_effect=check_permissions):
                for raw in (b"", b"a,a\n1,2", b"a\n\xff", b"a,b\n" + b"1,2\n" * 101 + b"PRIVATE_MARKER"):
                    for path in ("/api/preview" + OPTIONS, "/api/export" + OPTIONS + "&format=csv"):
                        self.request(path, raw, status=400)
                        self.assertEqual(list(Path(directory).iterdir()), [])
                self.request("/api/preview" + OPTIONS, EXAMPLE)
                # The browser receives the last byte just before handler cleanup.
                with self.server.generating:
                    self.assertEqual(list(Path(directory).iterdir()), [])

    def test_usgs_explicit_only_and_safe_error(self):
        info = {"url": "https://earthquake.usgs.gov/example.csv", "sha256": "a" * 64,
                "fetched_at": "2026-06-14T12:00:00Z"}
        with patch("messy_data.fetch.fetch_usgs", return_value=(EXAMPLE, info)) as fetch:
            self.request("/api/preview" + OPTIONS, EXAMPLE)
            self.request("/api/usgs", b"", {}, 403)
            fetch.assert_not_called()
            body, headers = self.request("/api/usgs", b"", MARKER)
            fetch.assert_called_once_with()
            self.assertEqual(body, EXAMPLE)
            self.assertEqual(headers["X-Source-URL"], info["url"])
            self.assertEqual(headers["X-SHA256"], info["sha256"])
            self.assertEqual(headers["X-Fetched-At"], info["fetched_at"])
            fetch.side_effect = OSError("PRIVATE_MARKER")
            self.request("/api/usgs", b"", MARKER, 502)


class StartupTest(unittest.TestCase):
    def test_bind_without_reverse_lookup(self):
        with patch("socket.getfqdn", side_effect=AssertionError("Unexpected DNS lookup")):
            with app.AppServer() as server:
                self.assertEqual(server.server_name, "127.0.0.1")
                self.assertEqual(server.server_port, server.server_address[1])
                self.assertEqual(server.origin, f"http://127.0.0.1:{server.server_port}")

    def test_url_file_no_console_and_shutdown(self):
        for no_console in (False, True):
            with self.subTest(no_console=no_console), TemporaryDirectory() as directory:
                target = Path(directory) / "url.txt"
                args = [sys.executable, "-B"]
                if no_console:
                    args += ["-c", "import sys; sys.stdout = None; from messy_data.app import main; "
                             "sys.exit(main())"]
                else:
                    args += ["-m", "messy_data.app"]
                args += ["--port", "0", "--no-browser", "--port-file", str(target)]
                with subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                    try:
                        deadline = time.monotonic() + 8
                        while (not target.exists() or not target.stat().st_size) and proc.poll() is None:
                            self.assertLess(time.monotonic(), deadline)
                            time.sleep(0.02)
                        url = target.read_bytes()
                        self.assertRegex(url, rb"^http://127\.0\.0\.1:[0-9]+/\n\Z")
                        location = urlsplit(url.decode().strip())
                        conn = HTTPConnection(location.hostname, location.port, timeout=5)
                        try:
                            conn.request("POST", "/api/quit", headers=MARKER)
                            self.assertEqual(json.loads(conn.getresponse().read()), {"ok": True})
                        finally:
                            conn.close()
                        stdout, stderr = proc.communicate(timeout=6)
                        self.assertEqual(proc.returncode, 0, stderr)
                        self.assertEqual(stdout.splitlines(), [] if no_console else url.splitlines())
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                result = subprocess.run(args, cwd=ROOT, capture_output=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(target.read_bytes(), url)
