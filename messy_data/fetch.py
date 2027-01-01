"""Fetch the USGS all-earthquakes daily CSV on explicit request."""

import csv
import hashlib
import io
import json
import math
import os
import re
import ssl
import sys
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

USGS_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.csv"
MAX_BYTES = 10 * 1024 * 1024
SOCKET_TIMEOUT = 10
DOWNLOAD_TIMEOUT = 30
REQUIRED_COLUMNS = {"time", "latitude", "longitude", "depth", "mag", "id", "place"}
UTC_TIMESTAMP = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d+)?Z", re.ASCII)


class FetchError(ValueError):
    """A public error message without response data, paths or proxy details."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _download() -> bytes:
    deadline = monotonic() + DOWNLOAD_TIMEOUT
    opener = build_opener(_NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
    request = Request(USGS_URL, headers={"Accept": "text/csv", "User-Agent": "MessyData/1.0"})
    with opener.open(request, timeout=SOCKET_TIMEOUT) as response:
        if response.status != 200 or response.geturl() != USGS_URL:
            raise FetchError("Unexpected USGS response or source.")
        headers = response.headers
        if (headers.get_content_type() != "text/csv"
                or headers.get("Content-Encoding", "identity").lower() != "identity"):
            raise FetchError("Expected an uncompressed USGS CSV.")
        length = headers.get("Content-Length")
        if length is not None:
            if not length.isdecimal() or int(length) > MAX_BYTES:
                raise FetchError("Invalid or excessive USGS response size.")
            length = int(length)
        data = bytearray()
        while True:
            # read1 returns after at most one underlying read, even for a slow feed.
            chunk = response.read1(min(65536, MAX_BYTES + 1 - len(data)))
            if monotonic() > deadline:
                raise FetchError("USGS download timed out.")
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > MAX_BYTES:
                raise FetchError("USGS response exceeds 10 MiB.")
        if length is not None and len(data) != length:
            raise FetchError("Incomplete USGS response.")
        return bytes(data)


def _validate_csv(data: bytes) -> None:
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    fields = next(rows, [])
    names = {field.strip() for field in fields}
    if (not REQUIRED_COLUMNS.issubset(fields) or "" in names or len(names) != len(fields)):
        raise FetchError("Invalid USGS CSV header.")
    seen = set()
    for values in rows:
        row = dict(zip(fields, values, strict=True))
        event_id = row["id"].strip()
        timestamp = UTC_TIMESTAMP.fullmatch(row["time"])
        if not event_id or event_id in seen or not timestamp:
            raise FetchError("Invalid USGS event ID or timestamp.")
        seen.add(event_id)
        # Validate the calendar and clock separately from the optional fraction.
        # Python 3.10 accepts fewer fractional precisions than later versions.
        datetime.fromisoformat(timestamp[1])
        if not (-90 <= float(row["latitude"]) <= 90 and -180 <= float(row["longitude"]) <= 180):
            raise FetchError("Invalid USGS coordinates.")
        # Magnitudes can be unavailable for events awaiting review.
        if not math.isfinite(float(row["depth"])) or (
            row["mag"] and not math.isfinite(float(row["mag"]))
        ):
            raise FetchError("Invalid USGS depth or magnitude.")
    if not seen:
        raise FetchError("USGS returned no events.")


def fetch_usgs() -> tuple[bytes, dict[str, str]]:
    """Return the original, validated bytes plus provenance. Never reads a local input."""
    try:
        data = _download()
        _validate_csv(data)
    except FetchError:
        raise
    except HTTPError as exc:
        exc.close()
        raise FetchError(f"USGS request failed (HTTP {exc.code}).") from None
    except TimeoutError:
        raise FetchError("USGS download timed out.") from None
    except (OSError, HTTPException):
        raise FetchError("Cannot download USGS data. Check the network and TLS settings.") from None
    except (ValueError, csv.Error):
        raise FetchError("Invalid USGS CSV or response.") from None
    return data, {
        "url": USGS_URL,
        "sha256": hashlib.sha256(data).hexdigest(),
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }


def _save(output: Path, sidecar: Path, data: bytes, metadata: dict[str, str]) -> None:
    with (
        NamedTemporaryFile(dir=output.parent) as snapshot,
        NamedTemporaryFile(dir=output.parent) as details,
    ):
        snapshot.write(data)
        details.write((json.dumps(metadata, indent=2) + "\n").encode("utf-8"))
        snapshot.flush()
        details.flush()
        # Publish the snapshot last. Never replace a file created during the download.
        os.link(details.name, sidecar)
        try:
            os.link(snapshot.name, output)
        except OSError:
            if sidecar.samefile(details.name):
                sidecar.unlink()
            raise


def main(argv: list[str] | None = None) -> int:
    from .__main__ import _Parser, _new_output

    parser = _Parser(
        prog="messy-data fetch" if getattr(sys, "frozen", False) else "python -m messy_data.fetch",
        description=__doc__,
        allow_abbrev=False,
    )
    parser.add_argument(
        "--output", type=Path, required=True, metavar="FILE",
        help="Save the CSV to a new local FILE and its URL, UTC time and SHA-256 to FILE.json",
    )
    output = parser.parse_args(argv).output
    sidecar = Path(str(output) + ".json")
    if not _new_output(output) or not _new_output(sidecar):
        parser.exit(2, "Choose new local files for the snapshot and its .json metadata.\n")
    try:
        data, metadata = fetch_usgs()
        _save(output, sidecar, data, metadata)
    except FetchError as exc:
        parser.exit(1, f"{exc}\n")
    except OSError:
        parser.exit(1, "Cannot save USGS files. Choose a writable directory supporting hard links.\n")
    print(f"Saved USGS CSV and .json metadata. SHA-256 {metadata['sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
