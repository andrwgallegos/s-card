# Spark model and public SMS processing

## Sprint 4 model

The recorded [showcase run](../evidence/sprint4/showcase-local-v2/run_summary.json) uses Spark 4.1.4 in local mode. The [earlier run](../evidence/sprint4/20261115T023204Z/run_summary.json) records the original model on the two-worker cluster. Both use the same public UCI registry. The website displays the saved results. Its example selector runs the exported Spark fit in the browser. The 1,032 held-out scores and review decisions were checked against Spark in [the parity run](../evidence/sprint4/showcase-local-v2/browser-parity.json).

The job verifies the input hashes, frozen split, deduplication and row counts before fitting. It learns word and character-trigram TF-IDF features on the training set, adds eight structural features, and selects among six logistic regression fits by validation precision-recall area. Threshold selection prefers the most true positives within a validation false-alarm budget, then the fewest false alarms. It uses a one-sided 95% Wilson upper bound. If the validation set is too small to meet the budget even at zero false positives, the run records that fact. Test recall and false-alarm rates include two-sided 95% Wilson intervals. Those intervals describe sampling uncertainty at a fixed threshold. They do not account for duplicate campaigns or future changes in SMS.

The prediction table retains the numeric model score, the raw binary result at 0.5, and a separate review decision. Digits alone are held for review. An otherwise unflagged notice with a service-related term and no digits or detected URL also goes to review. The run reports raw counts for every test message and outcome counts on the remaining cases separately. The eight project-authored probes in [modern_sms_probes.json](modern_sms_probes.json) use later FTC-reported topics for a small diagnostic exercise. Each scenario specifies what the test author assumed about the sender.

See [deployment](../DEPLOYMENT.md) for the two-worker Compose command. To reproduce on a machine with Java 21, PySpark 4.1.4 and NumPy, run from the repository root. Choose a new run ID on each attempt.

```bash
python -m pip install pyspark==4.1.4 numpy==2.2.6
spark-submit --master 'local[2]' processing/spark_lakehouse.py \
  --raw data/raw/SMSSpamCollection --registry data/processed/public_messages.csv \
  --manifest data/processed/manifest.json --baseline-predictions data/processed/test_predictions.csv \
  --lake-root "$PWD/data/lake" --evidence-root "$PWD/evidence/sprint4" --partitions 4 --run-id my-local-run
python processing/export_spark_results.py evidence/sprint4/my-local-run/run_summary.json \
  evidence/sprint4/20261115T023204Z/run_summary.json frontend/public/spark-results.json
spark-submit --master 'local[2]' processing/export_spark_model.py data/lake/my-local-run \
  evidence/sprint4/my-local-run/run_summary.json frontend/public/spark-model.json \
  evidence/sprint4/my-local-run/score-parity.json
node tests/spark_parity.mjs
```

## Archived Sprint 3 processing experiment

The following notes describe the earlier partition-preparation experiment. Its execution record predates both Sprint 4 runs above.

`partitioned_prepare.py` is an **executed local multiprocess prototype**. It validates the frozen public CSV, assigns records to four deterministic partitions, prepares text in two Python worker processes, writes partitioned JSONL, and compares the output with a sequential reference. `spark_prepare.py` implements the corresponding Spark job, with Parquet and two Spark SQL queries. **The Spark job has not been run in the supplied execution environment.** Local worker PIDs do not demonstrate work on multiple computers or a Spark cluster.

## Evidence already recorded

| Measurement | Recorded local result |
| --- | --- |
| Input public records | 5,159 |
| All labels | 4,517 ham; 642 spam |
| Frozen splits | 3,095 training; 1,032 validation; 1,032 test |
| Training output | 3,095 records: 2,710 ham; 385 spam |
| Logical partitions and observed workers | Four partitions; two worker PIDs, 6 and 9 |
| Sequential equivalence | Identical canonical SHA-256 for every transformed record |
| Independent rerun | All eight JSONL data files were byte identical |
| Output format | JSONL, not Parquet |
| First-run sequential transformation | 0.013343 seconds |
| First-run pool startup, work and writes | 0.129443 seconds |
| First-run processing and verification after input checks | 0.253729 seconds |

The timings measure different amounts of work and include process startup and file writes only in the parallel measurement. They do not establish a speedup. This corpus is small; coordination can cost more than the transformations.

Evidence files are `evidence/processing/local_run.json`, `local_rerun.json`, `repeatability.json`, and `rejected_configuration.json`. The rejected run deliberately requested one worker; the program rejected that configuration without publishing an output. `spark_status.json` records why Spark remains unexecuted. Seven automated tests cover source hashes, malformed labels, transformations, actual parallel reruns, existing-output protection, worker requirements and partition validation. No LLM or database is used by these tests.

## Local execution

From the repository root, use a new run directory:

```bash
python3 processing/partitioned_prepare.py \
  --partitions 4 --workers 2 \
  --output data/processed/partitioned_demo/review-1 \
  --evidence evidence/processing/review-1.json
```

The recorded `run-1` is included for inspection. An existing output directory is never overwritten; use `review-2` for another run. Only the Python standard library is required. Run the checks in the team's test environment with:

```bash
python3 -m pytest tests/test_partitioned_processing.py -q
```

## Data preparation and lineage

The source is `data/processed/public_messages.csv`, checked against its frozen `manifest.json` SHA-256, counts, labels and splits. This step does not repeat Sprint 1's deduplication or change classifier partitions. Invalid labels, empty text, duplicate IDs, duplicate source rows and source-hash mismatches stop processing.

Each worker collapses whitespace, retains the words and source keys, calculates the normalized character count, and marks `split == train` as eligible for AI preparation. Assignment is `int(message_id[:16], 16) % 4`. Output keeps message ID, original source row, dataset label and frozen split. The `all` partitions support count checks; only `train` partitions are intended as the input to retrieval preparation. Validation and test records are excluded from that training export. These files contain public benchmark text and may retain historical contact details; they are not a de-identified publication dataset. The separate Explorer preparation masks contact patterns before embedding and display.

The raw source archive is the Bronze asset. The deduplicated CSV and frozen split are Silver assets. The verified training export, derived character counts and processing manifest are Gold assets for downstream preparation and analysis. Existing raw and canonical CSV files remain the source of truth.

Canonical checks serialize this fixed field order as compact UTF-8 JSON lines, sort by message ID, and hash the result: `message_id`, `source_row`, `label`, `split`, `text`, `character_count`, `training_eligible`, `partition_id`. Process IDs, timings and scheduling order are excluded from data hashes. The manifest records the original dataset hash, source CSV hash, source manifest hash, processing version, partition rule, output hashes, counts and observed worker PIDs.

## Batch and streaming

This workload is a batch transformation of a static historical dataset. A reviewed change creates another version and another complete run. There is no event stream, reliable event timestamp or inbox ingestion source, so this implementation makes no streaming or event-time processing claim. A streaming design would need a source offset, duplicate-event policy, checkpointed state, late-event handling and an explicit privacy policy before private messages could be considered.

## Failure handling and scaling

Local workers write to a temporary staging directory. The driver validates the complete output before publishing the run directory. A failure removes that attempt's stage; preserved inputs and existing completed runs remain available for a clean retry. The prototype restarts a failed run rather than checkpointing individual partitions. CLI failures produce a categorized evidence record. The one-worker rejection is a validation test, not an executor-crash recovery demonstration.

A larger job can use more partitions and distributed storage after correctness is checked. The current local driver reads the public CSV and gathers the small output for an exact equivalence check. Those memory and coordination costs are limitations at scale. Spark provides a separate path to distributed transformation, but its operational behavior, throughput and recovery still require measurement on the demonstration host.

## Running the Spark implementation on the existing Compose services

These are execution instructions, not a record of an observed cluster run. Start from the repository root with the team's `.env` already configured. The public input and job files must be visible at the same paths on the master and both workers. The following temporary override mounts only public processed data, processing code and a dedicated public output directory. It does not publish a Spark port or mount browser data.

```bash
mkdir -p data/processed/spark_demo
cat > /tmp/scard-processing.override.yml <<'YAML'
services:
  spark-master:
    volumes:
      - ./data/processed:/scard/processed:ro
      - ./processing:/scard/processing:ro
      - ./data/processed/spark_demo:/scard/output
  spark-worker-1:
    volumes:
      - ./data/processed:/scard/processed:ro
      - ./processing:/scard/processing:ro
      - ./data/processed/spark_demo:/scard/output
  spark-worker-2:
    volumes:
      - ./data/processed:/scard/processed:ro
      - ./processing:/scard/processing:ro
      - ./data/processed/spark_demo:/scard/output
YAML

docker compose -f docker-compose.yml -f /tmp/scard-processing.override.yml \
  up -d --wait spark-master spark-worker-1 spark-worker-2

# Read the configured image's runtime UID/GID; change only the public-output directory.
processing_uid="$(docker compose -f docker-compose.yml -f /tmp/scard-processing.override.yml exec -T spark-master id -u)"
processing_gid="$(docker compose -f docker-compose.yml -f /tmp/scard-processing.override.yml exec -T spark-master id -g)"
docker compose -f docker-compose.yml -f /tmp/scard-processing.override.yml \
  exec -T --user root spark-master chown "$processing_uid:$processing_gid" /scard/output

docker compose -f docker-compose.yml -f /tmp/scard-processing.override.yml \
  exec spark-master /opt/spark/bin/spark-submit \
  --master spark://spark-master:7077 --deploy-mode client \
  --conf spark.driver.host=spark-master \
  --conf spark.driver.bindAddress=0.0.0.0 \
  --conf spark.driver.port=39000 --conf spark.blockManager.port=39001 \
  --conf spark.executor.cores=1 --conf spark.cores.max=2 \
  --conf spark.sql.shuffle.partitions=4 \
  /scard/processing/spark_prepare.py \
  --input /scard/processed/public_messages.csv \
  --source-manifest /scard/processed/manifest.json \
  --partitions 4 --output /scard/output/review-1
```

Compose resolves these relative mounts against the first Compose file's directory, which must be the repository root. The setup reads the configured Spark image's user and changes ownership only for the dedicated `spark_demo` output directory. Use a different output run name for a rerun. Do not copy `.env`, credentials or private messages into these mounts.

After execution, inspect `data/processed/spark_demo/review-1/spark_manifest.json` and the two Parquet directories. The manifest records actual Spark version, application ID, master, counts, SQL results and executor partition observations. `multiple_executor_hosts_observed` must be true before claiming that tasks ran on at least two executor hosts. Save the Spark UI's application/stage/task views as separate team evidence; provisioning two workers alone is insufficient. The current correctness check collects all 5,159 public records on the driver, so it is intended for this small demonstration.

The Spark job runs these two queries after transformation:

```sql
SELECT split, label, COUNT(*) AS messages,
       ROUND(AVG(character_count), 2) AS average_characters
FROM sms_processed
GROUP BY split, label
ORDER BY split, label;

SELECT label, COUNT(*) AS eligible_messages,
       SUM(character_count) AS total_characters
FROM sms_processed
WHERE training_eligible = true
GROUP BY label
ORDER BY label;
```

The first verifies class and split coverage and describes message length. The second verifies how much training text is available for AI preparation. Spark provides transformation, aggregation and partitioned Parquet writes here; this job does not generate embeddings or fit a predictive model.
