"""Integration checks for the RAG chunk/embedding schema, loader and retriever.

Needs a DISPOSABLE PostgreSQL with pgvector (DATABASE_URL, or SCARD_TEST_DATABASE=1 for DB_*).
No Ollama: embeddings are replaced by deterministic fake vectors. Every test runs in its own
schema (search_path rag_test_*, public), which is dropped afterwards, so a real index is untouched.

    docker compose cp tests/test_rag_store.py backend:/tmp/test_rag_store.py
    docker compose exec -T -e SCARD_TEST_DATABASE=1 -e PYTHONPATH=/app backend \
        python -m pytest /tmp/test_rag_store.py -q
"""
import hashlib
import importlib
import json
import math
import os
import shutil
import sys
import uuid
from pathlib import Path

import psycopg
import pytest

local_backend = Path(__file__).resolve().parents[1] / "backend"
if local_backend.is_dir():
    sys.path.insert(0, str(local_backend))

bootstrap = importlib.import_module("app.bootstrap")
db = importlib.import_module("app.db")
ollama = importlib.import_module("app.rag.ollama")
store = importlib.import_module("app.rag.store")
build_index = importlib.import_module("app.rag.build_index")

pytestmark = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or os.getenv("SCARD_TEST_DATABASE") == "1"),
    reason="Set DATABASE_URL or SCARD_TEST_DATABASE=1 for a disposable test database",
)

MODEL = "fake-embed:v1"
LIMIT = 40


def fake_vector(text):
    """Deterministic unit vector per text, so a query equal to a chunk's text has similarity 1."""
    values, counter = [], 0
    while len(values) < store.EMBEDDING_DIMENSIONS:
        digest = hashlib.sha256(f"{counter}:{text}".encode("utf-8")).digest()
        values.extend(byte / 255 - 0.5 for byte in digest)
        counter += 1
    values = values[:store.EMBEDDING_DIMENSIONS]
    norm = math.sqrt(sum(value * value for value in values))
    return [value / norm for value in values]


@pytest.fixture(scope="session", autouse=True)
def public_baseline():
    bootstrap.bootstrap()
    with db.connect() as connection:
        # database/init/001_enable_pgvector.sql does this in the Compose stack.
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector SCHEMA public")


@pytest.fixture
def embed_calls(monkeypatch):
    calls = []

    def fake_embed(texts, kind):
        calls.append(len(texts))
        return [fake_vector(text) for text in texts]

    monkeypatch.setattr(ollama, "embed", fake_embed)
    return calls


@pytest.fixture
def conn():
    schema = "rag_test_" + uuid.uuid4().hex[:8]
    with db.connect() as connection:
        connection.execute(f"CREATE SCHEMA {schema}")
        connection.execute(f"SET search_path TO {schema}, public")
        connection.commit()
        try:
            store.ensure_schema(connection)
            store.register_embedding_model(connection, MODEL)
            connection.commit()
            yield connection
        finally:
            connection.rollback()
            connection.execute(f"DROP SCHEMA {schema} CASCADE")
            connection.commit()


@pytest.fixture
def docs_root(tmp_path):
    """A small project tree: two documents, one of them repeating the other's text."""
    root = bootstrap.project_root()
    for rel in ("data/processed/manifest.json", "frontend/public/model.json"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(root / rel, tmp_path / rel)
    (tmp_path / "README.md").write_text("# Storage\n\nCorrections stay in browser storage.\n\n"
                                        "# Model\n\nScores come from logistic regression.\n", encoding="utf-8")
    (tmp_path / "DATA_PROVENANCE.md").write_text("# Copy\n\nCorrections stay in browser storage.\n",
                                                 encoding="utf-8")
    return tmp_path


def build(conn, root, limit=LIMIT, model=MODEL):
    run_id = build_index.start_run(conn, model, store.current_release(), limit)
    counts = build_index.build(conn, root, model, store.current_release(), limit)
    build_index.finish_run(conn, run_id, "complete", counts)
    return counts


def search(conn, text, k=5, types=("public_message", "project_doc"), labels=None, **kwargs):
    return store.search(conn, fake_vector(text), k, types, kwargs.pop("model", MODEL), labels=labels, **kwargs)


def test_schema_is_reapplied_without_changes(conn):
    store.ensure_schema(conn)
    store.ensure_schema(conn)
    tables = conn.execute(
        """SELECT table_name FROM information_schema.tables
           WHERE table_schema = current_schema() ORDER BY table_name""").fetchall()
    assert [row["table_name"] for row in tables] == [
        "rag_chunk", "rag_embedding", "rag_embedding_model", "rag_index_run", "rag_query_log", "rag_source"]


def test_loading_twice_writes_nothing_the_second_time(conn, docs_root, embed_calls):
    first = build(conn, docs_root)
    assert first["chunks_written"] == first["chunks_seen"] == first["embeddings_written"]
    assert first["chunks_seen"] > LIMIT
    embed_calls.clear()
    second = build(conn, docs_root)
    assert second == {"chunks_seen": first["chunks_seen"], "chunks_written": 0,
                      "chunks_deleted": 0, "embeddings_written": 0}
    assert embed_calls == []
    runs = conn.execute("SELECT status, chunks_written, embeddings_written FROM rag_index_run ORDER BY run_id").fetchall()
    assert [row["status"] for row in runs] == ["complete", "complete"]
    assert runs[1]["chunks_written"] == runs[1]["embeddings_written"] == 0


def test_changed_text_is_reembedded_and_stale_vectors_are_not_retrieved(conn, docs_root, embed_calls):
    build(conn, docs_root)
    old, new = "Scores come from logistic regression.", "Scores come from a new model."
    assert search(conn, old, types=["project_doc"])[0]["content"] == old
    # Text changed but the run stopped before embedding: the vector still belongs to the old text.
    conn.execute("UPDATE rag_chunk SET content = %s, content_sha256 = %s WHERE content = %s",
                 (new, build_index.sha(new), old))
    assert all(hit["chunk_id"] != "doc:README.md#1" for hit in search(conn, old, k=20, types=["project_doc"]))
    assert [row["stale"] for row in store.index_counts(conn) if row["source_type"] == "project_doc"] == [1]
    (docs_root / "README.md").write_text("# Storage\n\nCorrections stay in browser storage.\n\n"
                                         f"# Model\n\n{new}\n", encoding="utf-8")
    counts = build(conn, docs_root)
    # The text already matches; only the stale vector is recomputed.
    assert counts["chunks_written"] == 0 and counts["embeddings_written"] == 1
    hit = search(conn, new, types=["project_doc"])[0]
    assert hit["chunk_id"] == "doc:README.md#1" and hit["similarity"] == 1.0


def test_removed_document_sections_are_pruned_with_their_vectors(conn, docs_root, embed_calls):
    build(conn, docs_root)
    (docs_root / "README.md").write_text("# Storage\n\nCorrections stay in browser storage.\n", encoding="utf-8")
    counts = build(conn, docs_root)
    assert counts["chunks_deleted"] == 1
    orphans = conn.execute("SELECT count(*)::integer AS n FROM rag_embedding e "
                           "LEFT JOIN rag_chunk c USING (chunk_id) WHERE c.chunk_id IS NULL").fetchone()
    assert orphans["n"] == 0
    assert conn.execute("SELECT count(*)::integer AS n FROM rag_chunk WHERE doc_path = 'README.md'").fetchone()["n"] == 1


def test_limited_run_does_not_prune_other_messages(conn, docs_root, embed_calls):
    build(conn, docs_root, limit=LIMIT)
    counts = build(conn, docs_root, limit=5)
    assert counts["chunks_deleted"] == 0
    n = conn.execute("SELECT count(*)::integer AS n FROM rag_chunk WHERE source_type = 'public_message'").fetchone()
    assert n["n"] == LIMIT


def test_top_k_is_distinct_by_text(conn, docs_root, embed_calls):
    build(conn, docs_root)
    hits = search(conn, "Corrections stay in browser storage.", k=3, types=["project_doc"])
    texts = [hit["content"] for hit in hits]
    assert texts[0] == "Corrections stay in browser storage."
    assert len(texts) == len(set(texts)) == 3
    duplicates = conn.execute("SELECT count(*)::integer AS n FROM rag_chunk "
                              "WHERE content = 'Corrections stay in browser storage.'").fetchone()
    assert duplicates["n"] == 2
    # Equal distances are broken by chunk_id, so the same chunk is kept every time.
    assert hits[0]["chunk_id"] == "doc:DATA_PROVENANCE.md#0"
    similarities = [hit["similarity"] for hit in hits]
    assert similarities == sorted(similarities, reverse=True)


def test_label_filter_and_message_metadata(conn, docs_root, embed_calls):
    build(conn, docs_root)
    spam = conn.execute(
        """SELECT m.message_id, m.body, c.content, m.source_row, s.split FROM rag_chunk c
           JOIN public_message m USING (message_id) JOIN split_assignment s USING (message_id)
           WHERE m.label = 'spam' ORDER BY c.chunk_id LIMIT 1""").fetchone()
    # The index embeds masked display text. The exact-match fixture hashes its input.
    assert spam["content"] == build_index.prepare_display_text(spam["body"])[0]
    hits = search(conn, spam["content"], k=10, labels=["spam"])
    assert hits and {hit["label"] for hit in hits} == {"spam"}
    assert {hit["source_type"] for hit in hits} == {"public_message"}
    top = hits[0]
    assert top["chunk_id"] == store.message_chunk_id(spam["message_id"])
    assert top["similarity"] == 1.0
    assert top["split"] == spam["split"]
    assert top["metadata"]["message_id"] == spam["message_id"][:12]
    assert top["metadata"]["source_row"] == spam["source_row"]
    assert top["metadata"]["embedding_model"] == MODEL
    assert top["metadata"]["release_id"] == store.current_release()
    ham = search(conn, spam["content"], k=10, labels=["ham"])
    assert ham and {hit["label"] for hit in ham} == {"ham"}
    both = search(conn, spam["content"], k=10, labels=["ham", "spam"], types=["public_message"])
    assert len(both) == 10


def test_document_metadata(conn, docs_root, embed_calls):
    build(conn, docs_root)
    hit = search(conn, "Scores come from logistic regression.", k=1, types=["project_doc"])[0]
    assert hit["label"] is None and hit["split"] is None
    assert hit["metadata"]["doc_path"] == "README.md"
    assert hit["metadata"]["chunk_index"] == 1
    assert hit["metadata"]["message_id"] is None


def test_version_filters(conn, docs_root, embed_calls):
    build(conn, docs_root)
    text = "Scores come from logistic regression."
    assert search(conn, text, model="other-embed:v2") == []
    assert search(conn, text, release_id="some-other-release") == []
    store.register_embedding_model(conn, "other-embed:v2")
    build(conn, docs_root, model="other-embed:v2")
    # Both models coexist; each search reads only its own vectors.
    assert search(conn, text, model="other-embed:v2")[0]["metadata"]["embedding_model"] == "other-embed:v2"
    models = {row["embedding_model"] for row in store.index_counts(conn)}
    assert models == {MODEL, "other-embed:v2"}


def test_keys_and_constraints(conn, docs_root, embed_calls):
    build(conn, docs_root)
    test_message = conn.execute("SELECT message_id FROM split_assignment WHERE split = 'test' LIMIT 1").fetchone()
    train = conn.execute("SELECT message_id FROM rag_chunk WHERE message_id IS NOT NULL LIMIT 1").fetchone()
    release = store.current_release()
    probes = [
        # Held-out test messages are never indexed.
        ("INSERT INTO rag_chunk (chunk_id, source_type, message_id, title, content, content_sha256, release_id) "
         "VALUES (%s, 'public_message', %s, 't', 'x', %s, %s)",
         (store.message_chunk_id(test_message["message_id"]), test_message["message_id"], "a" * 64, release)),
        # A message chunk id must be derived from its message id.
        ("INSERT INTO rag_chunk (chunk_id, source_type, message_id, title, content, content_sha256, release_id) "
         "VALUES ('msg:wrong', 'public_message', %s, 't', 'x', %s, %s)", (train["message_id"], "a" * 64, release)),
        # One document section per (path, index).
        ("INSERT INTO rag_chunk (chunk_id, source_type, doc_path, chunk_index, title, content, content_sha256, release_id) "
         "VALUES ('doc:README.md-copy#0', 'project_doc', 'README.md', 0, 't', 'x', %s, %s)", ("a" * 64, release)),
        # Unknown release.
        ("INSERT INTO rag_chunk (chunk_id, source_type, doc_path, chunk_index, title, content, content_sha256, release_id) "
         "VALUES ('doc:new.md#0', 'project_doc', 'new.md', 0, 't', 'x', %s, 'nope')", ("a" * 64,)),
        # Unregistered embedding model.
        ("INSERT INTO rag_embedding (chunk_id, embedding_model, content_sha256, embedding) "
         "SELECT chunk_id, 'unregistered', content_sha256, embedding FROM rag_embedding LIMIT 1", None),
        # Wrong vector size.
        ("INSERT INTO rag_embedding_model (embedding_model, dimensions) VALUES ('big', 1024)", None),
    ]
    for sql, params in probes:
        with pytest.raises(psycopg.Error):
            with conn.transaction():
                conn.execute(sql, params)


def test_legacy_single_table_index_is_migrated(conn):
    """A Sprint 3 draft database kept the vector in rag_chunk. Its vectors move without re-embedding."""
    for table in ("rag_index_run", "rag_embedding", "rag_chunk"):
        conn.execute(f"DROP TABLE {table} CASCADE")
    conn.execute("""CREATE TABLE rag_chunk (
        chunk_id text PRIMARY KEY,
        source_type text NOT NULL CHECK (source_type IN ('public_message', 'project_doc')),
        message_id text REFERENCES public_message (message_id),
        doc_path text, title text NOT NULL, content text NOT NULL, content_sha256 text NOT NULL,
        embedding_model text NOT NULL, embedding vector(768) NOT NULL,
        indexed_at timestamptz NOT NULL DEFAULT now())""")
    message = conn.execute("SELECT m.message_id, m.body FROM public_message m JOIN split_assignment s "
                           "USING (message_id) WHERE s.split = 'train' ORDER BY message_id LIMIT 1").fetchone()
    rows = [(store.message_chunk_id(message["message_id"]), "public_message", message["message_id"], None,
             message["body"]),
            ("doc:README.md#3", "project_doc", None, "README.md", "Legacy section.")]
    for chunk_id, source_type, message_id, doc_path, content in rows:
        conn.execute(
            "INSERT INTO rag_chunk VALUES (%s, %s, %s, %s, 't', %s, %s, 'nomic-embed-text', %s::vector, now())",
            (chunk_id, source_type, message_id, doc_path, content, build_index.sha(content),
             store.vector_literal(fake_vector(content))))
    store.ensure_schema(conn)
    store.ensure_schema(conn)
    columns = {row["column_name"] for row in conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = 'rag_chunk'").fetchall()}
    assert "embedding" not in columns and {"release_id", "chunk_index", "updated_at"} <= columns
    doc = conn.execute("SELECT chunk_index, release_id FROM rag_chunk WHERE chunk_id = 'doc:README.md#3'").fetchone()
    assert doc == {"chunk_index": 3, "release_id": store.current_release()}
    hit = search(conn, "Legacy section.", k=1, model="nomic-embed-text")[0]
    assert hit["chunk_id"] == "doc:README.md#3" and hit["similarity"] == 1.0


def test_status_counts_shape(conn, docs_root, embed_calls):
    build(conn, docs_root)
    counts = store.index_counts(conn)
    messages = next(row for row in counts if row["source_type"] == "public_message")
    assert messages == {"source_type": "public_message", "release_id": store.current_release(),
                        "embedding_model": MODEL, "chunks": LIMIT, "fresh": LIMIT, "stale": 0}
    json.dumps(counts)
