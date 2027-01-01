"""Generate repeatable data faults offline. Use --list to discover cases."""

import argparse
import base64
import json
import sys
from collections import Counter
from pathlib import Path, PureWindowsPath

from . import DEFAULT_SEED, cases, run_case


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's standard messages may include raw argument values.
        self.exit(2, "Invalid options or local input. Use --help for usage.\n")


def _emit(name, seed, stage, value):
    record = {"case": name, "seed": seed, "stage": stage}
    if isinstance(value, bytes):
        record["base64"] = base64.b64encode(value).decode("ascii")
    else:
        record["data"] = value
    print(json.dumps(record, allow_nan=False))


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="First deterministic seed")
    parser.add_argument("--rounds", type=int, default=1, help="Number of consecutive seeds")
    parser.add_argument("--case", help="One group or group/name from --list")
    parser.add_argument("--list", action="store_true", help="List stable replay names")
    parser.add_argument("--json", action="store_true", help="Write a summary to stdout")
    parser.add_argument("--epss", type=Path, help="Read an EPSS CSV, .csv.gz or SQLite snapshot")
    parser.add_argument(
        "--reference-epss", type=Path, help="Compare --epss with a trusted same-release snapshot"
    )
    parser.add_argument(
        "--fault-percent", type=int, default=5, help="EPSS IDs to damage per page (0 to 100)"
    )
    parser.add_argument("--sbom", type=Path, help="Read one known-good supplier JSON file")
    parser.add_argument(
        "--emit",
        action="store_true",
        help="Print synthetic samples as JSON Lines. Binary data uses base64. Disabled for local inputs.",
    )
    args = parser.parse_args(argv)
    if args.emit and any((args.json, args.list, args.epss, args.sbom, args.reference_epss)):
        parser.error("Synthetic samples only")
    if args.reference_epss and not args.epss:
        parser.error("Missing primary input")

    if args.rounds < 1:
        parser.error("--rounds must be positive")
    if not 0 <= args.fault_percent <= 100:
        parser.error("--fault-percent must be between 0 and 100")
    counts: Counter[str] = Counter()
    selected = cases(
        epss=args.epss,
        reference_epss=args.reference_epss,
        sbom=args.sbom,
        counts=counts,
        fault_percent=args.fault_percent,
    )
    if args.case is not None:
        selected = {
            k: v for k, v in selected.items() if k == args.case or k.startswith(args.case + "/")
        }
    if not selected:
        parser.error("Unknown case. Use --list to see the available names.")
    if args.list:
        print("\n".join(selected))
        return 0
    try:
        for kind in ("epss", "sbom", "reference_epss"):
            path = getattr(args, kind)
            if path is None:
                continue
            case = "epss" if kind == "reference_epss" else kind
            if (
                f"inputs/{case}" not in selected
                or PureWindowsPath(path).drive.startswith("\\\\")
                or not path.is_file()
            ):
                parser.error("Invalid local file")
        if args.reference_epss and args.reference_epss.samefile(args.epss):
            parser.error("Identical files")
    except (ValueError, OSError):
        parser.error("Cannot open file")
    failures = []
    samples = 0
    for seed in range(args.seed, args.seed + args.rounds):
        for name, operation in selected.items():
            try:
                for stage, payload in run_case(name, operation, seed):
                    if args.emit:
                        _emit(name, seed, stage, payload)
                    samples += 1
            except BrokenPipeError:
                return 1
            except Exception as exc:
                failures.append({"case": name, "seed": seed, "reason": type(exc).__name__})
    total = len(selected) * args.rounds
    if args.json:
        print(
            json.dumps(
                {
                    "seed": args.seed,
                    "rounds": args.rounds,
                    "fault_percent": args.fault_percent,
                    "total": total,
                    "generated": total - len(failures),
                    "samples": samples,
                    "counts": counts,
                    "failures": failures,
                }
            )
        )
    elif not args.emit:
        print(
            f"{samples} samples generated ({total - len(failures)}/{total} runs). Use --emit for synthetic output."
        )
        if counts:
            print("  ".join(f"{key}={value}" for key, value in counts.items()))
    if not args.json:
        for failure in failures:
            print(
                f"{failure['reason']}  |  --case {failure['case']} --seed {failure['seed']}",
                file=sys.stderr,
            )
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
