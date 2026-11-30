"""Validate the real ProcessPool prototype without a database, Spark or a model."""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "processing"))
import partitioned_prepare as job


@pytest.fixture
def source(tmp_path):
    rows = [{"message_id": hashlib.sha256(str(index).encode()).hexdigest(), "source_row": index + 1,
             "label": "spam" if index % 4 == 0 else "ham",
             "split": ("train", "train", "validation", "test")[index % 4],
             "text": f"  Public\t example {index}\n café  "} for index in range(48)]
    path = tmp_path / "source.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["message_id", "source_row", "label", "text", "split"])
        writer.writeheader()
        writer.writerows(rows)
    manifest = {"processed_sha256": job.digest(path.read_bytes()), "dataset": "Synthetic test only",
                "source_url": "https://example.invalid/public-test", "dataset_sha256": "0" * 64,
                "clean_rows": len(rows), "split_counts": dict(Counter(row["split"] for row in rows)),
                "label_counts": dict(Counter(row["label"] for row in rows))}
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest))
    return path, manifest_path, rows


def test_changed_source_bytes_are_rejected(source):
    path, manifest, _ = source
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="source_csv_hash_mismatch"):
        job.read_source(path, manifest)


def test_malformed_rows_are_rejected_even_if_the_source_hash_is_updated(source):
    path, manifest_path, _ = source
    path.write_text(path.read_text().replace(",spam,", ",invalid-label,", 1))
    manifest = json.loads(manifest_path.read_text())
    manifest["processed_sha256"] = job.digest(path.read_bytes())
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="invalid_label"):
        job.read_source(path, manifest_path)


def test_whitespace_preparation_preserves_text_and_character_counts(source):
    _, _, rows = source
    result = job.transform(rows[0], 4)
    assert result["text"] == "Public example 0 café"
    assert result["character_count"] == len("Public example 0 café")
    assert result["source_row"] == 1
    assert result["training_eligible"] is True
    assert result["partition_id"] == job.partition_for(rows[0]["message_id"], 4)


def test_actual_parallel_runs_match_sequential_results_and_repeat_stably(source, tmp_path):
    path, manifest_path, _ = source
    first = job.run(path, manifest_path, tmp_path / "run-1", partitions=4, workers=2)
    second = job.run(path, manifest_path, tmp_path / "run-2", partitions=4, workers=2)
    assert first["counts"] == second["counts"]
    assert first["canonical_all_sha256"] == second["canonical_all_sha256"]
    assert first["canonical_train_sha256"] == second["canonical_train_sha256"]
    assert first["sequential_equivalent"] is second["sequential_equivalent"] is True
    assert len(first["observed_worker_pids"]) == len(second["observed_worker_pids"]) == 2
    assert first["counts"]["all_rows"] == 48
    assert first["counts"]["training_rows"] == 24
    assert all(record["split"] == "train" for record in job.load_partitions(tmp_path / "run-1", "train"))
    for kind in ("all", "train"):
        for left in sorted((tmp_path / "run-1" / kind).glob("*.jsonl")):
            assert left.read_bytes() == (tmp_path / "run-2" / kind / left.name).read_bytes()


def test_existing_outputs_are_not_overwritten(source, tmp_path):
    path, manifest_path, _ = source
    output = tmp_path / "existing"
    output.mkdir()
    marker = output / "keep.txt"
    marker.write_text("retained output")
    with pytest.raises(ValueError, match="already_exists"):
        job.run(path, manifest_path, output)
    assert marker.read_text() == "retained output"


def test_one_worker_cannot_be_reported_as_a_parallel_demonstration(source, tmp_path):
    path, manifest_path, _ = source
    with pytest.raises(ValueError, match="at_least_2_workers"):
        job.run(path, manifest_path, tmp_path / "not-created", workers=1)
    assert not (tmp_path / "not-created").exists()


def test_wrong_partition_is_rejected_without_publishing_records(source, tmp_path):
    _, _, rows = source
    wrong = (job.partition_for(rows[0]["message_id"], 4) + 1) % 4
    with pytest.raises(ValueError, match="partition_assignment_mismatch"):
        job.process_partition(wrong, [rows[0]], 4, tmp_path)
    assert list(tmp_path.glob("part-*.jsonl")) == []
