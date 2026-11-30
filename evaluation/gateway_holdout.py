"""Evaluate frozen classifiers on a deterministic later collection of known phishing texts.

Run from the repository root. The source CSV stays local. The output contains counts only.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://github.com/wspr-ncsu/sms-phishing/blob/a4f18cedc9909cbf8234eea3c2028080a1e95cd4/phishing_messages.csv"
SOURCE_SHA256 = "d125c394af792faeb2b71b3f7100cad3b4cece02aff78cb4ec1fb9e7db90f230"
SAMPLE_SIZE = 1024


def normalized(text):
    return " ".join(text.lower().split())


def sample_messages(source):
    if hashlib.sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("Source bytes differ from the pinned research release")
    with (ROOT / "data/processed/public_messages.csv").open(encoding="utf-8") as handle:
        excluded = {normalized(row["text"]) for row in csv.DictReader(handle)}
    unique = {}
    years = set()
    with source.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        if header[:4] != ["messageID", "objectID", "destination number", "message"]:
            raise ValueError("Unexpected gateway CSV schema")
        raw = 0
        overlaps = set()
        for row in reader:
            raw += 1
            # The pinned release has seven fields per row and six header labels.
            # Message is field four. Field five is unlabelled; field six is the epoch.
            if len(row) != 7:
                raise ValueError("Unexpected field count in source")
            year = datetime.fromtimestamp(float(row[5]), timezone.utc).year
            if year not in (2022, 2023):
                continue
            years.add(year)
            key = normalized(row[3])
            if key in excluded:
                overlaps.add(key)
            elif key:
                digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
                unique.setdefault(digest, row[3])
    ids = sorted(unique)[:SAMPLE_SIZE]
    stats = {"source_url": SOURCE, "source_sha256": SOURCE_SHA256, "source_rows": raw,
             "observed_years_utc": sorted(years), "eligible_unique": len(unique),
             "unique_uci_exact_overlaps_excluded": len(overlaps), "sample_n": len(ids),
             "sample_ids_sha256": hashlib.sha256("\n".join(ids).encode()).hexdigest(),
             "selection": "First 1,024 SHA-256 IDs of lowercased whitespace-normalized text sorted lexically; first observed original per ID; no language filter."}
    return stats, [(key, unique[key]) for key in ids]


def spark_decisions(examples, model_path):
    from pyspark.ml import PipelineModel
    from pyspark.sql import SparkSession, functions as F

    sys.path.insert(0, str(ROOT / "processing"))
    from spark_lakehouse import build_gold
    spark = (SparkSession.builder.appName("S-Card external holdout")
             .config("spark.ui.enabled", "false").getOrCreate())
    try:
        inputs = spark.createDataFrame(examples, ["message_id", "text"])
        inputs = (inputs.withColumn("text_norm", F.lower(F.trim(F.regexp_replace("text", r"\s+", " "))))
                  .withColumn("label", F.lit("unlabeled")).withColumn("split", F.lit("external")))
        features, _, _ = build_gold(inputs)
        decisions = PipelineModel.load(str(model_path.resolve())).transform(features)
        return {row["review_decision"]: row["count"] for row in decisions.groupBy("review_decision").count().collect()}
    finally:
        spark.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--spark-model", type=Path, help="Spark v2 PipelineModel from a completed Sprint 4 run")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result, sample = sample_messages(args.source)
    browser = subprocess.run(["node", str(ROOT / "evaluation/score_gateway_browser.mjs")],
                             input=json.dumps([text for _, text in sample]), text=True,
                             capture_output=True, check=True)
    result["browser"] = json.loads(browser.stdout)
    if args.spark_model:
        result["spark_at_0_5_with_review"] = spark_decisions(sample, args.spark_model)
    result["scope"] = ("Positive-only SMS phishing from public gateways, sampled by unique wording. "
                       "No benign comparison, precision, false alarm rate or prevalence estimate. "
                       "Counts describe this sample and include all languages in the source.")
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
