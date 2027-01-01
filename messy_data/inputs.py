"""Read local controls without modifying them. All mutations operate on copies."""

from __future__ import annotations

import csv
import gzip
import json
import re
import sqlite3
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from itertools import dropwhile, islice
from pathlib import Path
from random import Random

EPSS_CHUNK = 100


def _require(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _scores(source: Path | None, rng: Random) -> Iterator[tuple[str, float]]:
    if source is None:
        for i in range(2 * EPSS_CHUNK + 1):
            yield f"CVE-2099-{i:04d}", rng.random()
    elif source.suffix.lower() in {".sqlite", ".sqlite3", ".db"}:
        # Only accept a static snapshot. Immutable mode never creates journals next to the input.
        source = source.resolve()
        for suffix in ("-wal", "-journal"):
            sidecar = source.with_name(source.name + suffix)
            _require(
                not sidecar.exists() or not sidecar.stat().st_size,
                "Use a closed, checkpointed snapshot",
            )
        uri = source.as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            for key, score in db.execute("SELECT id, probability FROM epss ORDER BY id"):
                yield key, float(score)
    else:
        reader = gzip.open if source.suffix.lower() == ".gz" else open
        with reader(source, "rt", encoding="utf-8-sig", newline="") as stream:
            # FIRST puts release notes before the header. Later lines may belong to quoted fields.
            rows = csv.DictReader(dropwhile(lambda line: line.startswith("#"), stream), strict=True)
            names = [name.strip().lower() for name in rows.fieldnames or ()]
            _require(
                len(names) == len(set(names)) and {"cve", "epss"} <= set(names), "Invalid EPSS header"
            )
            rows.fieldnames = names
            for row in rows:
                _require(None not in row and None not in row.values(), "Inconsistent EPSS column count")
                yield row["cve"], float(row["epss"])


def _score_pages(source: Path | None, rng: Random) -> Iterator[dict[str, float]]:
    seen: set[str] = set()
    with closing(_scores(source, rng)) as rows:
        while page := list(islice(rows, EPSS_CHUNK)):
            clean = {key.strip().upper(): score for key, score in page}
            _require(
                len(page) == len(clean)
                and seen.isdisjoint(clean)
                and all(
                    (
                        re.fullmatch("CVE-[0-9]{4}-[0-9]{4,}", key) and 0 <= score <= 1
                        for key, score in clean.items()
                    )
                ),
                "Expected a clean EPSS snapshot with distinct IDs",
            )
            seen.update(clean)
            yield clean
    _require(seen, "No EPSS records found")


def mix_scores(
    rng: Random,
    *,
    source: Path | None,
    counts: Counter[str],
    fault_percent: int,
    reference: Path | None = None,
):
    """Produce a damaged page and a clean retry for each batch of scores."""
    trusted: dict[str, float] = {}
    if reference is not None:
        with closing(_score_pages(reference, rng)) as pages:
            for page in pages:
                trusted.update(page)
    differences: Counter[str] = Counter(changed_scores=0, unexpected_ids=0)
    with closing(_score_pages(source, rng)) as pages:
        for clean in pages:
            # Match the original control, before any deliberate faults. Neither order nor casing matters.
            if reference is not None:
                for key, score in clean.items():
                    original = trusted.pop(key, None)
                    if original is None:
                        differences["unexpected_ids"] += 1
                    elif original != score:
                        differences["changed_scores"] += 1
            expected = clean.copy()
            keys = list(clean)
            dirty: list[dict[str, object]] = [
                {"cve": f" {key.lower()}\t", "epss": score} for key, score in clean.items()
            ]
            # Sample distinct source rows so the requested rate describes affected IDs, not edit attempts.
            affected = (len(keys) * fault_percent + 50) // 100
            for i, pos in enumerate(rng.sample(range(len(keys)), affected)):
                key, row = keys[pos], dirty[pos]
                previous = expected.pop(key)
                if i % 4 == 0:
                    dirty.append({"cve": key, "epss": 0.0 if previous else 1.0})
                elif i % 4 == 1:
                    row["epss"] = rng.choice([None, "NaN", -0.1, 12, "unknown"])
                elif i % 4 == 2:
                    del row["cve"]
                else:
                    row["cve"], row["epss"] = row["epss"], row["cve"]
            if affected:
                dirty.append(rng.choice(dirty).copy())
            rng.shuffle(dirty)
            restored = [{"cve": key, "epss": score} for key, score in clean.items()]
            counts.update(
                score_batches=1,
                source_scores=len(clean),
                affected_scores=affected,
                mixed_rows=len(dirty),
                retained_scores=len(expected),
                retry_scores=len(clean),
            )
            yield "mixed", {"data": dirty}
            yield "retry", {"data": restored}
    if reference is not None:
        differences["missing_ids"] = len(trusted)
        counts.update(differences)
        _require(not differences.total(), "Snapshot differs from reference")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "Repeated key")
        result[key] = value
    return result


def _invalid_number(_value):
    raise ValueError("Invalid JSON number")


def mutate_document(raw: bytes, rng: Random):
    """Yield damaged copies of a JSON object. The caller keeps the original."""
    control = json.loads(raw, object_pairs_hook=_unique, parse_constant=_invalid_number)
    _require(isinstance(control, dict), "Expected a JSON object")
    suffix = rb'"test":{"name":"a","nam\u0065":"b"}}'
    if control:
        suffix = b"," + suffix
    working = raw.decode("utf-16").encode() if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else raw
    trimmed = working.rstrip()
    _require(trimmed.endswith(b"}"), "Expected UTF-8 or UTF-16 with BOM")
    cut = rng.randrange(1, len(trimmed))
    faults = [
        ("truncated", lambda: trimmed[:cut]),
        ("encoding", lambda: trimmed[:cut] + b"\xff" + trimmed[cut:]),
        ("duplicate", lambda: trimmed[:-1] + suffix),
    ]
    rng.shuffle(faults)
    for label, damage in faults:
        yield label, damage()


def mix_document(rng: Random, *, source: Path | None, counts: Counter[str]):
    if source is None:
        components = [{"type": "library", "name": f"part-{i}", "version": str(i)} for i in range(13)]
        rng.shuffle(components)
        raw = json.dumps(
            {"bomFormat": "CycloneDX", "specVersion": "1.6", "components": components}
        ).encode()
    else:
        limit = 512 * 1024 * 1024
        with source.open("rb") as stream:
            raw = stream.read(limit + 1)
        _require(len(raw) <= limit, "Input too large")
    for label, data in mutate_document(raw, rng):
        counts.update(damaged_documents=1)
        yield label, data
    yield "retry", raw


def check_unique_items(rng: Random, *, draft: str, counts: Counter[str]):
    """Generate synthetic uniqueness examples without vendored test vectors."""
    examples = [
        [1, True, "1", None],
        [{"a": 1, "b": 2}, {"b": 2, "a": 1}],
        [[1], [True], [1], [True]],
        [[], {}, False, 0],
    ]
    for original in examples:
        repeated = original.copy()
        repeated.insert(rng.randrange(len(repeated) + 1), rng.choice(original))
        mixed = original + rng.choice(examples)
        rng.shuffle(mixed)
        counts.update(injected_duplicates=1, mixed_arrays=1)
        for label, items in (("control", original), ("duplicate", repeated), ("mixed", mixed)):
            yield label, {"draft": draft, "schema": {"uniqueItems": True}, "data": items}


def check_cyclonedx(rng: Random):
    for version in ("1.6", "1.7"):
        base = {"bomFormat": "CycloneDX", "specVersion": version}
        for algorithm in ("RS256", "https://example.org/signature", "unknown"):
            yield (
                "invalid" if algorithm == "unknown" else "control",
                dict(base, signature={"algorithm": algorithm, "value": "AA"}),
            )
        day = f"2026-10-{rng.randrange(1, 31):02}"
        yield "control", dict(base, metadata={"timestamp": day + "T12:00:00Z"})
        yield "invalid", dict(base, metadata={"timestamp": day})
        if version == "1.7":
            for family in ("HQC", "not-in-the-list"):
                properties = {"primitive": "kem", "algorithmFamily": family}
                asset = {
                    "type": "cryptographic-asset",
                    "name": "Example",
                    "cryptoProperties": {"assetType": "algorithm", "algorithmProperties": properties},
                }
                yield "control" if family == "HQC" else "invalid", dict(base, components=[asset])
