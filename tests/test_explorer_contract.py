"""Public Explorer contract checks with isolated API and model doubles."""
import importlib
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
api = importlib.import_module("app.main")
pipeline = importlib.import_module("app.rag.pipeline")
store = importlib.import_module("app.rag.store")


class Connection:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, *_args):
        return self


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_DB", "false")
    monkeypatch.setattr(api, "connect", Connection)
    with TestClient(api.app) as test_client:
        yield test_client


def test_empty_vector_index_falls_back_with_same_public_label(client, monkeypatch):
    calls = []
    monkeypatch.setenv("SCARD_EXPLORER_RETRIEVER", "vector")
    monkeypatch.setattr(importlib.import_module("app.db"), "connect", Connection)
    monkeypatch.setattr(api.ollama, "embed", lambda *args, **kwargs: [[1.0]])

    def search(conn, vector, k, types, model, labels=None, distinct_messages=False):
        calls.append((k, types, labels, distinct_messages))
        return []

    monkeypatch.setattr(store, "search", search)
    response = client.post("/explorer/search", json={
        "query": "prize offers", "source": "public_message", "label": "spam", "k": 3})
    assert response.status_code == 200
    assert calls == [(9, ["public_message"], ["spam"], True)]
    body = response.json()
    assert body["retrieval_method"] == "bundled_bm25"
    assert len(body["results"]) == 3 and all(r["label"] == "spam" for r in body["results"])


def test_invalid_filter_rejects_without_echoing_query(client):
    response = client.post("/explorer/search", json={
        "query": "DO-NOT-ECHO-MY-QUERY", "label": "not-a-label"})
    assert response.status_code == 422
    assert "DO-NOT-ECHO-MY-QUERY" not in response.text


def test_generation_preserves_source_metadata_and_public_scope(client, monkeypatch):
    chunk = {"chunk_id": "msg:abc#0", "source_type": "public_message",
             "title": "Public spam example", "content": "Win a concert ticket",
             "label": "spam", "split": "train", "similarity": 0.8,
             "message_id": "abc", "source_row": 42,
             "source_url": "https://archive.ics.uci.edu/dataset/228/sms+spam+collection"}
    scopes = []

    def retrieve(question, k, labels=None):
        scopes.append((k, labels))
        return [chunk], "bundled_bm25"

    def chat(messages, **kwargs):
        assert chunk["content"] in messages[-1]["content"]
        return json.dumps({"selected": [1]}), {
            "llm_ms": 1, "prompt_tokens": 10, "output_tokens": 5}

    monkeypatch.setattr(api.public_explorer, "retrieve", retrieve)
    monkeypatch.setattr(api.ollama, "chat", chat)
    response = client.post("/explorer/ask", json={
        "question": "What prize is offered?", "k": 3, "summary_mode": "llm",
        "source": "public_message", "label": "spam"})
    body = response.json()
    assert response.status_code == 200
    assert scopes == [(3, ["spam"])]
    assert body["model_status"] == "used" and body["summary_method"] == "llm_selected_quotes"
    assert body["evidence"] == [{"chunk_id": chunk["chunk_id"], "quote": chunk["content"]}]
    assert body["sources"][0]["source_row"] == 42
    assert body["sources"][0]["message_id"] == "abc"
    assert body["sources"][0]["source_url"] == chunk["source_url"]
    assert body["cited_ids"] == ["msg:abc#0"]


def test_source_rendering_masks_direct_contacts():
    class Rows(Connection):
        def fetchall(self):
            return [{"chunk_id": "msg:source#0", "source_type": "public_message", "title": "Public spam example",
                     "similarity": 0.812345, "content": "Visit https://example.org or a@example.org",
                     "label": "spam", "split": "train", "message_id": "a" * 64, "source_row": 4,
                     "doc_path": None, "chunk_index": 0, "release_id": "test-release",
                     "content_sha256": "b" * 64, "updated_at": None}]

    rows = store.search(Rows(), [1.0], 3, ["public_message"], "test-model")
    assert "https://example.org" not in rows[0]["content"]
    assert "a@example.org" not in rows[0]["content"]
    assert rows[0]["similarity"] == 0.8123


def test_all_label_alias_preserves_any_contract():
    assert api.SearchRequest(query="prize", label="all").label == "any"
    assert api.AskRequest(question="prize", label="all").label == "any"
    assert api.label_filter("any") is None
    assert api.label_filter("spam") == ["spam"]


def test_public_scope_uses_distinct_message_retrieval(monkeypatch):
    calls = []
    monkeypatch.setattr(pipeline.ollama, "embed", lambda *_: [[1.0]])
    def search(conn, vector, k, types, model, **kwargs):
        calls.append((k, types, kwargs))
        return []
    monkeypatch.setattr(store, "search", search)
    assert pipeline.retrieve(Connection(), "prize", "ask", 3, labels=["spam"],
                             source="public_message") == []
    assert calls == [(3, ["public_message"], {"labels": ["spam"], "distinct_messages": True})]


def test_unrelated_high_similarity_vector_cannot_be_reported_as_evidence(client, monkeypatch):
    monkeypatch.setenv("SCARD_EXPLORER_RETRIEVER", "vector")
    monkeypatch.setattr(importlib.import_module("app.db"), "connect", Connection)
    monkeypatch.setattr(api.ollama, "embed", lambda *args, **kwargs: [[1.0]])
    monkeypatch.setattr(store, "search", lambda *args, **kwargs: [
        {"chunk_id": "msg:unrelated", "content": "Hi, I will see you later.", "similarity": 0.99}])
    result = client.post("/explorer/ask", json={"question": "qzxabc nonexistentzz"}).json()
    assert result["retrieval_method"] == "bundled_bm25"
    assert result["response"]["insufficient_context"] and not result["evidence"]
