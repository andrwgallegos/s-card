"""Execute a local, multiprocess public-SMS ETL prototype with verified lineage.

This is a single-host ProcessPool demonstration, not a Spark cluster run.
Only the preserved public CSV is accepted. There are no database or model calls.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
from datetime import datetime, timezone
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import re
import shutil
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
VERSION = "partitioned-public-sms-v1"
FIELDS = ("message_id", "source_row", "label", "split", "text", "character_count",
          "training_eligible", "partition_id")
_START_BARRIER = None
_WORKER_READY = False


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def canonical_line(record):
    """One fixed-field-order, UTF-8 JSON line, independent of process scheduling."""
    return (json.dumps({name: record[name] for name in FIELDS}, ensure_ascii=False,
                       separators=(",", ":")) + "\n").encode("utf-8")


def canonical_digest(records):
    hasher = hashlib.sha256()
    for record in sorted(records, key=lambda item: item["message_id"]):
        hasher.update(canonical_line(record))
    return hasher.hexdigest()


def validate_row(row):
    if not re.fullmatch(r"[0-9a-f]{64}", row.get("message_id", "")):
        raise ValueError("invalid_message_id")
    if row.get("label") not in {"ham", "spam"}:
        raise ValueError("invalid_label")
    if row.get("split") not in {"train", "validation", "test"}:
        raise ValueError("invalid_split")
    try:
        source_row = int(row.get("source_row", ""))
    except (ValueError, TypeError) as exc:
        raise ValueError("invalid_source_row") from exc
    if source_row < 1:
        raise ValueError("invalid_source_row")
    if not isinstance(row.get("text"), str) or not row["text"].strip():
        raise ValueError("empty_text")


def read_source(csv_path, source_manifest_path):
    """Refuse changed bytes, malformed rows, duplicate keys and changed totals."""
    source = json.loads(Path(source_manifest_path).read_text(encoding="utf-8"))
    csv_path = Path(csv_path)
    if digest(csv_path.read_bytes()) != source["processed_sha256"]:
        raise ValueError("source_csv_hash_mismatch")
    with csv_path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if len(reader.fieldnames or []) != 5 or set(reader.fieldnames or []) != {"message_id", "source_row", "label", "text", "split"}:
            raise ValueError("invalid_csv_columns")
        rows = list(reader)
    ids, positions = set(), set()
    for row in rows:
        validate_row(row)
        source_row = int(row["source_row"])
        if row["message_id"] in ids or source_row in positions:
            raise ValueError("duplicate_source_key")
        ids.add(row["message_id"])
        positions.add(source_row)
    if len(rows) != source["clean_rows"]:
        raise ValueError("source_row_count_mismatch")
    if dict(Counter(row["label"] for row in rows)) != source["label_counts"]:
        raise ValueError("source_label_counts_mismatch")
    if dict(Counter(row["split"] for row in rows)) != source["split_counts"]:
        raise ValueError("source_split_counts_mismatch")
    return rows, source


def partition_for(message_id, partitions):
    return int(message_id[:16], 16) % partitions


def transform(row, partitions):
    validate_row(row)
    text = " ".join(row["text"].split())
    return {"message_id": row["message_id"], "source_row": int(row["source_row"]),
            "label": row["label"], "split": row["split"], "text": text,
            "character_count": len(text), "training_eligible": row["split"] == "train",
            "partition_id": partition_for(row["message_id"], partitions)}


def _initialize_worker(barrier):
    global _START_BARRIER, _WORKER_READY
    _START_BARRIER, _WORKER_READY = barrier, False


def process_partition(partition_id, rows, partitions, output_directory):
    """Run in an actual child process and emit a deterministic public partition."""
    global _WORKER_READY
    if _START_BARRIER is not None and not _WORKER_READY:
        # Let every requested worker start one real task before measuring output.
        # The barrier coordinates workers; it does not invent work or add a sleep.
        _START_BARRIER.wait(timeout=30)
        _WORKER_READY = True
    started = time.perf_counter()
    records = sorted((transform(row, partitions) for row in rows), key=lambda item: item["message_id"])
    if any(record["partition_id"] != partition_id for record in records):
        raise ValueError("partition_assignment_mismatch")
    output_directory = Path(output_directory)
    all_path = output_directory / "all" / f"part-{partition_id:03d}.jsonl"
    train_path = output_directory / "train" / f"part-{partition_id:03d}.jsonl"
    all_payload = b"".join(canonical_line(record) for record in records)
    train_payload = b"".join(canonical_line(record) for record in records if record["training_eligible"])
    all_path.write_bytes(all_payload)
    train_path.write_bytes(train_payload)
    return {"partition_id": partition_id, "worker_pid": os.getpid(), "rows": len(records),
            "training_rows": sum(record["training_eligible"] for record in records),
            "all_path": all_path.relative_to(output_directory).as_posix(),
            "train_path": train_path.relative_to(output_directory).as_posix(),
            "all_sha256": digest(all_payload), "train_sha256": digest(train_payload),
            "duration_seconds": round(time.perf_counter() - started, 6)}


def load_partitions(output_directory, kind="all"):
    records = []
    for path in sorted((Path(output_directory) / kind).glob("part-*.jsonl")):
        records.extend(json.loads(line) for line in path.read_text(encoding="utf-8").splitlines())
    return records


def run(csv_path, source_manifest_path, output_directory, partitions=4, workers=2):
    """Stage outputs, check equivalence, then publish a versioned result directory."""
    if not 2 <= workers <= partitions <= 64:
        raise ValueError("use_2_to_64_partitions_with_at_least_2_workers")
    output_directory = Path(output_directory)
    output_directory.parent.mkdir(parents=True, exist_ok=True)
    if output_directory.exists():
        raise ValueError("output_directory_already_exists_use_a_new_run_directory")
    rows, source = read_source(csv_path, source_manifest_path)
    grouped = [[] for _ in range(partitions)]
    for row in rows:
        grouped[partition_for(row["message_id"], partitions)].append(row)
    if any(not records for records in grouped):
        raise ValueError("empty_partition_choose_fewer_partitions")
    stage = Path(tempfile.mkdtemp(prefix=".partitioned-stage-", dir=output_directory.parent))
    (stage / "all").mkdir()
    (stage / "train").mkdir()
    started = time.perf_counter()
    try:
        baseline_started = time.perf_counter()
        sequential = [transform(row, partitions) for row in rows]
        baseline_duration = time.perf_counter() - baseline_started
        ctx = multiprocessing.get_context("spawn")
        barrier = ctx.Barrier(workers)
        parallel_started = time.perf_counter()
        with ProcessPoolExecutor(max_workers=workers, mp_context=ctx,
                                 initializer=_initialize_worker, initargs=(barrier,)) as executor:
            futures = [executor.submit(process_partition, index, records, partitions, stage)
                       for index, records in enumerate(grouped)]
            reports = [future.result() for future in as_completed(futures)]
        parallel_duration = time.perf_counter() - parallel_started
        reports.sort(key=lambda item: item["partition_id"])
        worker_pids = sorted({item["worker_pid"] for item in reports})
        if len(worker_pids) < 2:
            raise RuntimeError("fewer_than_two_worker_processes_executed_partitions")
        actual = load_partitions(stage)
        training = load_partitions(stage, "train")
        expected_digest, actual_digest = canonical_digest(sequential), canonical_digest(actual)
        expected_train = [record for record in sequential if record["training_eligible"]]
        if (len(actual) != len(rows) or actual_digest != expected_digest
                or canonical_digest(training) != canonical_digest(expected_train)
                or len(training) != source["split_counts"]["train"]):
            raise RuntimeError("parallel_outputs_do_not_match_sequential_baseline")
        manifest = {
            "processing_version": VERSION, "execution": "local_process_pool_executed",
            "distributed_cluster_execution": False, "output_format": "JSONL",
            "input_sha256": source["processed_sha256"],
            "source_manifest_sha256": digest(Path(source_manifest_path).read_bytes()),
            "dataset": source["dataset"], "source_url": source["source_url"],
            "source_dataset_sha256": source["dataset_sha256"],
            "partition_rule": "int(message_id[:16], 16) modulo partition_count",
            "canonical_field_order": list(FIELDS), "canonical_all_sha256": actual_digest,
            "canonical_train_sha256": canonical_digest(training), "sequential_equivalent": True,
            "counts": {"all_rows": len(actual), "training_rows": len(training),
                       "labels": dict(sorted(Counter(record["label"] for record in actual).items())),
                       "splits": dict(sorted(Counter(record["split"] for record in actual).items())),
                       "training_labels": dict(sorted(Counter(record["label"] for record in training).items()))},
            "requested_workers": workers, "observed_worker_pids": worker_pids,
            "partition_count": partitions, "partitions": reports,
            "timing_seconds": {"sequential_transform": round(baseline_duration, 6),
                               "parallel_pool_and_partition_writes": round(parallel_duration, 6),
                               "processing_after_source_validation": round(time.perf_counter() - started, 6)},
            "comparison_limit": "Timings include different overheads and do not establish a speedup.",
            "data_scope": "Only bundled public benchmark records; no private browser messages.",
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        (stage / "processing_manifest.json").write_bytes(json_bytes(manifest))
        stage.rename(output_directory)
        return manifest
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "data/processed/public_messages.csv")
    parser.add_argument("--source-manifest", type=Path, default=ROOT / "data/processed/manifest.json")
    parser.add_argument("--output", type=Path, default=ROOT / "data/processed/partitioned_demo/run-1")
    parser.add_argument("--evidence", type=Path, default=ROOT / "evidence/processing/local_run.json")
    parser.add_argument("--partitions", type=int, default=4)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    try:
        result = run(args.input, args.source_manifest, args.output, args.partitions, args.workers)
    except (ValueError, RuntimeError, OSError, KeyError) as exc:
        args.evidence.parent.mkdir(parents=True, exist_ok=True)
        failure = {"execution": "failed", "error_category": str(exc),
                   "exception_type": exc.__class__.__name__, "output_published": False,
                   "recorded_at_utc": datetime.now(timezone.utc).isoformat()}
        args.evidence.write_bytes(json_bytes(failure))
        parser.exit(2, f"Partitioned preparation failed: {exc}\n")
    args.evidence.parent.mkdir(parents=True, exist_ok=True)
    args.evidence.write_bytes(json_bytes(result))
    print(json.dumps({"execution": result["execution"], "counts": result["counts"],
                      "worker_pids": result["observed_worker_pids"], "partitions": result["partition_count"],
                      "canonical_all_sha256": result["canonical_all_sha256"],
                      "timing_seconds": result["timing_seconds"]}, indent=2))


if __name__ == "__main__":
    main()
