"""Verify the archive, then test both programs in a fresh temporary folder."""

import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import time
from contextlib import contextmanager, suppress
from datetime import datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory

from build import ASSETS, CLI, EXAMPLE, GUI, WEB, archive_name, digest, native_target, verify_mac

FAULTS = "whitespace,missing,swapped"
USGS = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.csv"


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def unpack(dist, temp):
    target = native_target()
    archive = dist / archive_name(target)
    sha = digest(archive)
    check((dist / (archive.name + ".sha256")).read_text("ascii").strip() == f"{sha}  {archive.name}",
          "Archive SHA-256 mismatch")
    print(f"{archive.name} SHA-256 {sha}", flush=True)
    if target == "macos-arm64":
        subprocess.run(["ditto", "-x", "-k", archive, temp], check=True)
    elif target == "linux-x64":
        shutil.unpack_archive(archive, temp, filter="data")
    else:
        shutil.unpack_archive(archive, temp)
    folder = temp / f"{GUI}-{target}"
    example = folder / "examples" / EXAMPLE.name
    check(example.read_bytes() == EXAMPLE.read_bytes(), "The packaged orders.csv differs from the source.")
    for name in ("README.txt", "licenses/Python.txt", "licenses/PyInstaller.txt",
                 "licenses/certifi.txt", "licenses/NOTICE.txt"):
        check((folder / name).stat().st_size > 0, f"Empty packaged file {name}")

    exe = ".exe" if target == "windows-x64" else ""
    app, cli = folder / (GUI + exe), folder / (CLI + exe)
    if target == "macos-arm64":
        bundle = app.with_suffix(".app")
        verify_mac(bundle, cli)
        app = bundle / "Contents/MacOS" / GUI
    else:
        for path in (app, cli):
            with path.open("rb") as binary:
                if exe:
                    binary.seek(60)
                    binary.seek(int.from_bytes(binary.read(4), "little"))
                    header = binary.read(94)
                    check(header[:6] == b"PE\0\0\x64\x86", "Expected an x64 PE")
                    check(header[92:94] == (b"\x02\0" if path == app else b"\x03\0"),
                          "Wrong Windows GUI/console subsystem")
                else:
                    header = binary.read(20)
                    check(header[:6] == b"\x7fELF\x02\x01" and header[18:] == b"\x3e\0",
                          "Expected an x86-64 ELF")
            print(f"{path.name} verified {target}", flush=True)
    return app, cli, example


def request(port, path, body=None):
    headers = {}
    if body is not None:
        headers = {"X-Messy-Data": "1", "Content-Type": "application/octet-stream"}
    connection = HTTPConnection("127.0.0.1", port, timeout=45)
    try:
        connection.request("GET" if body is None else "POST", path, body, headers)
        response = connection.getresponse()
        data = response.read()
        if response.status != 200:
            raise RuntimeError(f"{path} HTTP {response.status}: {data[:300].decode('utf-8', 'replace')}")
        return data, response.headers
    finally:
        connection.close()


def read_port(process, path):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        check(process.poll() is None, f"GUI exited during startup ({process.returncode})")
        if path.exists():
            match = re.fullmatch(r"http://127\.0\.0\.1:([1-9]\d{0,4})/\n?", path.read_text("ascii"))
            if match:
                return int(match[1])
        time.sleep(0.1)
    raise TimeoutError("The app did not write a valid local URL within 60 seconds.")


@contextmanager
def running_app(app, temp, *, quit_in_browser):
    path = temp / "port file.txt"
    process = subprocess.Popen([app, "--no-browser", "--port", "0", "--port-file", path], cwd=temp)
    try:
        port = read_port(process, path)
        print(f"Started {app.name} PID {process.pid} on 127.0.0.1:{port}", flush=True)
        try:
            yield port
        except Exception:
            # A one-file bootloader owns a child server. Give both time to exit.
            with suppress(OSError, HTTPException, RuntimeError, subprocess.TimeoutExpired):
                request(port, "/api/quit", b"")
                process.wait(timeout=15)
            raise
        if not quit_in_browser:
            request(port, "/api/quit", b"")
        check(process.wait(timeout=15) == 0, "GUI failed to exit cleanly")
        print("POST /api/quit succeeded. GUI exited with status 0.", flush=True)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=15)


def csv_rows(body):
    return list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"), newline=""), strict=True))


def offline(port, cli, example, temp):
    for name in ASSETS:
        data, _ = request(port, "/" if name == "index.html" else "/" + name)
        check(data == (WEB / name).read_bytes(), f"The packaged {name} differs from the source.")
    raw, _ = request(port, "/example.csv")
    check(raw == example.read_bytes(), "GUI demo differs from orders.csv")
    query = f"seed=42&percent=50&faults={FAULTS}"
    preview = json.loads(request(port, "/api/preview?" + query, raw)[0])
    counts = preview["counts"]
    expected = {"csv_rows": 10, "affected_rows": 5, "csv_clean": 5, "csv_whitespace": 2,
                "csv_missing": 2, "csv_swapped": 1}
    check(expected.items() <= counts.items(), f"Unexpected counts: {counts}")
    rows = preview["rows"]
    check(len(rows) == 10 and sum(r["data"]["dirty"] != r["data"]["clean"] for r in rows) == 5,
          "Expected 10 records including 5 changes")
    print(f"Checked the packaged files and demo. Preview counts {counts}", flush=True)
    for fmt in ("csv", "jsonl"):
        data, _ = request(port, f"/api/export?{query}&format={fmt}", raw)
        if fmt == "csv":
            check(csv_rows(data) == [r["data"]["dirty"] for r in rows],
                  "The CSV differs from the generated values in the preview.")
        else:
            check([json.loads(line) for line in data.splitlines()] == rows,
                  "The JSONL records differ from the preview.")
        output = temp / f"result.{fmt}"
        summary = subprocess.check_output(
            [cli, "--csv", example, "--seed", "42", "--fault-percent", "50", "--faults", FAULTS,
             "--format", fmt, "--output", output, "--json"], cwd=temp, timeout=60,
        )
        check(json.loads(summary)["counts"] == counts, "CLI statistics differ from preview")
        check(output.read_bytes() == data, f"CLI and GUI {fmt} exports differ")
        print(f"GUI and CLI {fmt} match byte for byte. SHA-256 {digest(output)}", flush=True)
    subprocess.run([cli, "fetch", "--help"], check=True, cwd=temp, timeout=60,
                   stdout=subprocess.DEVNULL)


def snapshot(source, body, url, sha, fetched):
    check(url == USGS and sha == hashlib.sha256(body).hexdigest(), "Incorrect USGS URL or digest")
    check(datetime.fromisoformat(fetched.replace("Z", "+00:00")).tzinfo, "Missing time zone")
    rows = csv_rows(body)
    check(rows and {"time", "latitude", "longitude", "id"} <= rows[0].keys(), "Invalid USGS CSV")
    print(f"{source} {url} {fetched} {len(rows)} rows {len(body)} bytes SHA-256 {sha}", flush=True)


def live(port, cli, temp):
    # Keep both diagnostics even if one of the two independent downloads fails.
    try:
        data, headers = request(port, "/api/usgs", b"")
        check(headers.get_content_type() == "text/csv", "Expected text/csv")
        snapshot("GUI", data, headers["X-Source-URL"], headers["X-SHA256"], headers["X-Fetched-At"])
    finally:
        output = temp / "observations.csv"
        subprocess.run([cli, "fetch", "--output", output], cwd=temp, check=True, timeout=65,
                       env=dict(os.environ, MESSY_DATA_TLS_DIAGNOSTICS="1"))
        info = json.loads((temp / "observations.csv.json").read_bytes())
        snapshot("CLI", output.read_bytes(), info["url"], info["sha256"], info["fetched_at"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--browser", type=Path, metavar="EVIDENCE_DIR")
    mode.add_argument("--usgs-only", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="MessyData test ") as directory:
        temp = Path(directory)
        app, cli, example = unpack(args.dist.resolve(), temp)
        with running_app(app, temp, quit_in_browser=bool(args.browser)) as port:
            if args.usgs_only:
                live(port, cli, temp)
            elif args.browser:
                from browser_test import interact

                interact(f"http://127.0.0.1:{port}/", args.browser, cli, example)
            else:
                offline(port, cli, example, temp)
