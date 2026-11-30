"""Export the saved Spark LR pipeline for local inference in a browser."""
import argparse
import json
from pathlib import Path

from spark_lakehouse import NUMERIC_FEATURES


def export(spark, lake, run_path, model_path, fixtures_path):
    from pyspark.ml import PipelineModel

    run = json.loads(run_path.read_text(encoding="utf-8"))
    if run["run_id"] != lake.name:
        raise ValueError("The saved lake and run ID must match")
    if run["status"] != "passed" or not all(c["passed"] for c in run["checks"].values()):
        raise ValueError("Export requires a successfully reconciled run")
    stages = PipelineModel.load(str(lake / "model" / "spark_lr_v2")).stages
    expected = ["RegexTokenizer", "CountVectorizerModel", "IDFModel", "RegexTokenizer", "NGram",
                "CountVectorizerModel", "IDFModel", "VectorAssembler", "StandardScalerModel",
                "VectorAssembler", "LogisticRegressionModel", "SQLTransformer"]
    if [type(stage).__name__ for stage in stages] != expected or stages[7].getInputCols() != NUMERIC_FEATURES:
        raise ValueError("Unsupported Spark feature pipeline")
    weights = stages[10].coefficients
    words, triples = stages[1].vocabulary, stages[5].vocabulary
    word_idf, triple_idf = stages[2].idf.toArray(), stages[6].idf.toArray()
    offset = len(words) + len(triples)
    if len(weights) != offset + len(NUMERIC_FEATURES):
        raise ValueError("Feature vector dimensions differ")
    # Multiplying fixed IDF and standard-deviation factors into each LR coefficient
    # gives the same linear prediction without shipping a JVM or fitting a new model.
    artifact = {
        "format": "scard-spark-lr-v2", "run_id": run["run_id"], "spark_version": run["cluster"]["spark_version"],
        "intercept": stages[10].intercept, "threshold": stages[10].getThreshold(),
        "words": {term: float(weights[i] * word_idf[i]) for i, term in enumerate(words)},
        "triples": {term: float(weights[i + len(words)] * triple_idf[i]) for i, term in enumerate(triples)},
        "numeric": {name: (float(weights[i + offset] / sd) if sd else 0.0)
                    for i, (name, sd) in enumerate(zip(NUMERIC_FEATURES, stages[8].std))},
    }
    rows = (spark.read.parquet(str(lake / "predictions" / "test"))
            .select("message_id", "spam_probability", "review_decision").orderBy("message_id").collect())
    if len(rows) != run["model"]["split_sizes"]["test"] or len({r[0] for r in rows}) != len(rows):
        raise ValueError("Held-out prediction count differs from run record")
    if artifact["threshold"] != 0.5:
        raise ValueError("The exported policy requires the fixed 0.5 operating point")
    model_path.write_text(json.dumps(artifact, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n")
    fixtures_path.write_text(json.dumps({"run_id": run["run_id"], "rows": [list(r) for r in rows]},
                                       separators=(",", ":"), allow_nan=False) + "\n")


if __name__ == "__main__":
    from pyspark.sql import SparkSession

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("lake", "run_summary", "browser_model", "parity_vectors"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    session = SparkSession.builder.appName("S-Card Spark browser export").getOrCreate()
    try:
        export(session, args.lake.resolve(), args.run_summary, args.browser_model, args.parity_vectors)
    finally:
        session.stop()
