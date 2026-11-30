"""Build the browser's small, read-only Spark results snapshot from two successful runs."""
import argparse
import hashlib
import json
from pathlib import Path


def export(run_path, original_path):
    current, original = [json.loads(p.read_text(encoding="utf-8")) for p in (run_path, original_path)]
    for run in (current, original):
        if run["status"] != "passed" or not run["checks"] or not all(c["passed"] for c in run["checks"].values()):
            raise ValueError("Cannot publish a run with failed or absent source checks")
    if current["checks"]["registry_csv_sha256"]["observed"] != original["checks"]["registry_csv_sha256"]["observed"]:
        raise ValueError("Comparison needs the same frozen split registry")
    lr = current["model"]["logistic_regression"]
    cluster = current["cluster"]
    return {
        "source": f"evidence/sprint4/{current['run_id']}/run_summary.json",
        "source_sha256": hashlib.sha256(run_path.read_bytes()).hexdigest(),
        "run_id": current["run_id"],
        "execution_mode": cluster["master"],
        "spark_version": cluster["spark_version"],
        "corpus": "UCI SMS Spam Collection (2011), deduplicated historical English messages",
        "split_sizes": current["model"]["split_sizes"],
        "model": lr["model"],
        "default_metrics": lr["test_at_0_5"],
        "default_intervals_95": lr["test_intervals_95"],
        "auc_roc": lr["test_auc_roc"],
        "auc_pr": lr["test_auc_pr"],
        "profiles": lr["profiles"],
        "slices": lr["slices"],
        "policy": lr["policy"],
        "checks": {key: value["passed"] for key, value in current["checks"].items()},
        "sample_predictions": current["sample_predictions"],
        "sql": current["sql"],
        "modern_topic_probes": current["modern_topic_probes"],
        "baseline": {"run_id": original["run_id"],
                     "default_metrics": original["model"]["logistic_regression"]["test_at_0_5"]},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(export(args.run, args.original), indent=2) + "\n", encoding="utf-8")
