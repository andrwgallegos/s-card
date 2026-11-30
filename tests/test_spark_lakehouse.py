"""End-to-end Spark checks for processing/spark_lakehouse.py on a small synthetic corpus.

Skipped where pyspark is not installed (the host CI). Run them inside the Spark image:

  docker compose -f docker-compose.yml -f docker-compose.spark.yml exec -T spark-master \\
    python3 -m pytest -q -p no:cacheprovider /scard/tests/test_spark_lakehouse.py
"""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys

import pytest

pytest.importorskip("numpy")
pyspark = pytest.importorskip("pyspark")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "processing"))
import spark_lakehouse as job

SPAM = ["WINNER! Claim your cash prize, call {n} now", "Free entry to win a holiday, txt WIN to {n}",
        "URGENT: your mobile won a bonus award, call {n}", "You have won a guaranteed prize, reply CLAIM to {n}"]
HAM = ["Are we still meeting for lunch at {h}?", "Ok see you at home later, call me after {h}",
       "Can you pick up milk on the way back, thanks", "Running late, be there by {h}",
       "Did you finish the reading for class?", "Happy birthday! Have a great day"]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def corpus(tmp_path):
    lines = []
    for i in range(60):
        lines.append(("spam", SPAM[i % len(SPAM)].format(n=80000 + i)))
    for i in range(240):
        lines.append(("ham", HAM[i % len(HAM)].format(h=f"{i % 12 + 1}pm") + f" {'x' * (i % 5)}"))
    lines.insert(10, lines[3])                    # an exact duplicate
    lines.insert(20, (lines[5][0], "  " + lines[5][1].upper() + "  "))  # duplicate after normalising
    raw = tmp_path / "SMSSpamCollection"
    raw.write_text("".join(f"{label}\t{text}\n" for label, text in lines), encoding="utf-8")

    # The Sprint 1 rule from ml/train.py: hash of lowercased, whitespace-collapsed text; first row wins.
    seen = {}
    for row, (label, text) in enumerate(lines, 1):
        digest = hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()
        seen.setdefault(digest, {"message_id": digest, "source_row": row, "label": label, "text": text.strip()})
    records = sorted(seen.values(), key=lambda r: r["message_id"])
    for i, r in enumerate(records):
        r["split"] = ("train", "train", "train", "validation", "test")[i % 5]
    registry = tmp_path / "public_messages.csv"
    with registry.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["message_id", "source_row", "label", "text", "split"])
        writer.writeheader()
        writer.writerows(records)
    baseline = tmp_path / "test_predictions.csv"
    baseline.write_text("message_id,spam_score\n" + "".join(
        f"{r['message_id']},{0.9 if r['label'] == 'spam' else 0.1}\n" for r in records if r["split"] == "test"))
    manifest = {"dataset_sha256": sha(raw), "processed_sha256": sha(registry), "raw_rows": len(lines),
                "clean_rows": len(records), "duplicate_rows": len(lines) - len(records),
                "conflicting_groups_removed": 0,
                "split_counts": dict(Counter(r["split"] for r in records)),
                "profiles": [{"profile_id": "protect", "threshold": 0.5,
                              "test": {"tp": 1, "fp": 0, "fn": 0, "tn": 1}}]}
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest))
    return {"raw": raw, "registry": registry, "manifest": manifest_path, "baseline": baseline,
            "records": records, "lines": lines, "tmp": tmp_path}


@pytest.fixture
def spark():
    from pyspark.sql import SparkSession
    session = (SparkSession.builder.master("local[2]").appName("lakehouse-test")
               .config("spark.ui.enabled", "false").config("spark.log.level", "ERROR").getOrCreate())
    yield session
    session.stop()


def run_job(corpus, run_id):
    return job.run(job.parse_args([
        "--raw", str(corpus["raw"]), "--registry", str(corpus["registry"]),
        "--manifest", str(corpus["manifest"]), "--baseline-predictions", str(corpus["baseline"]),
        "--lake-root", str(corpus["tmp"] / "lake"), "--evidence-root", str(corpus["tmp"] / "evidence"),
        "--run-id", run_id, "--partitions", "4"]))


def test_full_run_reconciles_and_trains(spark, corpus):
    summary = run_job(corpus, "ok")
    assert summary["status"] == "passed"
    assert all(check["passed"] for check in summary["checks"].values())
    layers = summary["layers"]
    assert layers["bronze/sms_raw"]["rows"] == len(corpus["lines"])
    assert layers["silver/messages"]["rows"] == len(corpus["records"])
    assert layers["gold/message_features"]["rows"] == len(corpus["records"])
    assert layers["silver/rejected"]["rows"] == 0
    # Template messages repeat, plus the two planted duplicates; Spark must drop exactly these.
    assert summary["silver_stats"]["duplicate_rows"] == len(corpus["lines"]) - len(corpus["records"]) > 2
    lr = summary["model"]["logistic_regression"]
    assert len(lr["grid"]) == len(job.LR_GRID)
    assert lr["test_auc_roc"] > 0.9            # the synthetic classes are easy to separate
    assert summary["model"]["naive_bayes"]["test_auc_roc"] > 0.9
    probes = {c["id"]: c for c in summary["modern_topic_probes"]["cases"]}
    assert probes["code-only"]["decision"] == "review"
    assert not any(c["reviewed"] > c["n"] for c in lr["slices"])
    assert {q["id"] for q in summary["sql"]} >= {"q1_spam_vs_ham_profile", "q5_agreement_with_browser_model"}
    assert all("[number]" in s["text_masked"] or s["label"] == "ham" for s in summary["sample_predictions"])
    evidence = corpus["tmp"] / "evidence" / "ok"
    assert (evidence / "summary.md").read_text().startswith("# Sprint 4 Spark run ok")
    assert (Path(summary["model_path"]) / "metadata").exists()


def test_registry_drift_fails_the_run(spark, corpus):
    rows = list(csv.DictReader(corpus["registry"].open(encoding="utf-8")))
    with corpus["registry"].open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows[1:])             # one cleaned message no longer has a split
    with pytest.raises(SystemExit, match="reconciliation failed"):
        run_job(corpus, "drift")
    summary = json.loads((corpus["tmp"] / "evidence" / "drift" / "run_summary.json").read_text())
    assert summary["status"] == "failed"
    assert summary["checks"]["cleaned_not_in_registry"]["observed"] == 1
    assert not summary["checks"]["registry_csv_sha256"]["passed"]


def test_existing_run_is_never_overwritten(spark, corpus):
    (corpus["tmp"] / "lake" / "taken").mkdir(parents=True)
    with pytest.raises(SystemExit, match="already exists"):
        run_job(corpus, "taken")
