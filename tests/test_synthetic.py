"""Behavioral checks for the offline synthetic cases."""

import json
import unittest
from collections import Counter

from messy_data import cases, generate, run_case


class SyntheticTests(unittest.TestCase):
    def test_downstream_edits_do_not_corrupt_later_frames(self):
        frames = generate("recovery/kev", seed=0)
        _, original = next(frames)
        expected = original["vulnerabilities"][0]["cveID"]
        original["vulnerabilities"][0]["cveID"] = "edited"
        _, damaged = next(frames)
        damaged["vulnerabilities"][0].clear()
        _, retry = next(frames)
        self.assertEqual(retry["vulnerabilities"][0]["cveID"], expected)

    def test_replay_is_independent_of_case_order(self):
        registry = cases()
        names = [
            name
            for name in registry
            if name.startswith(("feeds/", "imports/", "recovery/", "standards/"))
        ]

        def frames(stream):
            # Keep malformed bytes intact and distinguish JSON true from 1.
            return [
                (stage, value if isinstance(value, bytes) else json.dumps(value, allow_nan=False))
                for stage, value in stream
            ]

        first = {name: frames(run_case(name, registry[name], 42)) for name in names}
        for name in reversed(names):
            with self.subTest(name=name):
                self.assertTrue(first[name])
                self.assertEqual(frames(generate(name, seed=42)), first[name])

    def test_epss_retry_repairs_one_swap_without_changing_other_scores(self):
        clean_pages = set()
        for seed in range(8):
            with self.subTest(seed=seed):
                (bad, swapped), (good, retry) = generate("feeds/epss-swapped-id", seed)
                self.assertEqual((bad, good), ("swapped", "retry"))
                rows = [(r["cve"], r["epss"]) for r in swapped["data"]]
                clean = [(r["cve"], r["epss"]) for r in retry["data"]]
                for key, score in clean:
                    self.assertTrue(key.startswith("CVE-"))
                    self.assertTrue(0 <= float(score) <= 1)
                missing = Counter(clean) - Counter(rows)
                self.assertEqual(missing.total(), 1)
                key, score = next(iter(missing))
                self.assertEqual(Counter(rows) - Counter(clean), Counter([(score, key)]))
                clean_pages.add(tuple(sorted(clean)))
        self.assertGreater(len(clean_pages), 1)

    def test_kev_recovery_replaces_invalid_catalog_with_new_valid_data(self):
        def consistent(catalog):
            count = catalog["count"]
            ids = [row["cveID"] for row in catalog["vulnerabilities"]]
            return type(count) is int and count == len(ids) == len(set(ids))

        for seed in range(8):
            with self.subTest(seed=seed):
                frames = list(generate("recovery/kev", seed))
                self.assertEqual([s for s, _ in frames], ["original", "damaged", "retry"])
                original, damaged, retry = (value for _, value in frames)
                self.assertTrue(consistent(original))
                self.assertFalse(consistent(damaged))
                self.assertTrue(consistent(retry))
                self.assertNotEqual(original, retry)

    def test_utf16_retry_restores_a_decodable_inventory(self):
        (bad, damaged), (good, retry) = generate("imports/cdx-utf16", seed=42)
        self.assertEqual((bad, good), ("damaged", "retry"))
        with self.assertRaises(UnicodeDecodeError):
            damaged.decode("utf-16")
        self.assertTrue(json.loads(retry.decode("utf-16"))["components"])
        self.assertTrue(retry.startswith(damaged))

    def test_duplicate_field_survives_json_key_unescaping(self):
        def components(raw):
            # Normal dict decoding silently keeps only the last occurrence.
            pairs = json.loads(raw, object_pairs_hook=list)
            return [value for key, value in pairs if key == "components"]

        for seed in range(8):
            with self.subTest(seed=seed):
                frames = dict(generate("imports/cdx-duplicate-field", seed))
                (original,) = components(frames["retry"])
                self.assertTrue(original)
                first, second = components(frames["damaged"])
                self.assertNotEqual(first, second)
                self.assertIn(original, (first, second))

    def test_unique_items_inserts_one_existing_json_value(self):
        def items(sample):
            # Object order is irrelevant, but booleans and numbers are distinct.
            return Counter(json.dumps(v, sort_keys=True) for v in sample["data"])

        for draft in ("draft7", "draft2020-12"):
            with self.subTest(draft=draft):
                stream = generate(f"standards/{draft}", seed=42)
                for stage, control in stream:
                    label, duplicate = next(stream)
                    mixed, _ = next(stream)
                    self.assertEqual((stage, label, mixed), ("control", "duplicate", "mixed"))
                    self.assertEqual(duplicate["draft"], draft)
                    self.assertIs(duplicate["schema"]["uniqueItems"], True)
                    before, after = items(control), items(duplicate)
                    self.assertEqual(before.keys(), after.keys())
                    self.assertFalse(before - after)
                    self.assertEqual((after - before).total(), 1)
