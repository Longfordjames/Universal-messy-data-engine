"""End-to-end contracts for local samples. No network or external data required."""

import base64
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from messy_data import cases, generate, run_case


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
            text=True,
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
            '\ufeffid,名称,price\r\n'
            + ''.join(f'{n:04d},"PRIVATE_MARKER,\n测试",1.20\r\n' for n in range(1, 104))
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
                    "id": f"{pair['row']:04d}", "名称": "PRIVATE_MARKER,\n测试", "price": "1.20"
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

    def test_invalid_controls_leave_no_partial_output(self):
        for raw in (b"", b"a\n", b"a, a\n1,2\n", b"a,\n1,2\n", b'a,b\n1,"unfinished',
                    b"a\n\xff", b"a,b\n" + b"1,2\n" * 100 + b"PRIVATE_MARKER\n"):
            with self.subTest(raw=raw[:10]):
                self.source.write_bytes(raw)
                self.cli("--csv", self.source, "--output", self.output, status=1)
                self.assertEqual(list(self.root.iterdir()), [self.source])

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
