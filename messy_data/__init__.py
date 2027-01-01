"""Offline fault generator. Iterate over generate("inputs/sbom", seed=42) for (stage, payload) pairs."""

import csv
import json
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from copy import deepcopy
from functools import partial
from pathlib import Path
from random import Random
from typing import TextIO

from . import feeds, inputs, inventories
from .inputs import CSV_FAULTS as CSV_FAULTS, mutate_document as mutate_document

Case = Callable[[Random], Iterator[tuple[str, object]]]
DEFAULT_SEED = 82371


def cases(
    *,
    epss: Path | None = None,
    reference_epss: Path | None = None,
    sbom: Path | None = None,
    csv_path: Path | None = None,
    counts: Counter[str] | None = None,
    fault_percent: int = 5,
    faults: tuple[str, ...] = CSV_FAULTS,
) -> dict[str, Case]:
    if not 0 <= fault_percent <= 100:
        raise ValueError("Invalid percentage")
    if reference_epss is not None and epss is None:
        raise ValueError("Reference requires an input")
    if counts is None:
        counts = Counter()
    groups = {
        "imports": inventories.cases(),
        "feeds": feeds.cases(),
        "recovery": feeds.recovery(),
        "standards": {
            "draft7": partial(inputs.check_unique_items, draft="draft7", counts=counts),
            "draft2020-12": partial(inputs.check_unique_items, draft="draft2020-12", counts=counts),
            "cyclonedx": inputs.check_cyclonedx,
        },
        "inputs": {
            "epss": partial(
                inputs.mix_scores,
                source=epss,
                reference=reference_epss,
                counts=counts,
                fault_percent=fault_percent,
            ),
            "sbom": partial(inputs.mix_document, source=sbom, counts=counts),
        },
    }
    if csv_path is not None:
        groups["inputs"]["csv"] = partial(
            inputs.mix_csv, source=csv_path, counts=counts, fault_percent=fault_percent,
            faults=inputs.csv_faults(faults),
        )
    return {
        f"{group}/{name}": check for group, checks in groups.items() for name, check in checks.items()
    }


def run_case(name: str, operation: Case, seed: int) -> Iterator[tuple[str, object]]:
    """The seed for one case is independent of execution order."""
    frames = operation(Random(f"{name}/{seed}"))
    # Synthetic responses reuse nested objects. Consumers may edit each frame in place.
    if name.startswith(("feeds/", "recovery/", "standards/")):
        return ((stage, deepcopy(value)) for stage, value in frames)
    return frames


def generate(
    name: str, seed: int = DEFAULT_SEED, *, fault_percent: int = 5
) -> Iterator[tuple[str, object]]:
    """Yield synthetic samples. Byte payloads preserve malformed encodings exactly."""
    return run_case(name, cases(fault_percent=fault_percent)[name], seed)


def csv_record(seed: int, stage: str, pair: dict) -> dict:
    """Build one preview or JSONL record from an inputs/csv frame."""
    return {"case": "inputs/csv", "seed": seed, "stage": stage, "data": pair}


def write_csv_export(
    stream: TextIO,
    frames: Iterable[tuple[str, dict]],
    *,
    seed: int,
    format: str = "jsonl",
    write_header: bool = True,
) -> int:
    """Stream one CSV case to a UTF-8 text stream opened with newline="". Return row count."""
    count = 0
    if format == "csv":
        writer = csv.writer(stream)
        for count, (_, pair) in enumerate(frames, 1):
            dirty = pair["dirty"]
            if write_header and count == 1:
                writer.writerow(dirty.keys())
            writer.writerow(dirty.values())
    elif format == "jsonl":
        encode = json.JSONEncoder(allow_nan=False, ensure_ascii=False).encode
        for count, (stage, pair) in enumerate(frames, 1):
            stream.write(encode(csv_record(seed, stage, pair)) + "\n")
    else:
        raise ValueError("Unknown CSV export format")
    return count
