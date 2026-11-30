"""Record one live explorer call and the error responses.

Retrieval is a fixed public passage so this can run without PostgreSQL.
The answer itself comes from the Ollama model named by OLLAMA_MODEL.
The script writes evidence/explorer/api_examples.json and prints log lines
so a reviewer can see that the question text is not in the routine log.
"""
import json
import logging
import os
import sys
from pathlib import Path

os.environ.setdefault("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
os.environ.setdefault("OLLAMA_MODEL", "qwen3:4b-instruct-2507-q8_0")
os.environ["BOOTSTRAP_DB"] = "false"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import main as api  # noqa: E402
from app.rag import ollama, pipeline  # noqa: E402

PASSAGES = {
    "q07": [{
        "chunk_id": "doc:manifest#2",
        "source_type": "project_doc",
        "title": "Model card",
        "content": ("Model sms-tfidf-lr-v1 is TF-IDF and logistic regression with 6,437 vocabulary "
                    "features. It runs in the browser from model.json."),
        "label": None,
        "split": None,
        "similarity": 0.91,
    }],
    "q09": [{
        "chunk_id": "doc:README.md#2",
        "source_type": "project_doc",
        "title": "Local storage",
        "content": ("Profile settings, exact-message corrections, and reversible quarantine stay in "
                    "browser storage (IndexedDB). They are not written to PostgreSQL or sent to the model."),
        "label": None,
        "split": None,
        "similarity": 0.88,
    }],
}

QUESTIONS = {
    "q07": "Which machine learning algorithm does S-Card use to score messages?",
    "q09": "Where are a user's corrections and quarantined messages stored?",
}


class Audit:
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


def live_case(client, question_id, strategy):
    question = QUESTIONS[question_id]
    audit = Audit()
    handler = Capture()
    root = logging.getLogger()
    root.addHandler(handler)
    api.logger.addHandler(handler)
    pipeline.retrieve = lambda *_args, **_kwargs: PASSAGES[question_id]
    api.connect = lambda: audit
    try:
        response = client.post("/explorer/ask", json={
            "question": question, "strategy": strategy, "k": 5, "use_retrieval": True,
        })
        body = response.json()
        logged = " ".join(handler.messages)
        return {
            "request": {"method": "POST", "path": "/explorer/ask",
                        "body": {"question": question, "strategy": strategy, "k": 5, "use_retrieval": True}},
            "status": response.status_code,
            "response": body,
            "question_in_routine_log": question in logged,
            "question_in_audit_sql": question in getattr(audit, "sql", ""),
            "question_in_audit_params": question in repr(getattr(audit, "params", "")),
        }
    finally:
        root.removeHandler(handler)
        api.logger.removeHandler(handler)


def error_cases(client):
    secret = "routine-log-must-not-store-this-question"
    saved = (pipeline.retrieve, ollama.chat, api.connect)
    handler = Capture()
    logging.getLogger().addHandler(handler)
    api.logger.addHandler(handler)
    try:
        pipeline.retrieve = lambda *_args, **_kwargs: PASSAGES["q07"]
        api.connect = lambda: Audit()

        def bad_json(*_args, **_kwargs):
            return ("this is not json and cites msg:not-a-real-message",
                    {"llm_ms": 1, "prompt_tokens": 1, "output_tokens": 1})

        ollama.chat = bad_json
        invalid = client.post("/explorer/ask", json={"question": secret, "strategy": "zero_shot"})

        def down(*_args, **_kwargs):
            raise ollama.LLMUnavailable("down")

        ollama.chat = down
        unavailable = client.post("/explorer/ask", json={"question": secret, "strategy": "few_shot"})
        rejected = client.post("/explorer/ask", json={"question": secret, "strategy": "not-a-strategy"})
        logged = " ".join(handler.messages)
        return {
            "invalid_model_output": {"status": invalid.status_code, "body": invalid.json()},
            "model_unavailable": {"status": unavailable.status_code, "body": unavailable.json()},
            "rejected_request": {"status": rejected.status_code, "body": rejected.json()},
            "secret_question_in_routine_log": secret in logged,
            "secret_question_in_error_bodies": secret in (invalid.text + unavailable.text + rejected.text),
        }
    finally:
        pipeline.retrieve, ollama.chat, api.connect = saved
        logging.getLogger().removeHandler(handler)
        api.logger.removeHandler(handler)


def main():
    with TestClient(api.app) as client:
        examples = {
            "model": ollama.llm_model(),
            "ollama": ollama.host(),
            "live": [
                live_case(client, "q07", "zero_shot"),
                live_case(client, "q07", "few_shot"),
                live_case(client, "q09", "zero_shot"),
                live_case(client, "q09", "few_shot"),
            ],
            "errors": error_cases(client),
        }
    out = ROOT / "evidence" / "explorer"
    out.mkdir(parents=True, exist_ok=True)
    path = out / "api_examples.json"
    path.write_text(json.dumps(examples, indent=2), encoding="utf-8")
    print(path)
    for item in examples["live"]:
        body = item["response"]
        print(item["request"]["body"]["strategy"], item["request"]["body"]["question"][:48],
              item["status"], "valid" if body.get("json_valid") else "invalid",
              body.get("cited_ids"), "log_leak" if item["question_in_routine_log"] else "log_clean")


if __name__ == "__main__":
    main()
