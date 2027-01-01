"""End-to-end contracts for local samples. No network or external data required."""

import base64
import csv
import hashlib
import io
import json
import os
import subprocess
import sys
import unittest
from collections import Counter
from contextlib import redirect_stderr
from itertools import combinations
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from unittest.mock import patch

from messy_data import CSV_FAULTS, cases, generate, run_case, write_csv_export
from messy_data.__main__ import _local_path, main
from messy_data.inputs import CSVInputError


class ExportTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "PRIVATE_MARKER.csv"
        self.output = self.root / "samples.jsonl"

    def cli(self, *args, status=0):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "messy_data", *args],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            encoding="utf-8",
        )
        self.assertNotIn("PRIVATE_MARKER", result.stdout + result.stderr)
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stdout

    def records(self):
        return [json.loads(line) for line in self.output.read_text(encoding="utf-8").splitlines()]

    def test_synthetic_emit_still_matches_the_python_api(self):
        for name in ("imports/cdx-utf16", "recovery/kev"):
            output = self.cli("--case", name, "--seed", "42", "--emit")
            frames = []
            for line in output.splitlines():
                record = json.loads(line)
                self.assertEqual((record["case"], record["seed"]), (name, 42))
                value = record["data"] if "data" in record else base64.b64decode(record["base64"])
                frames.append((record["stage"], value))
            self.assertEqual(frames, list(generate(name, 42)))

    def test_pairs_preserve_strings_and_labels_across_batches_and_rounds(self):
        original = (
            '\ufeffid,Café,price\r\n'
            + ''.join(f'{n:04d},"PRIVATE_MARKER,\nCrème",1.20\r\n' for n in range(1, 104))
        ).encode()
        self.source.write_bytes(original)
        args = ["--csv", self.source, "--fault-percent", "50", "--seed", "42", "--rounds", "2"]
        stats = json.loads(self.cli(*args, "--json"))
        self.assertEqual(stats["counts"]["csv_rows"], 206)
        self.assertEqual(stats["counts"]["affected_rows"], 104)
        self.assertFalse(self.output.exists())
        self.assertEqual(json.loads(self.cli(*args, "--json", "--output", self.output)), stats)
        records = self.records()
        for stage in ("clean", "swapped", "whitespace", "missing"):
            self.assertEqual(stats["counts"][f"csv_{stage}"], sum(r["stage"] == stage for r in records))
        self.assertEqual({item["case"] for item in records}, {"inputs/csv"})
        self.assertEqual({item["seed"] for item in records}, {42, 43})
        for seed in (42, 43):
            batch = [item for item in records if item["seed"] == seed]
            self.assertCountEqual([item["data"]["row"] for item in batch], range(1, 104))
            self.assertEqual(sum(item["stage"] != "clean" for item in batch), 52)
            for item in batch:
                pair, fault = item["data"], item["stage"]
                clean, dirty = pair["clean"], pair["dirty"]
                self.assertEqual(clean, {
                    "id": f"{pair['row']:04d}", "Café": "PRIVATE_MARKER,\nCrème", "price": "1.20"
                })
                changed = [key for key in clean if clean[key] != dirty[key]]
                if fault == "clean":
                    self.assertEqual(dirty, clean)
                elif fault == "swapped":
                    a, b = changed
                    self.assertEqual((clean[a], clean[b]), (dirty[b], dirty[a]))
                else:
                    (key,) = changed
                    self.assertIn(fault, ("missing", "whitespace"))
                    self.assertEqual(dirty[key], "" if fault == "missing" else f" {clean[key]}\t")
        replay = self.root / "replay.jsonl"
        self.cli(*args, "--output", replay)
        self.assertEqual(replay.read_bytes(), self.output.read_bytes())
        self.assertEqual(self.source.read_bytes(), original)
        if os.name == "posix":
            self.assertEqual(self.output.stat().st_mode & 0o077, 0)

    def test_zero_and_full_rates_on_sparse_or_identical_values(self):
        for raw in ("id\n001\n002\n", 'a,b\n,\nX,X\n', 'one\n""\n'):
            self.source.write_text(raw)
            for rate in (0, 100):
                operation = cases(csv_path=self.source, fault_percent=rate)["inputs/csv"]
                rows = list(run_case("inputs/csv", operation, seed=7))
                self.assertTrue(rows)
                for stage, data in rows:
                    self.assertEqual(stage == "clean", rate == 0)
                    self.assertEqual(data["dirty"] == data["clean"], rate == 0)
                if not rate:
                    self.assertEqual([r["row"] for _, r in rows], list(range(1, len(rows) + 1)))

    def test_example_orders_keep_identifiers_and_seeded_changes(self):
        source = Path(__file__).resolve().parents[1] / "examples" / "orders.csv"
        with source.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            self.assertEqual(reader.fieldnames, ["Order ID", "Item", "Qty", "Unit price", "Ship date"])
            orders = list(reader)
        self.assertEqual(len(orders), 10)
        for i, order in enumerate(orders, 101):
            self.assertEqual(order["Order ID"], f"{i:05d}")
            self.assertTrue(all(order.values()))
            self.assertEqual(len(set(order.values())), 5)
            self.assertRegex(order["Unit price"], r"^\d+\.\d{2}$")
        op = cases(csv_path=source, fault_percent=50)["inputs/csv"]
        frames = list(run_case("inputs/csv", op, seed=42))
        self.assertEqual([pair["row"] for _, pair in frames], [8, 4, 1, 7, 3, 9, 5, 2, 6, 10])
        self.assertEqual(
            {pair["row"]: stage for stage, pair in frames if stage != "clean"},
            {4: "whitespace", 7: "missing", 3: "swapped", 9: "missing", 10: "whitespace"},
        )
        for stage, pair in frames:
            self.assertEqual(pair["clean"], orders[pair["row"] - 1])
            if stage == "swapped":
                dirty = pair["dirty"]
                self.assertEqual((dirty["Qty"], dirty["Ship date"]), ("2026-06-12", "8"))

    def test_explicit_all_replays_legacy_orders_byte_for_byte(self):
        # Keep the original UTF-8 input isolated from the bundled demo.
        legacy = (
            '\u8ba2\u5355\u53f7,\u54c1\u540d,\u6570\u91cf,\u5355\u4ef7,\u4ea4\u4ed8\u65e5\u671f\n'
            '00101,\u6c34\u6cf5,2,385.00,2026-06-11\n'
            '00102,\u6e29\u5ea6\u8ba1,16,49.90,2026-06-11\n'
            '00103,\u9600\u95e8,8,32.60,2026-06-12\n'
            '00104,\u7535\u7f06,50,8.00,2026-06-13\n'
            '00105,\u6ee4\u82af,12,55.20,2026-06-14\n'
            '00106,\u8f74\u627f,32,18.30,2026-06-15\n'
            '00107,\u4f20\u611f\u5668,1,250.00,2026-06-15\n'
            '00108,\u87ba\u6813,200,0.75,2026-06-16\n'
            '00109,\u5bc6\u5c01\u5708,100,1.40,2026-06-16\n'
            '00110,\u51b7\u5374\u6db2,6,76.50,2026-06-17\n'
        )
        self.source.write_bytes(legacy.encode("utf-8"))
        args = ["--csv", self.source, "--seed", "42", "--fault-percent", "50", "--json"]
        stats = self.cli(*args, "--output", self.output)
        self.assertEqual(
            hashlib.sha256(self.output.read_bytes()).hexdigest(),
            "aa10c6cad8daf012fcedc7c18ab5398187ad793bab175b955f94ae1d5424eed0",
        )
        for i, order in enumerate((CSV_FAULTS, reversed(CSV_FAULTS))):
            explicit = self.root / f"explicit-{i}.jsonl"
            self.assertEqual(self.cli(
                *args, "--output", explicit, "--format", "jsonl", "--faults", ",".join(order)
            ), stats)
            self.assertEqual(explicit.read_bytes(), self.output.read_bytes())

    def test_csv_only_dirty_values_and_one_header_across_rounds(self):
        self.source = self.root / "PRIVATE_MARKER Café orders.csv"
        self.source.write_bytes((
            '\ufeffID,Café,Price\r\n'
            '001,"Latte, large\r\n""oat milk""",1.20\r\n'
            '002,"x\ry\nz",2.00\r\n'
        ).encode("utf-8"))
        args = ["--csv", self.source, "--seed", "-7", "--rounds", "2", "--fault-percent", "100",
                "--faults", "swapped", "--json"]
        stats = self.cli(*args, "--output", self.output)
        dirty = self.root / "Café results.csv"
        self.assertEqual(self.cli(*args, "--format", "csv", "--output", dirty), stats)
        self.assertNotIn(b"\r\r\n", dirty.read_bytes())
        self.assertTrue(dirty.read_bytes().startswith("ID,Café,Price\r\n".encode("utf-8")))
        self.assertNotIn(b"\r", self.output.read_bytes())
        with dirty.open(encoding="utf-8", newline="") as stream:
            self.assertEqual(list(csv.DictReader(stream)), [r["data"]["dirty"] for r in self.records()])
        self.assertEqual(len(self.records()), 4)
        self.assertEqual({r["stage"] for r in self.records()}, {"swapped"})
        if os.name == "posix":
            self.assertEqual(dirty.stat().st_mode & 0o077, 0)

    def test_each_subset_uses_only_feasible_rows_and_counts_shortfall(self):
        self.source.write_bytes(b"a,b\r\n,\r\nx,x\r\nx,\r\nx,y\r\n")
        for size in range(1, 4):
            for faults in combinations(CSV_FAULTS, size):
                feasible = 4 if "whitespace" in faults else 3 if "missing" in faults else 2
                for percent in (0, 50, 75, 100):
                    with self.subTest(faults=faults, percent=percent):
                        counts = Counter()
                        op = cases(csv_path=self.source, counts=counts,
                                   faults=faults, fault_percent=percent)["inputs/csv"]
                        rows = list(run_case("inputs/csv", op, 42))
                        expected = min(feasible, percent // 25)
                        self.assertEqual(counts["affected_rows"], expected)
                        self.assertEqual(counts["csv_skipped"], percent // 25 - expected)
                        self.assertEqual(counts["csv_clean"], 4 - expected)
                        self.assertEqual(len(rows), 4)
                        for stage, data in rows:
                            self.assertIn(stage, ("clean", *faults))
                            self.assertEqual(stage == "clean", data["dirty"] == data["clean"])

    def test_impossible_swap_does_not_change_order_or_substitute_another_fault(self):
        self.source.write_bytes(b'id\n001\n""\n003\n')
        args = ["--csv", self.source, "--fault-percent", "100", "--faults", "swapped"]
        message = self.cli(*args, "--format", "csv", "--output", self.output)
        self.assertIn("csv_skipped=3", message)
        self.assertIn("affected_rows=0", message)
        self.assertEqual(self.output.read_bytes(), b'id\r\n001\r\n""\r\n003\r\n')

    def test_all_blank_swaps_across_batches_keep_source_record_numbers(self):
        self.source.write_bytes(b"a,b\r\n" + b",\r\n , \r\n\t,\t\r\n" * 35)
        counts = Counter()
        op = cases(csv_path=self.source, counts=counts, fault_percent=100,
                   faults=("swapped",))["inputs/csv"]
        rows = list(run_case("inputs/csv", op, seed=42))
        self.assertEqual(counts, {"csv_rows": 105, "csv_clean": 105,
                                  "affected_rows": 0, "csv_skipped": 105})
        self.assertEqual([pair["row"] for _, pair in rows], list(range(1, 106)))
        self.assertTrue(all(stage == "clean" and pair["dirty"] == pair["clean"]
                            for stage, pair in rows))

    def test_invalid_selections_and_formats_are_private_and_publish_nothing(self):
        self.source.write_bytes(b"id,value\n1,PRIVATE_MARKER\n")
        args = ["--csv", self.source, "--output", self.output]
        for faults in ("", "missing,", ",swapped", "missing,missing", "PRIVATE_MARKER"):
            self.cli(*args, "--faults", faults, status=2)
            with self.assertRaises(ValueError):
                cases(csv_path=self.source, faults=tuple(faults.split(",")))
        with self.assertRaises(ValueError):
            cases(csv_path=self.source, faults=())
        self.cli(*args, "--format", "PRIVATE_MARKER", status=2)
        self.cli("--csv", self.source, "--format", "jsonl", status=2)
        self.cli("--epss", self.source, "--faults", "missing", status=2)
        self.cli("--sbom", self.source, "--format", "csv", "--output", self.output, status=2)
        with self.assertRaises(ValueError):
            write_csv_export(io.StringIO(), (), seed=42, format="html")
        self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_invalid_late_csv_and_racing_writer_do_not_publish(self):
        self.source.write_bytes(b"a,b\n" + b"1,2\n" * 100 + b"PRIVATE_MARKER\n")
        args = ["--csv", str(self.source), "--output", str(self.output), "--format", "csv"]
        result = json.loads(self.cli(*args, "--json", status=1))
        self.assertEqual((result["samples"], result["generated"]), (100, 0))
        self.assertEqual(list(self.root.iterdir()), [self.source])
        self.source.write_bytes(b"a,b\n1,2\n")
        link = os.link

        def racing_link(src, dst):
            self.output.write_bytes(b"other")
            link(src, dst)

        with patch("os.link", racing_link), redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit) as error:
                main(args)
        self.assertEqual(error.exception.code, 1)
        self.assertNotIn("PRIVATE_MARKER", stderr.getvalue())
        self.assertEqual(self.output.read_bytes(), b"other")
        self.assertCountEqual(self.root.iterdir(), [self.source, self.output])

    def test_windows_path_checks_before_open(self):
        for path in (r"C:\Demo data\Café orders.csv", r"..\input.csv", "orders.csv"):
            self.assertTrue(_local_path(PureWindowsPath(path)), path)
        for path in (r"\\host\share\in.csv", "//host/share/in.csv", r"\\?\C:\out.csv",
                     r"\\.\pipe\file", r"C:\data\NUL.txt", r"C:\a.csv:stream", "out. "):
            self.assertFalse(_local_path(PureWindowsPath(path)), path)

    def test_invalid_controls_leave_no_partial_output(self):
        for raw in (b"", b"a\n", b"a, a\n1,2\n", b"a,\n1,2\n", b'a,b\n1,"unfinished',
                    b"a\n\xff", b"a,b\n" + b"1,2\n" * 100 + b"PRIVATE_MARKER\n"):
            with self.subTest(raw=raw[:10]):
                self.source.write_bytes(raw)
                self.cli("--csv", self.source, "--output", self.output, status=1)
                self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_csv_errors_locate_logical_records_without_revealing_input(self):
        prefix = b'PRIVATE_MARKER,qty\r\n' + b'1,"two\r\nlines"\r\n' * 101
        oversized = b"x" * (csv.field_size_limit() + 1)
        for body, hint, reason in (
            (b"", "CSV is empty", "ValueError"),
            (b"\r\nPRIVATE_MARKER\r\n", "first row is blank", "ValueError"),
            (b"PRIVATE_MARKER,qty\n", "only a header", "ValueError"),
            (b"PRIVATE_MARKER, \n", "Column 2 has no name", "ValueError"),
            (b"PRIVATE_MARKER,qty, PRIVATE_MARKER \n", "Columns 1 and 3", "ValueError"),
            (prefix + b"PRIVATE_MARKER\r\n", "record 102 has 1 field instead of 2", "ValueError"),
            (prefix + b"1,2,3\r\n", "record 102 has 3 fields instead of 2", "ValueError"),
            (b'"PRIVATE_MARKER', "quotes in the header", "Error"),
            (prefix + b'1,"PRIVATE_MARKER', "quotes in data record 102", "Error"),
            (prefix + b'1,"text"more\n', "quotes in data record 102", "Error"),
            (oversized + b"\n1\n", "field in the header exceeds", "Error"),
            (prefix + b"2," + oversized, "field in data record 102 exceeds", "Error"),
            (prefix + b"PRIVATE_MARKER,\xff\n", "UTF-8", "UnicodeDecodeError"),
        ):
            with self.subTest(hint=hint):
                self.source.write_bytes(body)
                op = cases(csv_path=self.source)["inputs/csv"]
                with self.assertRaises(CSVInputError) as error:
                    list(run_case("inputs/csv", op, 42))
                self.assertEqual(error.exception.reason, reason)
                message = str(error.exception)
                self.assertIn(hint, message)
                self.assertNotIn("PRIVATE_MARKER", message)
                args = ["--csv", str(self.source), "--output", str(self.output), "--seed", "42"]
                with redirect_stderr(io.StringIO()) as stderr:
                    self.assertEqual(main(args), 1)
                self.assertIn(message, stderr.getvalue())
                self.assertNotIn("PRIVATE_MARKER", stderr.getvalue())
                stats = json.loads(self.cli(*args, "--json", status=1))
                self.assertEqual(stats["failures"], [
                    {"case": "inputs/csv", "seed": 42, "reason": reason}
                ])
                self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_whitespace_respects_the_field_limit_and_stays_readable(self):
        limit = csv.field_size_limit()
        full = "é" * limit
        self.source.write_bytes((
            "description,notes\r\n"
            f"{full},{full[:-1]}\r\n"
            f"{full},{full[:-2]}\r\n"
            f"{full},\r\n"
        ).encode("utf-8"))
        stats = json.loads(self.cli(
            "--csv", self.source, "--fault-percent", "100", "--faults", "whitespace",
            "--output", self.output, "--format", "csv", "--json",
        ))
        self.assertEqual(stats["counts"]["csv_skipped"], 1)
        self.assertEqual(stats["counts"]["csv_whitespace"], 2)
        with self.output.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream, strict=True))
        self.assertCountEqual([r["notes"] for r in rows], [full[:-1], f" {full[:-2]}\t", " \t"])
        self.assertTrue(all(r["description"] == full for r in rows))
        self.assertEqual(csv.field_size_limit(), limit)
        self.source.write_bytes(("note\n" + full + "\n").encode("utf-8"))
        for faults, stage in [(("whitespace", "missing"), "missing"),
                              (("whitespace", "swapped"), "clean")]:
            op = cases(csv_path=self.source, faults=faults, fault_percent=100)["inputs/csv"]
            [(actual, pair)] = list(run_case("inputs/csv", op, 42))
            self.assertEqual(actual, stage)
            self.assertEqual(pair["dirty"]["note"], "" if stage == "missing" else full)

    def test_option_errors_name_the_option_without_repeating_the_argument(self):
        for option, bad in [("--rounds", "0"), ("--rounds", "PRIVATE_MARKER"),
                            ("--fault-percent", "101"), ("--fault-percent", "PRIVATE_MARKER"),
                            ("--csv", str(self.source))]:
            with self.subTest(option=option), redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as error:
                    main([option, bad])
                self.assertEqual(error.exception.code, 2)
                self.assertIn(option, stderr.getvalue())
                self.assertNotIn("PRIVATE_MARKER", stderr.getvalue())

    def test_repeated_failure_reports_once_on_stderr_and_never_overwrites(self):
        self.source.write_bytes(b"PRIVATE_MARKER,b\n1\n")
        args = [sys.executable, "-B", "-m", "messy_data", "--csv", self.source,
                "--rounds", "3", "--output", self.output]
        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(args, cwd=root, capture_output=True, encoding="utf-8")
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertEqual(result.stderr.count("Data record 1"), 1)
        self.assertIn("No output file was saved.", result.stderr)
        self.assertNotIn("PRIVATE_MARKER", result.stderr)
        self.assertFalse(self.output.exists())
        self.output.write_bytes(b"existing")
        result = subprocess.run(args, cwd=root, capture_output=True, encoding="utf-8")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("already exists", result.stderr)
        self.assertNotIn("PRIVATE_MARKER", result.stderr)
        self.assertEqual(self.output.read_bytes(), b"existing")

    def test_local_data_requires_explicit_file_and_single_input(self):
        self.source.write_text("a\nPRIVATE_MARKER\n")
        for kind in ("--csv", "--epss", "--sbom"):
            self.cli(kind, self.source, "--emit", status=2)
        for args in ([], ["--csv", self.source, "--list"], ["--csv", self.source, "--case", "feeds"],
                     ["--epss", self.source, "--sbom", self.source]):
            self.cli(*args, "--output", self.output, status=2)
            self.assertFalse(self.output.exists())
        self.cli("--csv", self.source, "--output", self.source, status=2)
        self.assertEqual(self.source.read_text(), "a\nPRIVATE_MARKER\n")

    def test_reference_failure_never_publishes_and_valid_retry_is_exported(self):
        self.source.write_text("cve,epss\nCVE-2025-0001,0.25\n")
        ref = self.root / "ref.csv"
        ref.write_text("cve,epss\nCVE-2025-0001,0.5\n")
        args = ["--epss", self.source, "--reference-epss", ref, "--output", self.output]
        self.cli(*args, status=1)
        self.assertCountEqual(self.root.iterdir(), [self.source, ref])
        ref.write_bytes(self.source.read_bytes())
        self.cli(*args)
        mixed, retry = self.records()
        self.assertEqual((mixed["stage"], retry["stage"]), ("mixed", "retry"))
        self.assertEqual(retry["data"]["data"], [{"cve": "CVE-2025-0001", "epss": 0.25}])

    def test_sbom_binary_payloads_round_trip(self):
        raw = b'{"id":"PRIVATE_MARKER"}\r\n'
        self.source.write_bytes(raw)
        self.cli("--sbom", self.source, "--output", self.output)
        records = {r["stage"]: base64.b64decode(r["base64"], validate=True) for r in self.records()}
        self.assertEqual(records["retry"], raw)
        self.assertIn(b"\xff", records["encoding"])
        self.assertEqual(self.source.read_bytes(), raw)
