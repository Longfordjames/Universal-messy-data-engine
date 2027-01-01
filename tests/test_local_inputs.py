import gzip
import json
import sqlite3
import unittest
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from messy_data import cases, run_case


class LocalInputsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def samples(self, name, **options):
        operation = cases(**options)[name]
        return list(run_case(name, operation, seed=42))

    def test_epss_gzip_matches_reordered_sqlite_reference(self):
        source = self.root / "scores.csv.gz"
        raw = gzip.compress(
            b"\xef\xbb\xbf# release notes\n CVE ,EPSS,note\n"
            b' cve-2025-0002 ,1,"private\n# continuation"\nCVE-2025-0001,0,other\n'
        )
        source.write_bytes(raw)
        reference = self.root / "reference.db"
        with closing(sqlite3.connect(reference)) as db:
            db.execute("CREATE TABLE epss (id TEXT, probability REAL)")
            db.execute("INSERT INTO epss VALUES ('CVE-2025-0001', 0), ('CVE-2025-0002', 1)")
            db.commit()

        samples = self.samples("inputs/epss", epss=source, reference_epss=reference, fault_percent=0)
        expected = [{"cve": "CVE-2025-0001", "epss": 0.0}, {"cve": "CVE-2025-0002", "epss": 1.0}]
        self.assertCountEqual(dict(samples)["retry"]["data"], expected)
        self.assertNotIn("private", json.dumps(samples))
        self.assertEqual(source.read_bytes(), raw)

    def test_epss_rejects_changed_reference_score(self):
        source = self.root / "scores.csv"
        reference = self.root / "reference.csv"
        source.write_text("cve,epss\nCVE-2025-0001,0.25\n")
        reference.write_text("cve,epss\nCVE-2025-0001,0.5\n")
        op = cases(epss=source, reference_epss=reference)["inputs/epss"]
        with self.assertRaises(ValueError):
            next(run_case("inputs/epss", op, 42))

    def test_reference_only_and_source_only_ids_are_distinguished(self):
        source = self.root / "scores.csv"
        reference = self.root / "reference.csv"
        source.write_text("cve,epss\nCVE-2025-0001,0.2\nCVE-2025-0002,0.5\n")
        reference.write_text("cve,epss\nCVE-2025-0002,0.4\nCVE-2025-0003,0\nCVE-2025-0004,0\n")
        counts = Counter()
        with self.assertRaises(ValueError):
            self.samples("inputs/epss", epss=source, reference_epss=reference, counts=counts)
        self.assertEqual(counts, {"unexpected_ids": 1, "changed_scores": 1, "missing_ids": 2})

    def test_invalid_scores_are_rejected_without_echoing_the_value(self):
        source = self.root / "scores.csv"
        for value in ("1.0000000000000001", "-1e-400", "NaN", "PRIVATE_MARKER"):
            with self.subTest(value=value):
                source.write_text(f"cve,epss\nCVE-2025-0001,{value}\n")
                with self.assertRaises(ValueError) as error:
                    self.samples("inputs/epss", epss=source)
                self.assertNotIn(value, str(error.exception))

    def test_epss_damage_is_repeatable_and_retry_covers_every_page(self):
        source = self.root / "scores.csv"
        ids = [f"CVE-2025-{i:04d}" for i in range(1, 102)]
        source.write_text("cve,epss\n" + "".join(f"{key},0.25\n" for key in ids))
        counts = Counter()
        samples = self.samples("inputs/epss", epss=source, counts=counts, fault_percent=100)
        self.assertEqual(samples, self.samples("inputs/epss", epss=source, fault_percent=100))
        self.assertEqual([stage for stage, _ in samples], ["mixed", "retry"] * 2)
        retries = []
        for (_, mixed), (_, retry) in zip(samples[::2], samples[1::2]):
            self.assertTrue(any(row.get("epss") != 0.25 for row in mixed["data"]))
            retries.extend(retry["data"])
        self.assertCountEqual(retries, [{"cve": key, "epss": 0.25} for key in ids])
        self.assertEqual(counts["affected_scores"], len(ids))
        self.assertEqual(counts["retained_scores"], 0)

    def test_epss_rejects_duplicate_ids_after_normalization(self):
        source = self.root / "scores.csv"
        source.write_text("cve,epss\nCVE-2025-0001,0.1\n cve-2025-0001 ,0.2\n")
        with self.assertRaises(ValueError):
            self.samples("inputs/epss", epss=source)

    def test_sbom_damage_and_byte_exact_retry(self):
        source = self.root / "bom.json"
        raw = '{"bomFormat":"CycloneDX","specVersion":"1.6","components":[]}\r\n'.encode("utf-16")
        source.write_bytes(raw)
        samples = self.samples("inputs/sbom", sbom=source)
        self.assertEqual(samples[-1], ("retry", raw))
        self.assertEqual(source.read_bytes(), raw)
        damaged = dict(samples[:-1])
        with self.assertRaises(ValueError):
            json.loads(damaged["truncated"])
        with self.assertRaises(UnicodeDecodeError):
            json.loads(damaged["encoding"])
        objects = []
        json.loads(damaged["duplicate"], object_pairs_hook=objects.append)
        self.assertTrue(any(len(pairs) > len(dict(pairs)) for pairs in objects))

    def test_sbom_rejects_ambiguous_controls(self):
        source = self.root / "bom.json"
        for raw in (rb'{"x":{"name":1,"nam\u0065":2}}', b'{"x":NaN}', b'[]', '{}'.encode("utf-16-be")):
            with self.subTest(raw=raw):
                source.write_bytes(raw)
                with self.assertRaises(ValueError):
                    self.samples("inputs/sbom", sbom=source)

    def test_duplicate_injection_preserves_existing_root_fields(self):
        source = self.root / "bom.json"
        source.write_bytes(b'{"test":1,"test_":2}')
        frames = dict(self.samples("inputs/sbom", sbom=source))
        parsed = json.loads(frames["duplicate"])
        self.assertEqual(parsed["test"], 1)
        self.assertEqual(parsed["test_"], 2)
