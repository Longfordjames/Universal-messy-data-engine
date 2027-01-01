"""Start the local CSV editor with python -m messy_data.app."""

import argparse
import csv
import json
import re
import shutil
import sys
import webbrowser
from collections import Counter
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from tempfile import NamedTemporaryFile, TemporaryDirectory, TemporaryFile
from threading import Lock, Thread
from urllib.parse import parse_qsl

from . import CSV_FAULTS, cases, csv_record, run_case, write_csv_export
from .__main__ import _new_output

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
ASSETS = {
    "/": (WEB / "index.html", "text/html"),
    "/index.html": (WEB / "index.html", "text/html"),
    "/style.css": (WEB / "style.css", "text/css"),
    "/app.js": (WEB / "app.js", "text/javascript"),
    "/logo.svg": (WEB / "logo.svg", "image/svg+xml"),
    "/icons.svg": (WEB / "icons.svg", "image/svg+xml"),
    "/example.csv": (ROOT.parent / "examples" / "orders.csv", "text/csv"),
}
MAX_INPUT = 10 * 1024 * 1024
PREVIEW_ROWS = 100
CASE = "inputs/csv"


class RequestError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _options(query, export):
    try:
        items = parse_qsl(query, keep_blank_values=True, strict_parsing=True, max_num_fields=4)
        params = dict(items)
        expected = {"seed", "percent", "faults"}
        if export:
            expected.add("format")
        if len(items) != len(params) or params.keys() != expected:
            raise ValueError
        if not re.fullmatch(r"-?[0-9]{1,16}", params["seed"]):
            raise ValueError
        seed = int(params["seed"])
        if abs(seed) > 2**53 - 1 or not re.fullmatch(r"[0-9]{1,3}", params["percent"]):
            raise ValueError
        percent = int(params["percent"])
        faults = tuple(params["faults"].split(","))
        if percent > 100 or not set(faults).issubset(CSV_FAULTS) or len(set(faults)) != len(faults):
            raise ValueError
        if export and params["format"] not in ("csv", "jsonl"):
            raise ValueError
        return seed, percent, faults, params.get("format")
    except ValueError:
        raise RequestError(400, "Check the seed, change rate, fault types and export format.") from None


def _bounded(frames, stream, limit):
    # Repeated long column names can amplify even a small CSV into gigabytes of JSON.
    for frame in frames:
        yield frame
        if stream.buffer.tell() > limit:
            raise RequestError(413, "The result is too large. Shorten the column names or split the CSV.")


def _launcher():
    if not getattr(sys, "frozen", False):
        return "python"
    return "windows" if sys.platform == "win32" else "posix"


def _generate(source, stream, seed, percent, faults, fmt):
    counts = Counter()
    operation = cases(
        csv_path=source, counts=counts, fault_percent=percent, faults=faults
    )[CASE]
    with closing(run_case(CASE, operation, seed)) as frames:
        if fmt:
            limited = _bounded(frames, stream, 1024 * 1024 * 1024)
            write_csv_export(stream, limited, seed=seed, format=fmt)
            return
        stream.write('{"launcher":' + json.dumps(_launcher()))
        for i, (stage, data) in enumerate(_bounded(frames, stream, 64 * 1024 * 1024)):
            if i >= PREVIEW_ROWS:
                continue  # Consume the rest to validate the whole file and finish counts.
            if i == 0:
                # JavaScript enumerates integer-like object keys before other names.
                headers = json.dumps(list(data["clean"]), ensure_ascii=False)
                stream.write(',"headers":' + headers + ',"rows":[')
            else:
                stream.write(",")
            stream.write(json.dumps(csv_record(seed, stage, data), ensure_ascii=False))
        stream.write('],"counts":' + json.dumps(counts) + "}")


class AppServer(ThreadingHTTPServer):
    # Wait for in-flight requests to clean up their private files before exiting.
    daemon_threads = False
    allow_reuse_address = False

    def server_bind(self):
        # HTTPServer.server_bind performs a reverse lookup, which can block offline.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    def __init__(self, port=0):
        self.generating = Lock()
        self.fetching = Lock()
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    timeout = 2  # Also bound the wait for idle browser preconnections at shutdown.

    def log_message(self, *args):
        pass  # No request logs, local paths or CSV contents on the console.

    def _headers(self, status, kind, length, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
            "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()

    def _send(self, body, kind, status=200, extra=None):
        self._headers(status, kind, len(body), extra)
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, status=200):
        self._send(json.dumps(obj, ensure_ascii=False).encode(), "application/json", status)

    def send_error(self, code, message=None, explain=None):
        self.close_connection = True
        self._json({"error": "Unsupported request or method."}, code)

    def parse_request(self):
        if not super().parse_request():
            return False
        # Non-browser clients may omit Origin. Browsers must never supply a foreign one.
        if (
            self.headers.get_all("Host") != [f"127.0.0.1:{self.server.server_port}"]
            or self.headers.get_all("Origin", []) not in ([], [self.server.origin])
            or self.headers.get_all("Sec-Fetch-Site", []) not in ([], ["same-origin"], ["none"])
        ):
            self._json({"error": "Only the local editor can access this resource."}, 403)
            return False
        self.connection.settimeout(15)
        return True

    def do_GET(self):
        asset = ASSETS.get(self.path)
        if not asset:
            self._json({"error": "Resource not found."}, 404)
            return
        path, kind = asset
        try:
            body = path.read_bytes()
        except OSError:
            self._json({"error": "Could not load a local resource."}, 500)
            return
        self._send(body, kind)

    def _length(self, csv_input):
        if "Transfer-Encoding" in self.headers or "Content-Encoding" in self.headers:
            raise RequestError(400, "Transfer encoding and compression are not supported.")
        values = self.headers.get_all("Content-Length", [])
        if not values and csv_input:
            raise RequestError(411, "The Content-Length header is required.")
        if len(values) > 1 or (values and not re.fullmatch(r"[0-9]{1,19}", values[0])):
            raise RequestError(400, "Invalid Content-Length header.")
        size = int(values[0]) if values else 0
        if size > MAX_INPUT:
            raise RequestError(413, "CSV files must be 10 MiB or smaller.")
        if not csv_input and size:
            raise RequestError(400, "This operation does not accept a request body.")
        if csv_input:
            kinds = self.headers.get_all("Content-Type", [])
            if len(kinds) != 1 or kinds[0].lower() != "application/octet-stream":
                raise RequestError(415, "Send the raw CSV as application/octet-stream.")
            if not size:
                raise RequestError(400, "The CSV file is empty.")
        return size

    def _csv(self, size, options):
        fmt = options[-1]
        # Close before re-opening on Windows. mkstemp permissions and a private directory
        # keep inputs local even on error. No client-provided filename is used.
        with TemporaryDirectory() as directory:
            with NamedTemporaryFile(dir=directory, delete=False) as source:
                while size:
                    chunk = self.rfile.read(min(size, 65536))
                    if not chunk:
                        raise RequestError(400, "The file transfer was interrupted.")
                    source.write(chunk)
                    size -= len(chunk)
            with TemporaryFile(mode="w+", encoding="utf-8", newline="", dir=directory) as out:
                try:
                    _generate(Path(source.name), out, *options)
                except UnicodeDecodeError:
                    raise RequestError(400, "Save the CSV as UTF-8 and try again.") from None
                except (ValueError, csv.Error):
                    raise RequestError(
                        400, "Give each column a distinct name and include at least one row of data. "
                        "Each row needs the same number of fields as the header."
                    ) from None
                # Never send a partial result if a malformed record is found near EOF.
                out.flush()
                length = out.buffer.tell()
                out.buffer.seek(0)
                kind = {None: "application/json", "jsonl": "application/x-ndjson", "csv": "text/csv"}
                extra = {"Content-Disposition": f'attachment; filename="messy.{fmt}"'} if fmt else {}
                self._headers(200, kind[fmt], length, extra)
                shutil.copyfileobj(out.buffer, self.wfile)

    def _usgs(self):
        from .fetch import fetch_usgs

        try:
            body, info = fetch_usgs()
            extra = {
                "X-Source-URL": info["url"],
                "X-SHA256": info["sha256"],
                "X-Fetched-At": info["fetched_at"],
            }
            if not 0 < len(body) <= MAX_INPUT or not all(
                re.fullmatch(r"[ -~]+", value) for value in extra.values()
            ):
                raise ValueError
        except Exception:
            raise RequestError(
                502, "Could not fetch the USGS snapshot. Check your connection or open a local CSV."
            ) from None
        self._send(body, "text/csv", extra=extra)

    def do_POST(self):
        try:
            if self.headers.get_all("X-Messy-Data") != ["1"]:
                raise RequestError(403, "Missing or invalid editor request header.")
            path, _, query = self.path.partition("?")
            if path not in ("/api/preview", "/api/export", "/api/usgs", "/api/quit"):
                raise RequestError(404, "Operation not found.")
            csv_input = path in ("/api/preview", "/api/export")
            size = self._length(csv_input)
            if not csv_input and query:
                raise RequestError(400, "This operation does not accept query parameters.")
            if path == "/api/quit":
                try:
                    self._json({"ok": True})
                finally:
                    self.server.shutdown()
                return
            lock = self.server.generating if csv_input else self.server.fetching
            if not lock.acquire(timeout=1):
                raise RequestError(409, "Another request is in progress. Try again in a moment.")
            try:
                if csv_input:
                    self._csv(size, _options(query, path == "/api/export"))
                else:
                    self._usgs()
            finally:
                lock.release()
        except RequestError as exc:
            self._json({"error": str(exc)}, exc.code)
        except (ConnectionError, TimeoutError):
            pass
        except OSError:
            self._json({"error": "Check the temporary folder permissions and available disk space."}, 500)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser")
    parser.add_argument("--port", type=int, default=0, help="Loopback port (default: automatic)")
    parser.add_argument("--port-file", type=Path, help="Write the URL to a new local file")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("Port must be between 0 and 65535")
    try:
        with AppServer(args.port) as server:
            url = server.origin + "/"
            if args.port_file:
                if not _new_output(args.port_file):
                    parser.error("Use a new local port file")
                with args.port_file.open("x", encoding="ascii", newline="\n") as output:
                    output.write(url + "\n")
            if sys.stdout is not None:
                print(url, flush=True)
            if not args.no_browser:
                Thread(target=webbrowser.open, args=(url,), daemon=True).start()
            server.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt:
        pass
    except OSError:
        if sys.stderr is not None:
            print("Could not open the local port or create the URL file.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
