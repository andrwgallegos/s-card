"""Prepared-export and embedding-response checks; no database or model is started."""
import csv
import hashlib
import importlib
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
builder = importlib.import_module("app.rag.build_index")


@pytest.fixture
def corpus(tmp_path):
    data = tmp_path / "data/processed"
    data.mkdir(parents=True)
    for name in ("public_messages.csv", "manifest.json"):
        shutil.copyfile(ROOT / "data/processed" / name, data / name)
    shutil.copytree(ROOT / "data/processed/explorer", data / "explorer")
    return tmp_path, data / "explorer"


def rewrite_chunks(directory, transform):
    path = directory / "prepared_chunks.jsonl"
    chunks = [json.loads(line) for line in path.read_text().splitlines()]
    transform(chunks)
    payload = "".join(json.dumps(chunk) + "\n" for chunk in chunks).encode()
    path.write_bytes(payload)
    manifest_path = directory / "corpus_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["prepared_chunks_sha256"] = hashlib.sha256(payload).hexdigest()
    manifest["counts"]["chunks"] = len(chunks)
    manifest_path.write_text(json.dumps(manifest))


def test_prepared_export_matches_current_frozen_training_source():
    chunks = builder.prepared_message_chunks(ROOT / "data/processed/explorer", ROOT)
    with (ROOT / "data/processed/public_messages.csv").open(newline="") as handle:
        expected = {row["message_id"] for row in csv.DictReader(handle) if row["split"] == "train"}
    assert {chunk["message_id"] for chunk in chunks} == expected
    assert len({chunk["chunk_id"] for chunk in chunks}) == len(chunks)
    assert all(chunk["split"] == "train" for chunk in chunks)


def test_rejects_file_tampering_before_loading(corpus):
    root, directory = corpus
    with (directory / "prepared_chunks.jsonl").open("a") as handle:
        handle.write("{}\n")
    with pytest.raises(ValueError, match="chunk file hash"):
        builder.prepared_message_chunks(directory, root)


def test_rehashing_cannot_add_a_held_out_message(corpus):
    root, directory = corpus
    with (root / "data/processed/public_messages.csv").open(newline="") as handle:
        held_out = next(row["message_id"] for row in csv.DictReader(handle) if row["split"] == "test")
    rewrite_chunks(directory, lambda chunks: chunks[0].update(message_id=held_out))
    with pytest.raises(ValueError, match="held-out or unknown"):
        builder.prepared_message_chunks(directory, root)


def test_rehashing_cannot_replace_source_text(corpus):
    root, directory = corpus
    def corrupt(chunks):
        chunk = chunks[0]
        text = "An invented claim"
        chunk.update(content=text, index_text=text, display_text=text,
                     content_sha256=builder.sha(text))
    rewrite_chunks(directory, corrupt)
    with pytest.raises(ValueError, match="span of the masked"):
        builder.prepared_message_chunks(directory, root)


def test_rehashing_cannot_duplicate_source_chunks(corpus):
    root, directory = corpus
    rewrite_chunks(directory, lambda chunks: chunks.append(dict(chunks[0])))
    with pytest.raises(ValueError, match="duplicate chunk IDs"):
        builder.prepared_message_chunks(directory, root)


@pytest.mark.parametrize("vectors", [[], [[1.0] * 384], [[0.0] * 768],
                                   [[float("nan")] * 768], [[True] * 768]])
def test_invalid_embedding_batches_are_rejected_before_any_insert(monkeypatch, vectors):
    class Database:
        def cursor(self):
            raise AssertionError("A malformed batch must be rejected before writing vectors")
    monkeypatch.setattr(builder.ollama, "embed", lambda *args, **kwargs: vectors)
    with pytest.raises(RuntimeError):
        builder.embed_chunks(Database(), [{"chunk_id": "msg:test", "content": "Test text",
                                           "content_sha256": builder.sha("Test text")}], "nomic-embed-text")


def test_embedding_validates_the_whole_batch_before_inserting_first_vector(monkeypatch):
    class Database:
        def cursor(self):
            raise AssertionError("Second vector is malformed; no vector in this batch may be written")
    monkeypatch.setattr(builder.ollama, "embed", lambda *args, **kwargs: [[1.0] * 768, [float("inf")] * 768])
    rows = [{"chunk_id": f"msg:{number}", "content": "Test text", "content_sha256": builder.sha("Test text")}
            for number in range(2)]
    with pytest.raises(RuntimeError, match="finite numeric"):
        builder.embed_chunks(Database(), rows, "nomic-embed-text")


def test_valid_embedding_batches_keep_the_new_resumable_commit_contract(monkeypatch):
    class Cursor:
        def __init__(self, database):
            self.database = database
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def execute(self, sql, params):
            assert "INSERT INTO rag_embedding" in sql
            self.database.writes.append(params)
    class Database:
        def __init__(self):
            self.writes, self.commits = [], 0
        def cursor(self):
            return Cursor(self)
        def commit(self):
            self.commits += 1
    monkeypatch.setattr(builder.ollama, "embed", lambda texts, *args: [[1.0] * 768 for _ in texts])
    rows = [{"chunk_id": f"msg:{number}", "content": "Test text", "content_sha256": builder.sha("Test text")}
            for number in range(3)]
    database = Database()
    assert builder.embed_chunks(database, rows, "nomic-embed-text", batch_size=2) == 3
    assert len(database.writes) == 3
    assert database.commits == 2


def test_loaded_export_maps_preparation_ordinals_to_teammate_chunk_index():
    chunks = builder.prepared_message_chunks(ROOT / "data/processed/explorer", ROOT)
    assert all(chunk["source_type"] == "public_message" and chunk["chunk_index"] == chunk["chunk_no"]
               for chunk in chunks)


def test_prepared_partial_refresh_is_rejected_before_database_calls():
    with pytest.raises(ValueError, match="complete refresh"):
        builder.build(object(), ROOT, "nomic-embed-text", "release", limit=1,
                      prepared_corpus=ROOT / "data/processed/explorer")


def test_prepared_database_mismatch_is_rejected_before_loading():
    class Rows:
        def fetchall(self):
            return []
    class Database:
        def execute(self, sql):
            assert "WHERE s.split = 'train'" in sql
            return Rows()
    with pytest.raises(ValueError, match="Database training records"):
        builder.validate_prepared_database(Database(), [{"message_id": "not-present"}])


