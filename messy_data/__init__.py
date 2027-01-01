"""Offline fault generator. Iterate over generate("inputs/sbom", seed=42) for (stage, payload) pairs."""

from collections import Counter
from collections.abc import Callable, Iterator
from copy import deepcopy
from functools import partial
from pathlib import Path
from random import Random

from . import feeds, inputs, inventories
from .inputs import mutate_document as mutate_document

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
            inputs.mix_csv, source=csv_path, counts=counts, fault_percent=fault_percent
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
