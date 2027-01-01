"""Generate repeatable data faults offline. Use --list to discover cases."""

import argparse
import base64
import json
import ntpath
import os
import sys
from collections import Counter
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

from . import CSV_FAULTS, DEFAULT_SEED, cases, run_case, write_csv_export
from .inputs import CSVInputError


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's standard messages may include raw argument values.
        self.exit(2, "Invalid options or local input. Use --help for usage.\n")


def _local_path(path: Path) -> bool:
    # Reject UNC and device namespaces before any filesystem access.
    if "\x00" in str(path) or str(path).replace("/", "\\").startswith("\\\\"):
        return False
    if isinstance(path, PureWindowsPath):
        # Reject NTFS alternate streams and reserved devices, including NUL.txt.
        parts = path.parts[1:] if path.anchor else path.parts
        for part in parts:
            if hasattr(ntpath, "isreserved"):  # Python 3.13+
                reserved = ntpath.isreserved(part)
            else:
                reserved = PureWindowsPath(part).is_reserved()
            if reserved or ":" in part or (part != ".." and part.endswith((" ", "."))):
                return False
    return True


def _new_output(path: Path) -> bool:
    return _local_path(path) and not os.path.lexists(path) and path.parent.is_dir()


def _number(parser, raw, minimum, maximum, message):
    try:
        value = int(raw)
    except ValueError:
        parser.exit(2, message + "\n")
    if value < minimum or (maximum is not None and value > maximum):
        parser.exit(2, message + "\n")
    return value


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
                frames = run_case(name, operation, seed)
                if name == "inputs/csv" and stream is not None:
                    samples += write_csv_export(
                        stream, frames, seed=seed, format=args.format, write_header=seed == args.seed
                    )
                    continue
                for stage, payload in frames:
                    if stream is not None:
                        _emit(stream, name, seed, stage, payload, ascii_only=args.emit)
                    samples += 1
            except BrokenPipeError:
                raise
            except CSVInputError as exc:
                reason = exc.reason if args.json else str(exc)
                failures.append({"case": name, "seed": seed, "reason": reason})
            except Exception as exc:
                failures.append({"case": name, "seed": seed, "reason": type(exc).__name__})
    return samples, failures


def main(argv: list[str] | None = None) -> int:
    frozen = getattr(sys, "frozen", False)
    fetch_command = "messy-data fetch" if frozen else "python -m messy_data.fetch"
    parser = _Parser(
        prog="messy-data" if frozen else "python -m messy_data",
        description=__doc__,
        allow_abbrev=False,
        epilog=f"Download USGS data with {fetch_command} --output observations.csv",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="First deterministic seed")
    parser.add_argument("--rounds", default=1, help="Number of consecutive seeds")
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
        default=5,
        help="Percent of CSV rows or EPSS IDs to damage (0 to 100, default 5)",
    )
    parser.add_argument(
        "--faults",
        metavar="LIST",
        help="CSV only. Comma-separated subset of whitespace,missing,swapped (default all). "
             "Rows without an applicable fault stay clean.",
    )
    parser.add_argument("--sbom", type=Path, help="Read one known-good supplier JSON file")
    parser.add_argument(
        "--output",
        type=Path,
        metavar="FILE",
        help="Save one local input to a NEW file. Output may contain sensitive original data.",
    )
    parser.add_argument(
        "--format",
        choices=("csv", "jsonl"),
        help="With --output, save JSONL including originals (default) or dirty CSV only (--csv)",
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
    if args.format is not None and not args.output:
        parser.exit(2, "--format requires --output FILE.\n")
    if args.format == "csv" and not args.csv:
        parser.exit(2, "--format csv requires --csv FILE.\n")
    args.format = args.format or "jsonl"
    faults = CSV_FAULTS
    if args.faults is not None:
        if not args.csv:
            parser.exit(2, "--faults requires --csv FILE.\n")
        faults = tuple(item.strip() for item in args.faults.split(","))
    if args.csv or args.output:
        if len(local) != 1 or args.case not in (None, "inputs", f"inputs/{local[0]}"):
            parser.exit(2, "Use exactly one matching local input with --csv or --output.\n")
        args.case = f"inputs/{local[0]}"

    args.rounds = _number(parser, args.rounds, 1, None, "Use a positive integer for --rounds.")
    args.fault_percent = _number(
        parser, args.fault_percent, 0, 100, "Use an integer from 0 to 100 for --fault-percent."
    )
    counts: Counter[str] = Counter()
    try:
        selected = cases(
            csv_path=args.csv,
            epss=args.epss,
            reference_epss=args.reference_epss,
            sbom=args.sbom,
            counts=counts,
            fault_percent=args.fault_percent,
            faults=faults,
        )
    except ValueError:
        parser.exit(2, "Use a nonempty subset of whitespace,missing,swapped without repeats.\n")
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
                or not _local_path(path)
                or not path.is_file()
            ):
                option = "--" + kind.replace("_", "-")
                parser.exit(2, f"Choose an existing local file for {option}.\n")
        if args.reference_epss and args.reference_epss.samefile(args.epss):
            parser.error("Identical files")
        if args.output and not _new_output(args.output):
            if _local_path(args.output) and os.path.lexists(args.output):
                parser.exit(2, "The output path already exists. Choose a new filename for --output.\n")
            parser.exit(2, "Choose an existing local folder for --output.\n")
    except (ValueError, OSError):
        parser.error("Cannot open file")
    try:
        if args.output:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="", dir=args.output.parent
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
    except FileExistsError:
        parser.exit(1, "The output path already exists. Choose a new filename for --output.\n")
    except OSError:
        parser.exit(1, "Cannot save output. Choose a writable folder that supports hard links.\n")
    if args.csv and failures:
        # A later batch can fail after earlier rows have been generated.
        samples = counts["csv_rows"]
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
    elif args.csv and failures:
        for message in dict.fromkeys(failure["reason"] for failure in failures):
            print(message, file=sys.stderr)
        if args.output:
            print("No output file was saved.", file=sys.stderr)
        return 1
    elif not args.emit:
        summary = f"{samples} samples generated ({total - len(failures)}/{total} runs)."
        if args.output:
            if failures:
                hint = "Output not saved."
            elif args.format == "csv":
                hint = "Saved CSV with dirty values only."
            else:
                hint = "Saved JSONL including original data."
        elif local:
            hint = "Summary only. Use --output FILE to save samples from one local input."
        else:
            hint = "Use --emit for synthetic output."
        print(summary, hint)
        if counts:
            print("  ".join(f"{key}={value}" for key, value in counts.items()))
        if counts["csv_skipped"]:
            print("Some requested changes were skipped. Too few rows allowed the selected faults.")
    if not args.json:
        for failure in failures:
            print(
                f"{failure['reason']}  |  --case {failure['case']} --seed {failure['seed']}",
                file=sys.stderr,
            )
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
