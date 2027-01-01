"""Verify the USGS snapshot and its labeled pairs from the repository root."""
import argparse
import csv
import hashlib
import io
import json
from collections import Counter
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SNAPSHOT = HERE / "observations.csv"
DIGEST = "f0bfbf64975902f9089637117041fce8bc8ffc12791e7112a7fd5c90cda26e18"
URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.csv"
COUNTS = {"missing": 587, "swapped": 656, "whitespace": 549}


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def verify_pair(record, rows):
    data = record["data"]
    index = data["row"]
    seed = record["seed"]
    check(record["case"] == "inputs/csv", "Unexpected case.")
    check(type(seed) is int and 0 <= seed < 10, "Unexpected seed.")
    check(type(index) is int and 1 <= index <= len(rows), "Unexpected source row.")
    clean, dirty = data["clean"], data["dirty"]
    check(clean == rows[index - 1], "Original values differ from the source record.")
    check(clean.keys() == dirty.keys(), "Unexpected columns.")
    check(all(isinstance(v, str) for v in dirty.values()), "Expected string values.")
    delta = [key for key in clean if clean[key] != dirty[key]]
    stage = record["stage"]
    if stage == "swapped" and len(delta) == 2:
        a, b = delta
        valid = (clean[a], clean[b]) == (dirty[b], dirty[a])
    elif stage == "missing" and len(delta) == 1:
        valid = dirty[delta[0]] == ""
    elif stage == "whitespace" and len(delta) == 1:
        valid = dirty[delta[0]] == " " + clean[delta[0]] + "\t"
    else:
        valid = False
    check(valid, f"Incorrect label or edit at source row {index}, seed {seed}.")
    return index, seed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path, help="Write train.jsonl and test.jsonl to a new folder.")
    opts = parser.parse_args()
    check(Path("messy_data/__main__.py").is_file(), "Run this command from the repository root.")
    raw = SNAPSHOT.read_bytes()
    meta = json.loads(SNAPSHOT.with_suffix(".csv.json").read_bytes())
    check(hashlib.sha256(raw).hexdigest() == meta["sha256"] == DIGEST, "CSV checksum mismatch.")
    check(meta["url"] == URL and meta["fetched_at"] == "2027-01-01T08:41:47Z", "Unexpected source.")
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True))
    ids = {row["id"] for row in rows}
    check(len(rows) == len(ids) == 189 and "" not in ids, "Expected 189 distinct USGS events.")

    # Assign IDs before generation. A fault can change the ID itself.
    test_ids = set(sorted(ids, key=lambda s: hashlib.sha256(s.encode()).digest())[:38])
    unique = {}
    seen = set()
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "pairs.jsonl"
        command = [
            sys.executable, "-B", "-m", "messy_data", "--csv", str(SNAPSHOT),
            "--seed", "0", "--rounds", "10", "--fault-percent", "100",
            "--format", "jsonl", "--output", str(output), "--json",
        ]
        result = json.loads(subprocess.check_output(command))
        check(result["counts"]["affected_rows"] == 1890, "Unexpected CLI count.")
        with output.open(encoding="utf-8") as stream:
            for line in stream:
                record = json.loads(line)
                position = verify_pair(record, rows)
                check(position not in seen, "Repeated source row within one seed.")
                seen.add(position)
                data = record["data"]
                # Ignore field order, output order, row number, seed and fault label.
                key = tuple(tuple(sorted(data[k].items())) for k in ("clean", "dirty"))
                unique.setdefault(key, record)

    check(len(seen) == 1890, "Expected ten variants per event before deduplication.")
    labels = Counter(item["stage"] for item in unique.values())
    check(labels == COUNTS and len(unique) == 1792, f"Unexpected distinct pair counts: {labels}")
    groups = {"train": [], "test": []}
    for record in sorted(unique.values(), key=lambda r: (r["data"]["row"], r["seed"])):
        split = "test" if record["data"]["clean"]["id"] in test_ids else "train"
        groups[split].append(record)

    print(f"{len(rows)} events, {len(seen):,} changes, {len(seen) - len(unique)} repeats.")
    print(f"{len(unique):,} distinct pairs: {labels['swapped']} swapped, "
          f"{labels['missing']} missing, {labels['whitespace']} whitespace.")
    if opts.save:
        check(not opts.save.exists(), "Choose a new folder for --save.")
        opts.save.mkdir()
    for split, records in groups.items():
        events = {r["data"]["clean"]["id"] for r in records}
        print(f"{split}: {len(events)} events, {len(records)} pairs.")
        if opts.save:
            with (opts.save / (split + ".jsonl")).open("x", encoding="utf-8", newline="\n") as f:
                for record in records:
                    print(json.dumps(record, ensure_ascii=False, separators=(",", ":")), file=f)


if __name__ == "__main__":
    main()
