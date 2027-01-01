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
from decimal import Decimal, InvalidOperation
from itertools import dropwhile, islice
from pathlib import Path
from random import Random

EPSS_CHUNK = 100
CSV_FAULTS = ("whitespace", "missing", "swapped")


def _require(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


def csv_faults(faults: tuple[str, ...]) -> tuple[str, ...]:
    """Validate a selection and keep the original choice order for seeded replay."""
    if not isinstance(faults, (list, tuple)) or not faults:
        raise ValueError("Select one or more CSV faults")
    selected = tuple(fault for fault in CSV_FAULTS if fault in faults)
    _require(len(selected) == len(faults), "Unknown or duplicate CSV fault")
    return selected


def _damage_row(row: dict[str, str], rng: Random, faults: tuple[str, ...]) -> str:
    """Choose only faults that change the row, even for sparse or single-column data."""
    filled = [key for key, value in row.items() if value]
    key = rng.choice(filled or list(row))
    if "swapped" in faults:
        original = row[key]
        different = [other for other, value in row.items() if value != original]
        if not different:
            faults = tuple(name for name in faults if name != "swapped")
    if not filled:
        faults = tuple(name for name in faults if name != "missing")
    fault = rng.choice(faults)
    if fault == "swapped":
        other = rng.choice(different)
        row[key], row[other] = row[other], row[key]
    elif fault == "missing":
        row[key] = ""
    else:
        row[key] = f" {row[key]}\t"
    return fault


def _eligible(values: list[str], faults: tuple[str, ...]) -> bool:
    # Without whitespace, a nonempty cell allows missing. Swapping also
    # requires two distinct values (one of which may be an empty string).
    if "missing" in faults:
        return any(values)
    return values.count(values[0]) != len(values)


def mix_csv(
    rng: Random,
    *,
    source: Path,
    counts: Counter[str],
    fault_percent: int,
    faults: tuple[str, ...] = CSV_FAULTS,
):
    """Pair each dirty row with its source. Record numbers exclude the header."""
    with source.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        fields = next(reader, [])
        names = {field.strip() for field in fields}
        _require(bool(fields) and "" not in names and len(names) == len(fields), "Invalid CSV header")
        rows = enumerate(reader, 1)
        total = 0
        # Full batches contribute exactly fault_percent rows. Only the tail needs rounding.
        while batch := list(islice(rows, 100)):
            _require(all(len(row) == len(fields) for _, row in batch), "Inconsistent CSV width")
            total += len(batch)
            affected = (len(batch) * fault_percent + 50) // 100
            eligible = None
            if affected and "whitespace" not in faults:
                eligible = {n for n, row in batch if _eligible(row, faults)}
                if len(eligible) < affected:
                    counts["csv_skipped"] += affected - len(eligible)
                    affected = len(eligible)
            positions = set()
            if affected:
                rng.shuffle(batch)
                if eligible is None:
                    candidates = range(len(batch))
                else:
                    candidates = [i for i, (n, _) in enumerate(batch) if n in eligible]
                positions = set(rng.sample(candidates, affected))
            for pos, (number, values) in enumerate(batch):
                clean = dict(zip(fields, values))
                dirty = clean.copy()
                stage = _damage_row(dirty, rng, faults) if pos in positions else "clean"
                counts["csv_rows"] += 1
                counts["affected_rows"] += stage != "clean"
                counts[f"csv_{stage}"] += 1
                yield stage, {"row": number, "dirty": dirty, "clean": clean}
        _require(total > 0, "No CSV records found")


def _probability(raw: object) -> float:
    # Validate before float conversion can round an out-of-range score to 0 or 1.
    try:
        exact = Decimal(str(raw))
    except InvalidOperation:
        raise ValueError("Invalid EPSS probability") from None
    _require(exact.is_finite() and 0 <= exact <= 1, "Expected an EPSS probability")
    score = float(exact)
    _require(Decimal(str(score)) == exact, "Lossy EPSS probability")
    return score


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
                yield key, _probability(score)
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
                yield row["cve"], _probability(row["epss"])


def _score_pages(source: Path | None, rng: Random) -> Iterator[dict[str, float]]:
    seen: set[str] = set()
    with closing(_scores(source, rng)) as rows:
        while page := list(islice(rows, EPSS_CHUNK)):
            clean = {key.strip().upper(): score for key, score in page}
            _require(
                len(page) == len(clean)
                and seen.isdisjoint(clean)
                and all(re.fullmatch("CVE-[0-9]{4}-[0-9]{4,}", key) for key in clean),
                "Expected a clean EPSS snapshot with distinct IDs",
            )
            seen.update(clean)
            yield clean
    _require(seen, "No EPSS records found")


def _checked_pages(
    source: Path | None, reference: Path | None, rng: Random, counts: Counter[str]
) -> Iterator[dict[str, float]]:
    if reference is None:
        yield from _score_pages(source, rng)
        return

    # With a reference, release only the exact pages that passed the full comparison.
    pages = list(_score_pages(source, rng))
    remaining = {key: score for page in pages for key, score in page.items()}
    differences = Counter(changed_scores=0, unexpected_ids=0, missing_ids=0)
    for page in _score_pages(reference, rng):
        for key, trusted in page.items():
            score = remaining.pop(key, None)
            if score is None:
                differences["missing_ids"] += 1
            elif score != trusted:
                differences["changed_scores"] += 1
    differences["unexpected_ids"] = len(remaining)
    counts.update(differences)
    _require(not differences.total(), "Snapshot differs from reference")
    yield from pages


def mix_scores(
    rng: Random,
    *,
    source: Path | None,
    counts: Counter[str],
    fault_percent: int,
    reference: Path | None = None,
):
    """Produce a damaged page and a clean retry for each batch of scores."""
    with closing(_checked_pages(source, reference, rng, counts)) as pages:
        for clean in pages:
            keys = list(clean)
            dirty: list[dict[str, object]] = [
                {"cve": f" {key.lower()}\t", "epss": score} for key, score in clean.items()
            ]
            # Sample distinct source IDs to keep the rate independent of edit attempts.
            affected = (len(keys) * fault_percent + 50) // 100
            for i, pos in enumerate(rng.sample(range(len(keys)), affected)):
                key, row = keys[pos], dirty[pos]
                previous = clean[key]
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
                retained_scores=len(clean) - affected,
                retry_scores=len(clean),
            )
            yield "mixed", {"data": dirty}
            yield "retry", {"data": restored}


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
    working = raw.decode("utf-16").encode() if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else raw
    control = json.loads(
        working.decode("utf-8-sig"), object_pairs_hook=_unique, parse_constant=_invalid_number
    )
    _require(isinstance(control, dict), "Expected a JSON object")
    key = "test"
    while key in control:
        key += "_"
    suffix = b'"' + key.encode() + rb'":{"name":"a","nam\u0065":"b"}}'
    if control:
        suffix = b"," + suffix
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
