"""Explorer API checks that do not need PostgreSQL or a running model."""
import importlib
import logging
import sys
from pathlib import Path

from fastapi.testclient import TestClient

local_backend = Path(__file__).resolve().parents[1] / "backend"
if local_backend.is_dir():
    sys.path.insert(0, str(local_backend))

api = importlib.import_module("app.main")
ollama = importlib.import_module("app.rag.ollama")
pipeline = importlib.import_module("app.rag.pipeline")

ROOT = Path(__file__).resolve().parents[1]
SECRET = "private-question-text-9f3c2a"


class Audit:
    def __init__(self):
        self.sql = ""
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql, params=None):
        self.sql = sql
        self.params = params


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.messages = []

    def emit(self, record):
        self.messages.append(record.getMessage())
        if record.args:
            self.messages.append(str(record.args))


def source(chunk_id):
    return {"chunk_id": chunk_id, "source_type": "project_doc", "title": "Model card",
            "content": "Model sms-tfidf-lr-v1 is TF-IDF and logistic regression.",
            "label": None, "split": None, "similarity": 0.9}


def test_audit_table_does_not_store_question_text():
    sql = (ROOT / "database/002_rag.sql").read_text(encoding="utf-8")
    table = sql.split("CREATE TABLE IF NOT EXISTS rag_query_log", 1)[1].split(");", 1)[0].lower()
    for column in ("question", "body", "content", "prompt"):
        assert column not in table
    assert "quarantine" not in sql.lower()
    assert "correction" not in sql.lower()


def test_private_message_routes_stay_closed(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_DB", "false")
    with TestClient(api.app) as client:
        for path in ("/classify", "/messages", "/quarantine", "/corrections", "/preferences"):
            response = client.post(path, json={"text": "this private sms stays in the browser"})
            assert response.status_code == 404


def test_invalid_request_does_not_echo_the_question(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_DB", "false")
    handler = Capture()
    logging.getLogger().addHandler(handler)
    api.logger.addHandler(handler)
    try:
        with TestClient(api.app) as client:
            response = client.post("/explorer/ask", json={"question": SECRET, "strategy": "made-up"})
        assert response.status_code == 422
        assert response.json()["detail"] == "Invalid request."
        assert SECRET not in response.text
        assert SECRET not in " ".join(handler.messages)
    finally:
        logging.getLogger().removeHandler(handler)
        api.logger.removeHandler(handler)


def test_unavailable_model_is_a_503_without_the_question(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_DB", "false")

    def fail(*_args, **_kwargs):
        raise ollama.LLMUnavailable(f"prompt contained {SECRET}")

    monkeypatch.setattr(api, "connect", lambda: Audit())
    monkeypatch.setattr(pipeline, "retrieve", lambda *args, **kwargs: [])
    monkeypatch.setattr(ollama, "chat", fail)
    handler = Capture()
    api.logger.addHandler(handler)
    try:
        with TestClient(api.app) as client:
            response = client.post("/rag/ask", json={"question": SECRET, "strategy": "zero_shot"})
        assert response.status_code == 503
        assert SECRET not in response.text
        assert "unavailable" in response.json()["detail"].lower()
        assert SECRET not in " ".join(handler.messages)
    finally:
        api.logger.removeHandler(handler)


def test_invalid_model_json_is_reported_and_not_logged(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_DB", "false")
    audit = Audit()

    def fake_chat(messages, schema=None, temperature=0.0, timeout=170):
        assert SECRET in messages[-1]["content"]
        return (f"not json at all, cites doc:missing#4. question was {SECRET}", {"llm_ms": 3, "prompt_tokens": 1, "output_tokens": 1})

    monkeypatch.setattr(pipeline, "retrieve", lambda *args, **kwargs: [source("doc:manifest#2")])
    monkeypatch.setattr(ollama, "chat", fake_chat)
    monkeypatch.setattr(api, "connect", lambda: audit)
    handler = Capture()
    api.logger.addHandler(handler)
    try:
        with TestClient(api.app) as client:
            response = client.post("/rag/ask", json={"question": SECRET, "strategy": "few_shot"})
        body = response.json()
        assert response.status_code == 200
        assert body["json_valid"] is False
        assert body["response"]["error"] == "invalid_model_output"
        assert body["cited_ids"] == []
        assert body["unsupported_citations"] == ["doc:missing#4"]
        assert SECRET not in audit.sql
        assert SECRET not in repr(audit.params)
        assert "question" not in audit.sql.lower()
        assert SECRET not in " ".join(handler.messages)
    finally:
        api.logger.removeHandler(handler)


def test_citations_kept_in_the_response_were_retrieved(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_DB", "false")
    audit = Audit()
    answer = {
        "answer": "TF-IDF and logistic regression [doc:manifest#2]. Also [msg:not-retrieved].",
        "cited_sources": ["doc:manifest#2", "msg:not-retrieved"],
        "insufficient_context": False,
        "confidence": "high",
    }

    def fake_chat(messages, schema=None, temperature=0.0, timeout=170):
        import json
        return (json.dumps(answer), {"llm_ms": 4, "prompt_tokens": 2, "output_tokens": 2})

    monkeypatch.setattr(pipeline, "retrieve", lambda *args, **kwargs: [source("doc:manifest#2")])
    monkeypatch.setattr(ollama, "chat", fake_chat)
    monkeypatch.setattr(api, "connect", lambda: audit)
    with TestClient(api.app) as client:
        zero = client.post("/rag/ask", json={"question": "Which algorithm scores messages?", "strategy": "zero_shot"})
        few = client.post("/rag/ask", json={"question": "Which algorithm scores messages?", "strategy": "few_shot"})
    for response in (zero, few):
        body = response.json()
        assert response.status_code == 200
        assert body["json_valid"] is True
        assert body["cited_ids"] == ["doc:manifest#2"]
        assert body["response"]["cited_sources"] == ["doc:manifest#2"]
        assert "msg:not-retrieved" not in body["response"]["answer"]
        assert body["unsupported_citations"] == ["msg:not-retrieved"]
        assert body["grounded"] is False
    assert "Which algorithm" not in audit.sql
    assert "Which algorithm" not in repr(audit.params)


def test_label_filters_are_validated(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_DB", "false")
    with TestClient(api.app) as client:
        # A label filter in explain mode would decide the neighbour vote in advance.
        explain = client.post("/explorer/ask", json={"question": "WIN a prize now", "mode": "explain", "label": "spam"})
        docs_only = client.post("/explorer/search", json={"query": "seed", "source": "project_doc", "label": "ham"})
        unknown = client.post("/explorer/search", json={"query": "seed", "label": "phishing"})
    assert explain.status_code == 422
    assert docs_only.status_code == 422
    assert unknown.status_code == 422


def test_search_passes_label_filter_and_returns_metadata(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_DB", "false")
    seen = {}

    def fake_search(conn, vector, k, types, model, labels=None):
        seen.update(k=k, types=types, labels=labels)
        return [{**source("msg:0123456789ab"), "source_type": "public_message", "label": "spam",
                 "metadata": {"message_id": "0123456789ab", "source_row": 7}}]

    monkeypatch.setattr(ollama, "embed", lambda texts, kind: [[0.0] * 768])
    monkeypatch.setattr(api.store, "search", fake_search)
    monkeypatch.setattr(api, "connect", lambda: Audit())
    with TestClient(api.app) as client:
        response = client.post("/rag/search", json={"query": "free prize", "k": 3, "label": "spam"})
    assert response.status_code == 200
    assert seen == {"k": 3, "types": ["public_message"], "labels": ["spam"]}
    body = response.json()
    assert body["label"] == "spam" and body["results"][0]["metadata"]["source_row"] == 7


def test_ask_sources_keep_metadata(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_DB", "false")
    hit = {**source("doc:manifest#2"), "metadata": {"doc_path": "data/processed/manifest.json", "chunk_index": 2}}
    answer = {"answer": "Logistic regression [doc:manifest#2].", "cited_sources": ["doc:manifest#2"],
              "insufficient_context": False, "confidence": "high"}
    captured = {}

    def fake_retrieve(conn, question, mode, k, labels=None):
        captured["labels"] = labels
        return [hit]

    import json
    monkeypatch.setattr(pipeline, "retrieve", fake_retrieve)
    monkeypatch.setattr(ollama, "chat", lambda *a, **kw: (json.dumps(answer), {"llm_ms": 1, "prompt_tokens": 1, "output_tokens": 1}))
    monkeypatch.setattr(api, "connect", lambda: Audit())
    with TestClient(api.app) as client:
        body = client.post("/rag/ask", json={"question": "Which algorithm?", "label": "ham"}).json()
    assert captured["labels"] == ["ham"]
    assert body["labels"] == ["ham"]
    assert body["sources"][0]["metadata"]["chunk_index"] == 2
