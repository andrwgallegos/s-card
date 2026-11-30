"""Sprint 4: Bronze/Silver/Gold lakehouse, Spark SQL and a Spark ML spam model.

One spark-submit run does the whole flow on the Compose Spark cluster:

  Bronze  raw UCI SMS lines + the frozen split registry, stored as ingested (Parquet)
  Silver  validated, whitespace-normalised, deduplicated messages JOINED to the registry
  Gold    model-ready feature table + aggregated summaries (label x split, token spam rates)
  SQL     Spark SQL questions over Gold and over the model's test predictions
  ML      TF-IDF + structural features -> LogisticRegression, tuned on validation,
          scored once on test; Naive Bayes trained alongside for comparison

Run it (see docker-compose.spark.yml for starting the cluster):

  docker compose -f docker-compose.yml -f docker-compose.spark.yml exec spark-master \\
    /opt/spark/bin/spark-submit --master spark://spark-master:7077 \\
    /scard/processing/spark_lakehouse.py

Outputs: Parquet layers and the saved model under data/lake/<run_id>/ (gitignored) and
evidence under evidence/sprint4/<run_id>/ (run_summary.json, summary.md, executors.json).
Silver must reconcile exactly with the Sprint 1 manifest or the run is marked failed.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lakehouse_common as common

NUMERIC_FEATURES = ["char_count", "word_count", "digit_ratio", "upper_ratio",
                    "exclamation_count", "has_url", "has_long_number", "has_currency"]
LR_GRID = [(reg, weighted) for reg in (0.001, 0.01, 0.1) for weighted in (False, True)]


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--raw", default="/scard/data/raw/SMSSpamCollection")
    p.add_argument("--registry", default="/scard/data/processed/public_messages.csv")
    p.add_argument("--manifest", default="/scard/data/processed/manifest.json")
    p.add_argument("--baseline-predictions", default="/scard/data/processed/test_predictions.csv")
    p.add_argument("--lake-root", default="/scard/lake")
    p.add_argument("--evidence-root", default="/scard/evidence")
    p.add_argument("--run-id", default=None)
    p.add_argument("--partitions", type=int, default=8)
    p.add_argument("--hold-ui-seconds", type=int, default=0,
                   help="keep the job UI (port 4040) up this long before stopping, for screenshots")
    args = p.parse_args(argv)
    if not 2 <= args.partitions <= 64:
        raise SystemExit("--partitions must be between 2 and 64")
    return args


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ----------------------------------------------------------------------------- Bronze

def build_bronze(spark, raw_path, registry_path, ingested_at):
    """Raw lines exactly as they arrive, numbered like ml/train.py (1-based, blanks counted)."""
    from pyspark.sql import functions as F, types as T

    lines = spark.read.text(Path(raw_path).resolve().as_uri())
    numbered = lines.rdd.zipWithIndex().map(lambda pair: (pair[1] + 1, pair[0].value))
    schema = T.StructType([T.StructField("source_row", T.LongType(), False),
                           T.StructField("raw_line", T.StringType(), True)])
    parts = F.split(F.col("raw_line"), "\t", 2)
    sms_raw = (spark.createDataFrame(numbered, schema)
               .withColumn("label_raw", parts.getItem(0))
               .withColumn("text_raw", F.when(F.size(parts) == 2, parts.getItem(1)))
               .withColumn("source_file", F.lit(Path(raw_path).name))
               .withColumn("ingested_at", F.lit(ingested_at)))
    registry = (spark.read.option("header", True).option("multiLine", True)
                .option("quote", '"').option("escape", '"').option("mode", "FAILFAST")
                .csv(Path(registry_path).resolve().as_uri())
                .withColumn("ingested_at", F.lit(ingested_at)))
    expected = {"message_id", "source_row", "label", "text", "split", "ingested_at"}
    if set(registry.columns) != expected:
        raise ValueError(f"invalid_registry_columns:{sorted(registry.columns)}")
    return sms_raw, registry


# ----------------------------------------------------------------------------- Silver

def build_silver(bronze_sms, bronze_registry, partitions):
    """Validate, normalise and deduplicate like Sprint 1, then join the frozen split registry."""
    from pyspark.sql import functions as F, Window

    candidates = (bronze_sms
                  .filter(F.col("raw_line").isNotNull() & (F.length(F.trim("raw_line")) > 0))
                  .withColumn("text", F.regexp_replace("text_raw", r"^\s+|\s+$", ""))
                  .withColumn("text_norm", F.lower(F.trim(F.regexp_replace("text_raw", r"\s+", " "))))
                  .withColumn("reject_reason",
                              F.when(~F.col("label_raw").isin("ham", "spam"), F.lit("invalid_label"))
                              .when(F.col("text_raw").isNull() | (F.length("text_norm") == 0),
                                    F.lit("empty_text"))))
    rejected = candidates.filter(F.col("reject_reason").isNotNull())
    valid = (candidates.filter(F.col("reject_reason").isNull())
             .withColumnRenamed("label_raw", "label")
             .withColumn("message_id", F.sha2("text_norm", 256)))
    ranked = (valid
              .withColumn("occurrence",
                          F.row_number().over(Window.partitionBy("message_id").orderBy("source_row")))
              .withColumn("labels_in_group",
                          F.size(F.collect_set("label").over(Window.partitionBy("message_id"))))
              .cache())
    stats = ranked.agg(
        F.count("*").alias("valid_rows"),
        F.sum(F.when(F.col("occurrence") > 1, 1).otherwise(0)).alias("duplicate_rows"),
        F.sum(F.when((F.col("occurrence") == 1) & (F.col("labels_in_group") > 1), 1)
              .otherwise(0)).alias("conflicting_groups")).first().asDict()
    deduped = ranked.filter((F.col("occurrence") == 1) & (F.col("labels_in_group") == 1))

    registry = bronze_registry.select(
        "message_id", "split",
        F.col("source_row").cast("long").alias("registry_source_row"),
        F.col("text").alias("registry_text"), F.col("label").alias("registry_label"))
    joined = deduped.join(registry, "message_id", "inner")
    stats["cleaned_not_in_registry"] = deduped.join(registry, "message_id", "left_anti").count()
    stats["registry_not_in_cleaned"] = registry.join(deduped, "message_id", "left_anti").count()
    stats["registry_field_mismatches"] = joined.filter(
        (F.col("source_row") != F.col("registry_source_row"))
        | (F.col("text") != F.col("registry_text"))
        | (F.col("label") != F.col("registry_label"))).count()
    silver = (joined.select("message_id", "source_row", "label", "split", "text", "text_norm",
                            "source_file", "ingested_at")
              .repartition(partitions, "message_id"))
    return silver, rejected.select("source_row", "raw_line", "reject_reason"), stats


# ----------------------------------------------------------------------------- Gold

def build_gold(silver):
    """Model-ready features (one row per message) and two aggregated tables."""
    from pyspark.sql import functions as F

    text = F.col("text")
    letters = F.length(F.regexp_replace(text, "[^A-Za-z]", ""))
    features = silver.select(
        "message_id", "split", "label",
        F.when(F.col("label") == "spam", 1.0).otherwise(0.0).alias("label_index"),
        "text",
        F.length(text).alias("char_count"),
        F.size(F.split(F.col("text_norm"), " ")).alias("word_count"),
        (F.length(F.regexp_replace(text, "[^0-9]", "")) / F.length(text)).alias("digit_ratio"),
        (F.length(F.regexp_replace(text, "[^A-Z]", "")) / F.greatest(letters, F.lit(1))).alias("upper_ratio"),
        (F.length(text) - F.length(F.regexp_replace(text, "!", ""))).alias("exclamation_count"),
        text.rlike(r"(?i)(https?://|www\.|\.(com|co\.uk|net|org)\b)").alias("has_url"),
        text.rlike(r"\d{5,}").alias("has_long_number"),
        text.rlike("[£$€]").alias("has_currency"),
    )
    summary = (features.groupBy("split", "label").agg(
        F.count("*").alias("messages"),
        F.round(F.avg("char_count"), 2).alias("avg_chars"),
        F.round(F.avg("word_count"), 2).alias("avg_words"),
        F.round(F.avg(F.col("has_long_number").cast("int")), 4).alias("share_long_number"),
        F.round(F.avg(F.col("has_url").cast("int")), 4).alias("share_url"),
        F.round(F.avg(F.col("has_currency").cast("int")), 4).alias("share_currency"))
        .orderBy("split", "label"))
    # Token statistics come from the training split only, so nothing leaks from test.
    token_stats = (features.filter(F.col("split") == "train")
                   .select("label_index", F.explode(F.array_distinct(F.regexp_extract_all(
                       F.lower("text"), F.lit(common.SPARK_TOKEN_CAPTURE), 1))).alias("token"))
                   .groupBy("token").agg(F.count("*").alias("docs"),
                                         F.sum("label_index").cast("int").alias("spam_docs"))
                   .withColumn("spam_rate", F.col("spam_docs") / F.col("docs"))
                   .filter(F.col("docs") >= 3))
    return features, summary, token_stats


# ----------------------------------------------------------------------------- ML

def train_and_evaluate(spark, gold, manifest):
    """Fit features on train, tune LR on validation, score test once; NB for comparison."""
    from pyspark.ml import Pipeline, PipelineModel
    from pyspark.ml.classification import LogisticRegression, NaiveBayes
    from pyspark.ml.evaluation import BinaryClassificationEvaluator
    from pyspark.ml.feature import (CountVectorizer, IDF, NGram, RegexTokenizer, SQLTransformer,
                                    StandardScaler, VectorAssembler)
    from pyspark.ml.functions import vector_to_array
    from pyspark.sql import functions as F

    data = gold.select("message_id", "split", "label", "label_index", "text",
                       *[F.col(c).cast("double").alias(c) for c in NUMERIC_FEATURES])
    counts = {r["label"]: r["count"] for r in data.filter(F.col("split") == "train")
              .groupBy("label").count().collect()}
    weights = common.class_weights(counts.get("spam", 0), counts.get("ham", 0))
    data = data.withColumn("class_weight", F.when(F.col("label_index") == 1.0, weights["spam"])
                           .otherwise(weights["ham"]))

    feature_pipeline = Pipeline(stages=[
        RegexTokenizer(inputCol="text", outputCol="tokens", pattern=common.SPARK_TOKEN_REGEX,
                       gaps=False, toLowercase=True),
        CountVectorizer(inputCol="tokens", outputCol="tf", minDF=2.0, vocabSize=12000),
        IDF(inputCol="tf", outputCol="tfidf"),
        # Character triples share evidence across spelling and vocabulary variants.
        RegexTokenizer(inputCol="text", outputCol="characters", pattern="(?s).", gaps=False),
        NGram(n=3, inputCol="characters", outputCol="triples"),
        CountVectorizer(inputCol="triples", outputCol="char_tf", binary=True, minDF=3.0, vocabSize=8000),
        IDF(inputCol="char_tf", outputCol="char_tfidf"),
        VectorAssembler(inputCols=NUMERIC_FEATURES, outputCol="numeric_raw"),
        StandardScaler(inputCol="numeric_raw", outputCol="numeric", withMean=False, withStd=True),
        VectorAssembler(inputCols=["tfidf", "char_tfidf", "numeric"], outputCol="features"),
    ])
    train = data.filter(F.col("split") == "train")
    feature_model = feature_pipeline.fit(train)
    featurized = {split: feature_model.transform(data.filter(F.col("split") == split)).cache()
                  for split in ("train", "validation", "test")}
    vocabulary = len(feature_model.stages[1].vocabulary)

    auc_pr = BinaryClassificationEvaluator(labelCol="label_index", metricName="areaUnderPR")
    auc_roc = BinaryClassificationEvaluator(labelCol="label_index", metricName="areaUnderROC")
    grid, best = [], None
    for reg, weighted in LR_GRID:
        lr = LogisticRegression(featuresCol="features", labelCol="label_index", maxIter=200,
                                regParam=reg, elasticNetParam=0.0, standardization=False)
        if weighted:
            lr.setWeightCol("class_weight")
        model = lr.fit(featurized["train"])
        scored = model.transform(featurized["validation"])
        row = {"reg_param": reg, "class_weighted": weighted,
               "validation_auc_pr": auc_pr.evaluate(scored), "validation_auc_roc": auc_roc.evaluate(scored),
               "iterations": model.summary.totalIterations}
        grid.append(row)
        if best is None or row["validation_auc_pr"] > best[0]["validation_auc_pr"]:
            best = (row, model)
    best_row, best_lr = best

    def probabilities(model, frame):
        return model.transform(frame).withColumn("spam_probability", vector_to_array("probability")[1])

    valid_rows = probabilities(best_lr, featurized["validation"]).select("label_index", "spam_probability").collect()
    v_labels = [int(r["label_index"]) for r in valid_rows]
    v_scores = [float(r["spam_probability"]) for r in valid_rows]
    profiles = [common.threshold_report(profile, v_labels, v_scores) for profile in common.PROFILES]

    # Preserve raw scores for evaluation while exposing a separate user decision.
    # A string of digits alone lacks the context needed to interpret its purpose.
    policy = SQLTransformer(statement=r"""
        SELECT *, CASE
          WHEN trim(text) RLIKE r'^\p{Nd}+$' THEN 'review'
          WHEN prediction = 0 AND CAST(has_url AS INT) = 0 AND NOT (text RLIKE r'\p{Nd}')
           AND text RLIKE r'(?i)\b(customer service|account|billing|security|payroll)\b'
           AND text RLIKE r'(?i)\b(announcement|notice|alert|notification|suspended|on hold)\b'
          THEN 'review'
          WHEN prediction = 1 THEN 'spam' ELSE 'ham' END AS review_decision
        FROM __THIS__
    """)
    test_scored = policy.transform(probabilities(best_lr, featurized["test"])).cache()
    test_rows = test_scored.select("label_index", "spam_probability", "text", "has_url", "review_decision").collect()

    def row_metrics(rows, threshold=0.5):
        return common.metrics_at([int(r["label_index"]) for r in rows],
                                 [float(r["spam_probability"]) for r in rows], threshold)

    covered = [r for r in test_rows if r["review_decision"] != "review"]
    reviewed = len(test_rows) - len(covered)
    for profile in profiles:
        profile["test"] = row_metrics(test_rows, profile["threshold"])
        profile["test_intervals_95"] = common.operating_intervals(profile["test"])
    cohorts = {
        "No digits or detected URL": [r for r in test_rows if not r["has_url"] and
                                      not any(c.isdecimal() for c in r["text"])],
        "Digits only": [r for r in test_rows if r["text"].strip().isdecimal()],
    }
    slices = [{"name": name, "n": len(rows),
               "reviewed": sum(r["review_decision"] == "review" for r in rows),
               "metrics": row_metrics(rows)} for name, rows in cohorts.items()]
    lr_result = {"model": "LogisticRegression (word and character-trigram TF-IDF + 8 structural features)",
                 "selected": best_row, "grid": grid, "vocabulary_size": vocabulary,
                 "character_vocabulary_size": len(feature_model.stages[5].vocabulary),
                 "class_weights": weights,
                 "test_auc_roc": auc_roc.evaluate(test_scored), "test_auc_pr": auc_pr.evaluate(test_scored),
                 "test_at_0_5": row_metrics(test_rows), "profiles": profiles, "slices": slices,
                 "test_intervals_95": common.operating_intervals(row_metrics(test_rows)),
                 "policy": {"total": len(test_rows), "reviewed": reviewed,
                            "reviewed_spam": sum(r["label_index"] == 1 for r in test_rows if r["review_decision"] == "review"),
                            "covered_metrics": row_metrics(covered)}}

    # NaiveBayes rawPrediction holds unnormalised log-likelihoods, so rank by probability.
    nb = NaiveBayes(featuresCol="tf", labelCol="label_index", modelType="multinomial", smoothing=1.0)
    nb_scored = probabilities(nb.fit(featurized["train"]), featurized["test"])
    nb_rows = nb_scored.select("label_index", "spam_probability").collect()
    nb_roc = BinaryClassificationEvaluator(labelCol="label_index", rawPredictionCol="probability",
                                           metricName="areaUnderROC")
    nb_pr = BinaryClassificationEvaluator(labelCol="label_index", rawPredictionCol="probability",
                                          metricName="areaUnderPR")
    nb_result = {"model": "NaiveBayes (multinomial, term counts)",
                 "test_auc_roc": nb_roc.evaluate(nb_scored), "test_auc_pr": nb_pr.evaluate(nb_scored),
                 "test_at_0_5": common.metrics_at([int(r["label_index"]) for r in nb_rows],
                                                  [float(r["spam_probability"]) for r in nb_rows], 0.5)}

    baseline = {p["profile_id"]: p for p in manifest.get("profiles", [])}
    predictions = (test_scored
                   .withColumn("predicted_spam", (F.col("spam_probability") >= 0.5).cast("int"))
                   .withColumn("outcome", F.when((F.col("label_index") == 1) & (F.col("predicted_spam") == 1), "true_positive")
                               .when((F.col("label_index") == 1), "false_negative")
                               .when(F.col("predicted_spam") == 1, "false_positive")
                               .otherwise("true_negative"))
                   .select("message_id", "label", "label_index", "text", "char_count",
                           "spam_probability", "predicted_spam", "outcome", "review_decision"))
    pipeline_model = PipelineModel(stages=[*feature_model.stages, best_lr, policy])
    return {"logistic_regression": lr_result, "naive_bayes": nb_result,
            "sprint1_browser_baseline": {k: common.confusion_metrics(*(v["test"][m] for m in ("tp", "fp", "fn", "tn")))
                                         for k, v in baseline.items() if v.get("test")},
            "split_sizes": {k: v.count() for k, v in featurized.items()}}, predictions, pipeline_model, baseline


# ----------------------------------------------------------------------------- evidence

def score_probes(spark, model):
    from pyspark.ml.functions import vector_to_array
    from pyspark.sql import functions as F

    probe_path = Path(__file__).with_name("modern_sms_probes.json")
    probes = json.loads(probe_path.read_text(encoding="utf-8"))
    # Scoring uses only text and the structural features derived from it.
    # build_gold requires a nominal dataset label, unused by model.transform().
    inputs = spark.createDataFrame([(c["id"], c["text"]) for c in probes["cases"]], ["message_id", "text"])
    inputs = (inputs.withColumn("text_norm", F.lower(F.trim(F.regexp_replace("text", r"\s+", " "))))
              .withColumn("split", F.lit("probe")).withColumn("label", F.lit("unlabeled")))
    features, _, _ = build_gold(inputs)
    scores = {r["message_id"]: r for r in model.transform(features)
              .select("message_id", "review_decision", vector_to_array("probability")[1].alias("score")).collect()}
    for case in probes["cases"]:
        row = scores[case["id"]]
        case.update({"decision": row["review_decision"], "raw_score": row["score"],
                     "matches_scenario": row["review_decision"] == case["expected_action"]})
    probes["input_sha256"] = sha256_file(probe_path)
    return probes


def partition_hosts(frame):
    """Run inside executor tasks: which container processed each partition."""
    def observe(index, rows):
        import socket
        yield {"partition": index, "executor_host": socket.gethostname(), "rows": sum(1 for _ in rows)}
    return frame.rdd.mapPartitionsWithIndex(observe).collect()


def fetch_json(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return json.load(response)
    except Exception as error:  # evidence only; never fail the job over a UI call
        return {"error": f"{type(error).__name__}: {error}"}


def cluster_evidence(spark, master_ui):
    sc = spark.sparkContext
    executors = fetch_json(f"{sc.uiWebUrl}/api/v1/applications/{sc.applicationId}/executors")
    master = fetch_json(f"{master_ui}/json/") if master_ui else {}
    jobs = fetch_json(f"{sc.uiWebUrl}/api/v1/applications/{sc.applicationId}/jobs")
    summary = [{"executor_id": e.get("id"), "host_port": e.get("hostPort"), "cores": e.get("totalCores"),
                "completed_tasks": e.get("completedTasks"), "failed_tasks": e.get("failedTasks"),
                "task_time_ms": e.get("totalDuration")}
               for e in executors] if isinstance(executors, list) else executors
    workers = [{"host": w.get("host"), "cores": w.get("cores"), "memory_mb": w.get("memory"),
                "state": w.get("state")} for w in master.get("workers", [])] if isinstance(master, dict) else []
    return {"master": sc.master, "application_id": sc.applicationId, "spark_version": spark.version,
            "default_parallelism": sc.defaultParallelism, "workers": workers, "executors": summary,
            "jobs_run": len(jobs) if isinstance(jobs, list) else jobs}, executors


def layer_info(spark, path, frame=None):
    frame = frame if frame is not None else spark.read.parquet(Path(path).as_uri())
    files = [f for f in Path(path).rglob("*.parquet")]
    return {"path": str(path), "rows": frame.count(), "parquet_files": len(files),
            "bytes": sum(f.stat().st_size for f in files)}


def write_markdown(summary, path):
    c = common
    out = [f"# Sprint 4 Spark run {summary['run_id']}\n",
           f"Status: **{summary['status']}**. Master `{summary['cluster']['master']}`, "
           f"Spark {summary['cluster']['spark_version']}, application `{summary['cluster']['application_id']}`.\n",
           "## Lakehouse layers\n",
           c.markdown_table([{"layer": k.split("/")[0], "table": k.split("/")[1], "rows": v["rows"],
                              "parquet_files": v["parquet_files"], "bytes": v["bytes"]}
                             for k, v in summary["layers"].items()]),
           "\n## Reconciliation with the Sprint 1 manifest\n",
           c.markdown_table([{"check": k, **v} for k, v in summary["checks"].items()]),
           "\n## Executors\n", c.markdown_table(summary["cluster"]["executors"])
           if isinstance(summary["cluster"]["executors"], list) else str(summary["cluster"]["executors"]),
           "\n## Partitions processed per executor host (Gold features)\n",
           c.markdown_table(summary["partition_hosts"]),
           "\n## Spark SQL\n"]
    for q in summary["sql"]:
        out += [f"### {q['id']}: {q['question']}\n", "```sql\n" + q["sql"].strip() + "\n```\n",
                c.markdown_table(q["rows"]), ""]
    ml = summary["model"]
    lr = ml["logistic_regression"]
    out += ["## Spark ML\n", "### Validation grid (LogisticRegression)\n", c.markdown_table(lr["grid"]),
            f"\nSelected: regParam={lr['selected']['reg_param']}, class_weighted={lr['selected']['class_weighted']}; "
            f"vocabulary {lr['vocabulary_size']} tokens.\n",
            "\n### Held-out test results\n"]
    rows = []
    for name, model in (("Spark LR @0.5", lr["test_at_0_5"]), ("Spark NB @0.5", ml["naive_bayes"]["test_at_0_5"])):
        rows.append({"model": name, **{k: round(v, 4) if isinstance(v, float) else v for k, v in model.items()}})
    for p in lr["profiles"]:
        rows.append({"model": f"Spark LR {p['profile_id']} (t={p['threshold']:.3f})",
                     **{k: round(v, 4) if isinstance(v, float) else v for k, v in p["test"].items()}})
    for name, m in ml["sprint1_browser_baseline"].items():
        if m:
            rows.append({"model": f"Sprint 1 browser LR {name}",
                         **{k: round(v, 4) if isinstance(v, float) else v for k, v in m.items()}})
    out += [c.markdown_table(rows),
            f"\nTest AUC-ROC: LR {lr['test_auc_roc']:.4f}, NB {ml['naive_bayes']['test_auc_roc']:.4f}. "
            f"Test AUC-PR: LR {lr['test_auc_pr']:.4f}, NB {ml['naive_bayes']['test_auc_pr']:.4f}.\n",
            "\n### Sample test predictions (contacts masked)\n", c.markdown_table(summary["sample_predictions"]),
            "\n### Post-review slices at the fixed 0.5 cutoff\n",
            c.markdown_table([{"slice": s["name"], "rows": s["n"], "sent_for_review": s["reviewed"],
                               **s["metrics"]} for s in lr["slices"]]),
            "\n### Project-authored probes\n", summary["modern_topic_probes"]["scope"],
            c.markdown_table([{"id": p["id"], "expected": p["expected_action"], "decision": p["decision"]}
                              for p in summary["modern_topic_probes"]["cases"]]),
            "\n## Timings (seconds)\n", c.markdown_table([{"phase": k, "seconds": v} for k, v in summary["timings"].items()])]
    Path(path).write_text("\n".join(out), encoding="utf-8")


# ----------------------------------------------------------------------------- main

def run(args):
    from pyspark.sql import SparkSession, functions as F

    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lake = Path(args.lake_root) / run_id
    evidence = Path(args.evidence_root) / run_id
    if lake.exists() or evidence.exists():
        raise SystemExit(f"run {run_id} already exists; use a new --run-id")
    evidence.mkdir(parents=True)
    manifest = json.loads(Path(args.manifest).read_text()) if Path(args.manifest).exists() else {}
    ingested_at = datetime.now(timezone.utc).isoformat()
    timings, started = {}, time.perf_counter()

    def mark(phase, since):
        timings[phase] = round(time.perf_counter() - since, 3)
        return time.perf_counter()

    spark = (SparkSession.builder.appName(f"S-Card Sprint 4 lakehouse {run_id}")
             .config("spark.sql.shuffle.partitions", args.partitions)
             .config("spark.default.parallelism", args.partitions)
             .config("spark.log.level", "WARN")
             .getOrCreate())
    spark.sparkContext.addPyFile(str(Path(__file__).with_name("lakehouse_common.py")))
    spark.sparkContext.setLogLevel("WARN")
    try:
        t = time.perf_counter()
        bronze_sms, bronze_registry = build_bronze(spark, args.raw, args.registry, ingested_at)
        layers = {}
        for name, frame in (("bronze/sms_raw", bronze_sms), ("bronze/split_registry", bronze_registry)):
            frame.write.mode("errorifexists").parquet((lake / name).as_uri())
            layers[name] = layer_info(spark, lake / name)
        t = mark("bronze", t)

        bronze_sms = spark.read.parquet((lake / "bronze/sms_raw").as_uri())
        bronze_registry = spark.read.parquet((lake / "bronze/split_registry").as_uri())
        silver, rejected, silver_stats = build_silver(bronze_sms, bronze_registry, args.partitions)
        silver.write.mode("errorifexists").partitionBy("split").parquet((lake / "silver/messages").as_uri())
        rejected.write.mode("errorifexists").parquet((lake / "silver/rejected").as_uri())
        layers["silver/messages"] = layer_info(spark, lake / "silver/messages")
        layers["silver/rejected"] = layer_info(spark, lake / "silver/rejected")
        t = mark("silver", t)

        silver = spark.read.parquet((lake / "silver/messages").as_uri()).repartition(args.partitions, "message_id")
        expected = {
            "raw_file_sha256": (manifest.get("dataset_sha256"), sha256_file(args.raw)),
            "registry_csv_sha256": (manifest.get("processed_sha256"), sha256_file(args.registry)),
            "raw_rows": (manifest.get("raw_rows"), silver_stats["valid_rows"]),
            "duplicate_rows_removed": (manifest.get("duplicate_rows"), silver_stats["duplicate_rows"]),
            "conflicting_groups_removed": (manifest.get("conflicting_groups_removed"), silver_stats["conflicting_groups"]),
            "silver_rows": (manifest.get("clean_rows"), layers["silver/messages"]["rows"]),
            "cleaned_not_in_registry": (0, silver_stats["cleaned_not_in_registry"]),
            "registry_not_in_cleaned": (0, silver_stats["registry_not_in_cleaned"]),
            "registry_field_mismatches": (0, silver_stats["registry_field_mismatches"]),
            "rejected_rows": (0, layers["silver/rejected"]["rows"]),
            "split_counts": (manifest.get("split_counts"), {r["split"]: r["count"] for r in silver.groupBy("split").count().collect()}),
        }
        if manifest.get("predictions_sha256"):
            expected["browser_predictions_sha256"] = (manifest["predictions_sha256"],
                                                       sha256_file(args.baseline_predictions))
        checks = {k: {"expected": e, "observed": o, "passed": e == o} for k, (e, o) in expected.items()}
        status = "passed" if all(c["passed"] for c in checks.values()) else "failed"

        if status != "passed":
            failure = {"run_id": run_id, "status": status, "checks": checks, "layers": layers}
            (evidence / "run_summary.json").write_text(json.dumps(failure, indent=2) + "\n")
            raise SystemExit("reconciliation failed; see " + str(evidence / "run_summary.json"))

        features, gold_summary, token_stats = build_gold(silver)
        features.write.mode("errorifexists").partitionBy("split").parquet((lake / "gold/message_features").as_uri())
        gold_summary.coalesce(1).write.mode("errorifexists").parquet((lake / "gold/label_split_summary").as_uri())
        token_stats.write.mode("errorifexists").parquet((lake / "gold/token_stats").as_uri())
        for name in ("gold/message_features", "gold/label_split_summary", "gold/token_stats"):
            layers[name] = layer_info(spark, lake / name)
        t = mark("gold", t)

        gold = spark.read.parquet((lake / "gold/message_features").as_uri()).repartition(args.partitions, "message_id").cache()
        hosts = partition_hosts(gold)
        gold.createOrReplaceTempView("gold_message_features")
        spark.read.parquet((lake / "gold/token_stats").as_uri()).createOrReplaceTempView("gold_token_stats")
        sql = [{"id": qid, "question": question, "sql": text,
                "rows": [r.asDict() for r in spark.sql(text).collect()]}
               for qid, question, text in common.SQL_QUESTIONS]
        t = mark("spark_sql_gold", t)

        model_results, predictions, pipeline_model, baseline = train_and_evaluate(spark, gold, manifest)
        pipeline_model.write().save(str(lake / "model/spark_lr_v2"))
        probes = score_probes(spark, pipeline_model)
        predictions.write.mode("errorifexists").parquet((lake / "predictions/test").as_uri())
        layers["predictions/test"] = layer_info(spark, lake / "predictions/test")
        t = mark("spark_ml", t)

        spark.read.parquet((lake / "predictions/test").as_uri()).createOrReplaceTempView("test_predictions")
        protect_threshold = baseline.get("protect", {}).get("threshold", 0.5)
        (spark.read.option("header", True).csv(Path(args.baseline_predictions).resolve().as_uri())
         .select("message_id", F.col("spam_score").cast("double").alias("spam_score"))
         .withColumn("baseline_spam", (F.col("spam_score") >= protect_threshold).cast("int"))
         .createOrReplaceTempView("baseline_predictions"))
        sql += [{"id": qid, "question": question, "sql": text,
                 "rows": [r.asDict() for r in spark.sql(text).collect()]}
                for qid, question, text in common.SQL_MODEL_QUESTIONS]
        samples = []
        for outcome in ("true_positive", "false_negative", "false_positive", "true_negative"):
            for r in (spark.table("test_predictions").filter(F.col("outcome") == outcome)
                      .orderBy("message_id").limit(3).collect()):
                samples.append({"message_id": r["message_id"][:12], "label": r["label"],
                                "spam_probability": round(r["spam_probability"], 4),
                                "predicted": "spam" if r["predicted_spam"] else "ham", "outcome": outcome,
                                "review_decision": r["review_decision"],
                                "text_masked": common.mask_contacts(r["text"])[:110]})
        t = mark("spark_sql_predictions", t)

        cluster, executors_raw = cluster_evidence(spark, os.environ.get("SCARD_SPARK_MASTER_UI", "http://spark-master:8080"))
        timings["total"] = round(time.perf_counter() - started, 3)
        summary = {"run_id": run_id, "status": status, "ingested_at": ingested_at, "cluster": cluster,
                   "partition_hosts": hosts, "layers": layers, "silver_stats": silver_stats, "checks": checks,
                   "sql": sql, "model": model_results, "sample_predictions": samples,
                   "modern_topic_probes": probes, "timings": timings,
                   "inputs": {"raw": args.raw, "registry": args.registry, "manifest": args.manifest,
                              "baseline_predictions": args.baseline_predictions},
                   "lake": str(lake), "model_path": str(lake / "model/spark_lr_v2")}
        (evidence / "run_summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
        (evidence / "executors.json").write_text(json.dumps(executors_raw, indent=2, default=str) + "\n")
        write_markdown(summary, evidence / "summary.md")
        print(json.dumps({"run_id": run_id, "status": status, "timings": timings,
                          "test": model_results["logistic_regression"]["test_at_0_5"]}, indent=2))
        if args.hold_ui_seconds:
            print(f"Holding the job UI for {args.hold_ui_seconds}s at {spark.sparkContext.uiWebUrl}")
            time.sleep(args.hold_ui_seconds)
        return summary
    finally:
        spark.stop()


if __name__ == "__main__":
    run(parse_args())
