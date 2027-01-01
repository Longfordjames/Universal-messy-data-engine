"""Exercise the optional USGS command offline, including failed publication."""

import hashlib
import io
import json
import os
import ssl
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from messy_data import __main__ as cli, fetch

URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.csv"
HEADER = b"time,latitude,longitude,depth,mag,id,place\r\n"
EVENT = '2026-06-14T00:00:00.123Z,10,-150,4.7,2.1,ab01,"Hawaiʻi, East"\r\n'.encode("utf-8")
RAW = b"\xef\xbb\xbf" + HEADER + EVENT


class Response(io.BytesIO):
    def __init__(self, raw=RAW, *, status=200, url=URL, mime="text/csv; charset=utf-8", **headers):
        super().__init__(raw)
        self.status = status
        self.url = url
        self.headers = Message()
        self.headers["Content-Type"] = mime
        for name, value in headers.items():
            self.headers[name] = value

    def geturl(self):
        return self.url


class FetchTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / "PRIVATE_MARKER Hawaiʻi events.csv"
        self.sidecar = self.output.with_suffix(".csv.json")
        opener = patch.object(fetch, "build_opener")
        self.build = opener.start()
        self.addCleanup(opener.stop)
        self.open = self.build.return_value.open
        self.open.return_value = Response()

    def run_cli(self, expected=0, *extra):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            try:
                status = fetch.main(["--output", str(self.output), *extra])
            except SystemExit as exc:
                status = exc.code
        self.assertNotIn("PRIVATE_MARKER", out.getvalue() + err.getvalue())
        self.assertEqual(status, expected, err.getvalue())

    def test_help_for_module_and_frozen_launcher(self):
        for frozen, prog, subcommand in (
            (False, "python -m messy_data", "python -m messy_data.fetch"),
            (True, "messy-data", "messy-data fetch"),
        ):
            for entry, expected in ((cli.main, prog), (fetch.main, subcommand)):
                with patch.object(sys, "frozen", frozen, create=True), redirect_stdout(io.StringIO()) as out:
                    with self.assertRaises(SystemExit) as exit_status:
                        entry(["--help"])
                self.assertEqual(exit_status.exception.code, 0)
                self.assertIn(expected, out.getvalue().splitlines()[0])
                self.assertIn(subcommand, " ".join(out.getvalue().split()))
        self.open.assert_not_called()

    def test_fixed_https_source_without_request_body_and_exact_provenance(self):
        self.open.return_value = Response(**{"Content-Length": str(len(RAW))})
        data, metadata = fetch.fetch_usgs()
        self.assertTrue(self.open.return_value.closed)
        self.open.assert_called_once()
        request = self.open.call_args.args[0]
        self.assertEqual((request.full_url, request.get_method(), request.data), (URL, "GET", None))
        self.assertGreater(self.open.call_args.kwargs["timeout"], 0)
        redirect, https = self.build.call_args.args
        self.assertIsNone(redirect.redirect_request(request, None, 302, "", {}, "https://example.org"))
        self.assertEqual(https._context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(https._context.check_hostname)
        self.assertEqual(data, RAW)
        self.assertEqual(set(metadata), {"url", "sha256", "fetched_at"})
        self.assertEqual(metadata["url"], URL)
        self.assertEqual(metadata["sha256"], hashlib.sha256(RAW).hexdigest())
        timestamp = datetime.fromisoformat(metadata["fetched_at"].replace("Z", "+00:00"))
        self.assertEqual(timestamp.utcoffset(), timedelta(0))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_cli_saves_exact_snapshot_and_new_sidecar_only_once(self):
        self.run_cli()
        self.assertEqual(self.output.read_bytes(), RAW)
        details = self.sidecar.read_bytes()
        self.assertEqual(json.loads(details)["sha256"], hashlib.sha256(RAW).hexdigest())
        if os.name == "posix":
            for path in (self.output, self.sidecar):
                self.assertEqual(path.stat().st_mode & 0o077, 0)
        self.run_cli(2)
        self.output.unlink()
        self.run_cli(2)
        self.assertEqual(self.sidecar.read_bytes(), details)
        self.sidecar.unlink()
        self.output.write_bytes(b"other")
        self.run_cli(2)
        self.assertEqual(self.output.read_bytes(), b"other")
        self.assertFalse(self.sidecar.exists())
        self.open.assert_called_once()

    def test_invalid_source_options_and_remote_path_do_not_connect(self):
        self.run_cli(2, "--url", "https://example.org/PRIVATE_MARKER")
        self.output = Path(r"\\host\share\PRIVATE_MARKER")
        self.run_cli(2)
        self.open.assert_not_called()

    def test_download_rejects_redirects_wrong_types_lengths_and_timeouts(self):
        for response in (
            Response(status=302), Response(status=206), Response(url=URL + "?redirect"),
            Response(mime="text/html"), Response(**{"Content-Encoding": "gzip"}),
            Response(**{"Content-Length": "invalid"}),
            Response(**{"Content-Length": str(len(RAW) + 1)}),
            Response(**{"Content-Length": str(fetch.MAX_BYTES + 1)}),
        ):
            self.open.return_value = response
            with self.assertRaises(fetch.FetchError):
                fetch.fetch_usgs()
            self.assertTrue(response.closed)
        self.open.return_value = Response()
        with patch.object(fetch, "MAX_BYTES", len(RAW) - 1):
            with self.assertRaises(fetch.FetchError):
                fetch.fetch_usgs()
        self.open.return_value = Response()
        with patch.object(fetch, "monotonic", side_effect=[0, fetch.DOWNLOAD_TIMEOUT + 1]):
            with self.assertRaises(fetch.FetchError):
                fetch.fetch_usgs()

    def test_full_utc_event_times_preserve_fractional_precision(self):
        for fraction in (b"", b".1", b".123", b".123456", b".123456789"):
            with self.subTest(fraction=fraction):
                stamp = b"2024-02-29T23:59:59" + fraction + b"Z"
                raw = RAW.replace(b"2026-06-14T00:00:00.123Z", stamp)
                self.open.return_value = Response(raw)
                self.assertEqual(fetch.fetch_usgs()[0], raw)

    def test_incomplete_or_invalid_event_times_never_published(self):
        for stamp in (
            b"2026-06-12Z", b"2026-06-12T12:34Z", b"2026-06-12 12:34:56Z",
            b"2026-06-12T12:34:56", b"2026-06-12T12:34:56+00:00",
            b"2026-06-12T12:34:56.Z", b"2026-06-12T12:34:56.1xZ",
            b"2026-02-29T12:34:56Z", b"2026-06-12T24:00:00Z",
            b"2026-06-12T12:60:00Z", b"2026-06-12T12:34:60Z",
        ):
            with self.subTest(stamp=stamp):
                self.open.return_value = Response(RAW.replace(b"2026-06-14T00:00:00.123Z", stamp))
                self.run_cli(1)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_invalid_feeds_never_published(self):
        for raw in (
            b"", HEADER, RAW + EVENT, RAW.replace(b"depth", b"other"),
            RAW.replace(b"place", b"id"), RAW.replace(b"ab01", b""), RAW + b"PRIVATE_MARKER\n",
            RAW.replace(b"2026", b"bad"), RAW.replace(b"-150", b"181"), RAW.replace(b"10", b"NaN"),
            RAW.replace(b"2.1", b"inf"), RAW.replace(b"4.7", b"NaN"), RAW + b"\xff",
            HEADER + b'"PRIVATE_MARKER',
        ):
            with self.subTest(raw=raw):
                self.open.return_value = Response(raw)
                self.run_cli(1)
                self.assertEqual(list(self.root.iterdir()), [])

    def test_network_failures_never_expose_details(self):
        for error in (
            HTTPError(URL, 429, "PRIVATE_MARKER", {}, io.BytesIO()),
            URLError("PRIVATE_MARKER"), ssl.SSLError("PRIVATE_MARKER"), TimeoutError("PRIVATE_MARKER"),
        ):
            self.open.side_effect = error
            self.run_cli(1)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_concurrent_creation_preserves_other_file_and_removes_temporary_files(self):
        for path in (self.output, self.sidecar):
            def open_with_race(*args, **kwargs):
                path.write_bytes(b"other")
                return Response()

            self.open.side_effect = open_with_race
            self.run_cli(1)
            self.assertEqual(list(self.root.iterdir()), [path])
            self.assertEqual(path.read_bytes(), b"other")
            path.unlink()
