import csv
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import unittest

import place_name_proof as proof

HERE = Path(__file__).resolve().parent
DEMO = HERE / "demo.csv"


def make(*rows):
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(proof.FIELDS)
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def run_cli(*args):
    return subprocess.run([sys.executable, str(HERE / "place_name_proof.py"), *map(str, args)],
                          capture_output=True, check=False)


class GazetteerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = proof.load(DEMO)

    def test_resolver_beats_first_match_without_guessing(self):
        naive = next(row.place_id for row in self.book.records
                     if row.label == "Lantern Hall" and row.locale == "en")
        self.assertEqual(naive, "demo-north-hall")
        result = self.book.resolve("en", "Lantern Hall")
        self.assertEqual(result["status"], "ambiguous")
        self.assertIsNone(result["resolved_place_id"])
        self.assertEqual({m["place_id"] for m in result["matches"]},
                         {"demo-north-hall", "demo-south-hall"})

    def test_area_disambiguates_when_it_really_is_unique(self):
        found = self.book.resolve("EN", "Lantern Hall", "demo-south")
        self.assertEqual(found["resolved_place_id"], "demo-south-hall")
        self.assertEqual(self.book.resolve("en", "Willow Way", "demo-west")["status"], "ambiguous")
        self.assertEqual(self.book.resolve("en", "Lantern Hall", "demo-east")["status"], "not_found")

    def test_distinct_evidence_for_one_place_is_not_collision(self):
        found = self.book.resolve("en", "Lantern Hall", "demo-north")
        self.assertEqual(found["status"], "resolved")
        self.assertEqual({x["source_ref"] for x in found["matches"]},
                         {"north-guide-v1", "north-index-v2"})

    def test_decomposed_input_matches_but_unaccented_stays_distinct(self):
        composed = self.book.resolve("fr", "Café Azur")
        decomposed = self.book.resolve("fr", "Cafe\u0301 Azur")
        self.assertEqual(decomposed, composed)
        self.assertEqual(composed["resolved_place_id"], "demo-east-arcade")
        self.assertEqual(self.book.resolve("fr", "Cafe Azur")["resolved_place_id"], "demo-east-kiosk")

    def test_canonical_collision_reports_both_original_spellings(self):
        book = proof.Gazetteer.parse(make(("a", "m", "fr", "Café", "p1"),
                                          ("b", "m", "fr", "Cafe\u0301", "p2")))
        report = book.resolve("fr", "Café")
        self.assertEqual(report["status"], "ambiguous")
        self.assertEqual({x["label"] for x in report["matches"]}, {"Café", "Cafe\u0301"})

    def test_no_locale_fallback_translation_or_case_guessing(self):
        self.assertEqual(self.book.resolve("zh-hans", "纸灯厅")["status"], "resolved")
        self.assertEqual(self.book.resolve("zh-Hans", "紙燈廳")["status"], "not_found")
        self.assertEqual(self.book.resolve("zh", "紙燈廳")["status"], "not_found")
        self.assertEqual(self.book.resolve("en", "lantern hall")["status"], "not_found")
        self.assertEqual(self.book.resolve("en", "Ｌａｎｔｅｒｎ Hall")["status"], "not_found")

    def test_audit_reports_scope_needed_and_insufficient(self):
        report = self.book.audit()
        findings = {item["label_nfc"]: item for item in report["ambiguities"]}
        self.assertEqual(set(findings), {"Lantern Hall", "Willow Way"})
        self.assertEqual(findings["Lantern Hall"]["areas_still_ambiguous"], [])
        self.assertEqual(findings["Willow Way"]["areas_still_ambiguous"], ["demo-west"])

    def test_invalid_data_rejected(self):
        row = ("a", "m", "fr", "Café", "ref")
        cases = (b"a,b,c\n", make(row, row), make(row, ("a", "n", "fr", "Other", "ref")),
                 make(("a", "m", "priv-test-x", "Café", "ref")),
                 make(("a", "m", "fr", "name\u202e spoof", "ref")),
                 make(("a", "m", "fr", "line\nwrap", "ref")),
                 b"x" * (proof.MAX_FILE + 1))
        for case in cases:
            with self.subTest(case=case[:100]), self.assertRaises(proof.InputError):
                proof.Gazetteer.parse(case)

    def test_clis_and_snapshot_digest(self):
        tests = (
            (("audit", DEMO), 3, "place-name-collisions/v1"),
            (("resolve", DEMO, "--locale", "en", "--label", "Lantern Hall"), 3, "place-name-resolution/v1"),
            (("resolve", DEMO, "--locale", "ja", "--label", "紙灯の間"), 0, "place-name-resolution/v1"),
            (("resolve", DEMO, "--locale", "en", "--label", "Missing Place"), 4, "place-name-resolution/v1"),
        )
        for args, expected, schema in tests:
            child = run_cli(*args)
            self.assertEqual(child.returncode, expected, child.stderr)
            payload = json.loads(child.stdout)
            self.assertEqual(payload["schema"], schema)
            self.assertEqual(payload["gazetteer_sha256"], proof.sha256(DEMO.read_bytes()).hexdigest())
        self.assertEqual(run_cli("audit", DEMO.with_suffix(".missing")).returncode, 2)


if __name__ == "__main__":
    unittest.main()
