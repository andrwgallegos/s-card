"""Spark counterpart of the public-SMS batch preparation demonstration.

Run with spark-submit on the provided standalone cluster; see processing/README.md.
This file's presence is not evidence that a Spark cluster job has executed.
Input and output local paths must be mounted at the same locations on all nodes.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import partitioned_prepare as local_job

SQL_DISTRIBUTION = """SELECT split, label, COUNT(*) AS messages,
    ROUND(AVG(character_count), 2) AS average_characters
    FROM sms_processed GROUP BY split, label ORDER BY split, label"""
SQL_TRAINING = """SELECT label, COUNT(*) AS eligible_messages,
    SUM(character_count) AS total_characters
    FROM sms_processed WHERE training_eligible = true GROUP BY label ORDER BY label"""


def observe_partition(index, records):
    """This function runs inside executor Python tasks, not on the driver."""
    import os
    import socket
    count = sum(1 for _ in records)
    yield {"spark_partition": index, "executor_host": socket.gethostname(),
           "python_worker_pid": os.getpid(), "rows": count}


def run(input_path, source_manifest, output_path, partitions=4):
    # Import lazily so syntax and argument tests do not require a local Spark install.
    from pyspark.sql import SparkSession, functions as F, types as T

    if not 2 <= partitions <= 64:
        raise ValueError("partitions_must_be_between_2_and_64")
    input_path, source_manifest, output_path = Path(input_path), Path(source_manifest), Path(output_path)
    if output_path.exists():
        raise ValueError("output_directory_already_exists_use_a_new_run_directory")
    canonical_rows, source = local_job.read_source(input_path, source_manifest)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".spark-stage-", dir=output_path.parent))
    started = time.perf_counter()
    spark = None
    try:
        spark = SparkSession.builder.appName("SCARD public SMS preparation").getOrCreate()
        spark.sparkContext.addPyFile(str(Path(__file__).with_name("partitioned_prepare.py")))
        spark.conf.set("spark.sql.shuffle.partitions", partitions)
        raw = (spark.read.option("header", True).option("multiLine", True)
               .option("quote", '"').option("escape", '"').option("mode", "FAILFAST")
               .csv(input_path.resolve().as_uri()))
        if set(raw.columns) != {"message_id", "source_row", "label", "text", "split"}:
            raise ValueError("invalid_csv_columns")
        normalize = F.udf(lambda text: " ".join(text.split()) if text is not None else None, T.StringType())
        partition = F.udf(lambda message_id: int(message_id[:16], 16) % partitions, T.IntegerType())
        cleaned = raw.withColumn("source_row", F.expr("try_cast(source_row AS INT)"))
        cleaned = cleaned.withColumn("text", normalize(F.col("text")))
        invalid = (F.col("message_id").isNull() | ~F.col("message_id").rlike("^[0-9a-f]{64}$")
                   | F.col("source_row").isNull() | (F.col("source_row") <= 0)
                   | F.col("label").isNull() | ~F.col("label").isin("ham", "spam")
                   | F.col("split").isNull() | ~F.col("split").isin("train", "validation", "test")
                   | F.col("text").isNull() | (F.length("text") == 0))
        if cleaned.filter(invalid).limit(1).count():
            raise ValueError("invalid_source_record")
        for key in ("message_id", "source_row"):
            if cleaned.groupBy(key).count().filter(F.col("count") > 1).limit(1).count():
                raise ValueError("duplicate_source_key")
        processed = (cleaned.withColumn("character_count", F.length("text"))
                     .withColumn("training_eligible", F.col("split") == "train")
                     .withColumn("partition_id", partition(F.col("message_id")))
                     .select(*local_job.FIELDS).repartition(partitions, "partition_id").cache())
        all_count = processed.count()
        label_counts = {row["label"]: row["count"] for row in processed.groupBy("label").count().collect()}
        split_counts = {row["split"]: row["count"] for row in processed.groupBy("split").count().collect()}
        if all_count != source["clean_rows"] or label_counts != source["label_counts"] or split_counts != source["split_counts"]:
            raise ValueError("spark_counts_do_not_match_source_manifest")
        # Collecting canonical records is deliberate for this 5,159-row correctness
        # demonstration. Production-size jobs need partition-level hash reduction.
        actual = [row.asDict() for row in processed.collect()]
        sequential = [local_job.transform(row, partitions) for row in canonical_rows]
        actual_hash = local_job.canonical_digest(actual)
        if actual_hash != local_job.canonical_digest(sequential):
            raise ValueError("spark_output_does_not_match_sequential_baseline")
        training = processed.filter(F.col("training_eligible"))
        train_records = [row for row in actual if row["training_eligible"]]
        observations = processed.rdd.mapPartitionsWithIndex(observe_partition).collect()
        observed_hosts = sorted({item["executor_host"] for item in observations if item["rows"] > 0})
        processed.createOrReplaceTempView("sms_processed")
        sql_results = [{"query": SQL_DISTRIBUTION, "rows": [row.asDict() for row in spark.sql(SQL_DISTRIBUTION).collect()]},
                       {"query": SQL_TRAINING, "rows": [row.asDict() for row in spark.sql(SQL_TRAINING).collect()]}]
        (processed.write.mode("errorifexists").partitionBy("partition_id")
         .parquet((stage / "all_parquet").resolve().as_uri()))
        (training.write.mode("errorifexists").partitionBy("partition_id")
         .parquet((stage / "train_parquet").resolve().as_uri()))
        result = {"processing_version": "spark-public-sms-v1", "execution": "spark_job_executed",
                  "spark_version": spark.version, "master": spark.sparkContext.master,
                  "spark_application_id": spark.sparkContext.applicationId,
                  "output_format": "Parquet", "requested_partitions": partitions,
                  "executor_partition_observations": observations,
                  "observed_executor_hosts": observed_hosts,
                  "multiple_executor_hosts_observed": len(observed_hosts) >= 2,
                  "input_sha256": source["processed_sha256"],
                  "source_manifest_sha256": local_job.digest(source_manifest.read_bytes()),
                  "dataset": source["dataset"], "source_url": source["source_url"],
                  "canonical_field_order": list(local_job.FIELDS), "canonical_all_sha256": actual_hash,
                  "canonical_train_sha256": local_job.canonical_digest(train_records),
                  "sequential_equivalent": True, "counts": {"all_rows": all_count,
                      "training_rows": len(train_records), "labels": label_counts, "splits": split_counts},
                  "sql_results": sql_results, "duration_seconds": round(time.perf_counter() - started, 6),
                  "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
                  "limitations": ["No speedup claim is made from this small benchmark.",
                      "A cluster demonstration needs evidence of tasks on at least two executor hosts.",
                      "The current correctness check collects 5,159 public records on the driver."]}
        (stage / "spark_manifest.json").write_bytes(local_job.json_bytes(result))
        stage.rename(output_path)
        return result
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    finally:
        if spark is not None:
            spark.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--source-manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--partitions", type=int, default=4)
    args = parser.parse_args()
    try:
        result = run(args.input, args.source_manifest, args.output, args.partitions)
    except (ValueError, RuntimeError, OSError, KeyError, ImportError) as exc:
        parser.exit(2, f"Spark preparation failed ({exc.__class__.__name__}): {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
