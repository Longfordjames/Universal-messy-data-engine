"""Generate repeatable data faults offline. Use --list to discover cases."""

import argparse
import base64
import json
import os
import sys
from collections import Counter
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

from . import DEFAULT_SEED, cases, run_case


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's standard messages may include raw argument values.
        self.exit(2, "Invalid options or local input. Use --help for usage.\n")


def _emit(stream, name, seed, stage, value, *, ascii_only):
    record = {"case": name, "seed": seed, "stage": stage}
    if isinstance(value, bytes):
        record["base64"] = base64.b64encode(value).decode("ascii")
    else:
        record["data"] = value
    print(json.dumps(record, allow_nan=False, ensure_ascii=ascii_only), file=stream)


def _run(args, selected, stream):
    samples = 0
    failures = []
    for seed in range(args.seed, args.seed + args.rounds):
        for name, operation in selected.items():
            try:
                for stage, payload in run_case(name, operation, seed):
                    if stream is not None:
                        _emit(stream, name, seed, stage, payload, ascii_only=args.emit)
                    samples += 1
            except BrokenPipeError:
                raise
            except Exception as exc:
                failures.append({"case": name, "seed": seed, "reason": type(exc).__name__})
    return samples, failures


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(prog="python -m messy_data", description=__doc__, allow_abbrev=False)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="First deterministic seed")
    parser.add_argument("--rounds", type=int, default=1, help="Number of consecutive seeds")
    parser.add_argument("--case", help="One group or group/name from --list")
    parser.add_argument("--list", action="store_true", help="List stable replay names")
    parser.add_argument("--json", action="store_true", help="Write a summary to stdout")
    parser.add_argument(
        "--csv", type=Path, help="Read a UTF-8 CSV with a header and pair dirty rows with originals"
    )
    parser.add_argument("--epss", type=Path, help="Read an EPSS CSV, .csv.gz or SQLite snapshot")
    parser.add_argument(
        "--reference-epss", type=Path, help="Compare --epss with a trusted same-release snapshot"
    )
    parser.add_argument(
        "--fault-percent",
        type=int,
        default=5,
        help="Percent of CSV rows or EPSS IDs to damage (0 to 100, default 5)",
    )
    parser.add_argument("--sbom", type=Path, help="Read one known-good supplier JSON file")
    parser.add_argument(
        "--output",
        type=Path,
        metavar="FILE",
        help="Save one local input's samples, including original data, to a NEW JSONL file",
    )
    parser.add_argument(
        "--emit",
        action="store_true",
        help="Print synthetic samples as JSON Lines. Binary data uses base64.",
    )
    args = parser.parse_args(argv)
    local = [kind for kind in ("csv", "epss", "sbom") if getattr(args, kind) is not None]
    if args.emit and (local or args.output):
        parser.exit(2, "--emit is synthetic only. Use --output FILE for a local input.\n")
    if args.emit and (args.json or args.list):
        parser.error("Conflicting output modes")
    if args.reference_epss and not args.epss:
        parser.error("Missing primary input")
    if args.output and args.list:
        parser.error("Cannot save a listing")
    if args.csv or args.output:
        if len(local) != 1 or args.case not in (None, "inputs", f"inputs/{local[0]}"):
            parser.exit(2, "Use exactly one matching local input with --csv or --output.\n")
        args.case = f"inputs/{local[0]}"

    if args.rounds < 1:
        parser.error("--rounds must be positive")
    if not 0 <= args.fault_percent <= 100:
        parser.error("--fault-percent must be between 0 and 100")
    counts: Counter[str] = Counter()
    selected = cases(
        csv_path=args.csv,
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
        for kind in ("csv", "epss", "sbom", "reference_epss"):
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
        if args.output and (
            PureWindowsPath(args.output).drive.startswith("\\\\") or os.path.lexists(args.output)
        ):
            parser.exit(2, "Choose a new local output file. Existing files are never replaced.\n")
    except (ValueError, OSError):
        parser.error("Cannot open file")
    try:
        if args.output:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", dir=args.output.parent
            ) as stream:
                samples, failures = _run(args, selected, stream)
                if not failures:
                    # Only publish complete files. A concurrent writer cannot be overwritten.
                    stream.flush()
                    os.link(stream.name, args.output)
        else:
            samples, failures = _run(args, selected, sys.stdout if args.emit else None)
    except BrokenPipeError:
        return 1
    except OSError:
        parser.exit(1, "Cannot save output. Use a new file in a writable local directory.\n")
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
        summary = f"{samples} samples generated ({total - len(failures)}/{total} runs)."
        if args.output:
            hint = "Output not saved." if failures else "Saved JSONL including original data."
        elif local:
            hint = "Summary only. Use --output FILE to save samples from one local input."
        else:
            hint = "Use --emit for synthetic output."
        print(summary, hint)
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
