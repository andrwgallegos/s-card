"""Training-corpus checks; runnable with Python's standard library only.

Run: python3 -m unittest discover -s tests -p test_explorer_preparation.py -v
"""
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("prepare_explorer_corpus", ROOT / "scripts/prepare_explorer_corpus.py")
prep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prep)


class PreparationTests(unittest.TestCase):
    def test_contacts_are_masked_without_removing_offer_or_negation(self):
        text, counts = prep.prepare_display_text(
            " Do NOT pay 50 pounds. Contact person@example.com or +1 (704) 555-0199. "
            "Visit https://example.com/path and www.example.org.  ")
        self.assertNotIn("person@example.com", text)
        self.assertNotIn("555-0199", text)
        self.assertNotIn("https://", text)
        self.assertNotIn("www.example", text)
        self.assertIn("Do NOT pay 50 pounds", text)
        self.assertEqual(counts, {"email": 1, "url": 2, "phone": 1})
        self.assertNotIn("  ", text)

    def test_budget_is_hard_bound_for_long_unicode_and_unbroken_text(self):
        budget = prep.TextBudget()
        for text in ("One sentence. Another sentence with more words! " * 100,
                     "é😂" * 500, "x" * 1500):
            chunks = prep.split_text(text, budget, 200, 25)
            self.assertGreater(len(chunks), 1)
            self.assertEqual(chunks[0]["display_start"], 0)
            self.assertEqual(chunks[-1]["display_end"], len(text.rstrip()))
            for chunk in chunks:
                self.assertLessEqual(budget.count(chunk["content"]), 200)
                self.assertEqual(chunk["content"], text[chunk["display_start"]:chunk["display_end"]])
                self.assertIsNone(chunk["token_count"])
            for previous, following in zip(chunks, chunks[1:]):
                self.assertGreater(following["display_start"], previous["display_start"])
                self.assertLessEqual(following["display_start"], previous["display_end"] + 1)

    def test_short_message_is_one_chunk_and_empty_is_excluded(self):
        self.assertEqual(len(prep.split_text("No offer here.", prep.TextBudget())), 1)
        self.assertEqual(prep.split_text("", prep.TextBudget()), [])

    def test_source_digest_change_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bad.csv"
            path.write_bytes((ROOT / "data/processed/public_messages.csv").read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "digest"):
                prep.read_verified_source(path, ROOT / "data/processed/manifest.json")

    def test_actual_export_excludes_holdouts_and_is_reproducible(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            manifest = prep.build(ROOT / "data/processed/public_messages.csv",
                                  ROOT / "data/processed/manifest.json", out)
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            second = prep.build(ROOT / "data/processed/public_messages.csv",
                                ROOT / "data/processed/manifest.json", out)
            self.assertEqual(before, {p.name: p.read_bytes() for p in out.iterdir()})
            self.assertEqual(manifest, second)
            records = [json.loads(line) for line in before["prepared_chunks.jsonl"].splitlines()]
            with (ROOT / "data/processed/public_messages.csv").open(newline="") as handle:
                source = {row["message_id"]: row for row in csv.DictReader(handle)}
            self.assertEqual({r["message_id"] for r in records},
                             {key for key, row in source.items() if row["split"] == "train"})
            self.assertEqual(len({r["chunk_id"] for r in records}), len(records))
            for record in records:
                original = source[record["message_id"]]
                self.assertEqual(original["split"], "train")
                self.assertEqual(record["source_row"], int(original["source_row"]))
                self.assertEqual(record["label"], original["label"])
                self.assertEqual(record["content"], record["index_text"])
                self.assertEqual(record["content"], record["display_text"])
                self.assertEqual(record["content_sha256"], hashlib.sha256(record["content"].encode()).hexdigest())
                self.assertLessEqual(record["budget_units"], 200)
            self.assertEqual(manifest["counts"]["eligible_messages"], 3095)
            self.assertEqual(manifest["counts"]["held_out_messages_excluded"], 2064)
            self.assertFalse(manifest["settings"]["tokenization"]["exact_token_counts"])


if __name__ == "__main__":
    unittest.main()
