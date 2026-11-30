"""Integration checks for a DISPOSABLE configured PostgreSQL database.

Run with DATABASE_URL, or explicitly set SCARD_TEST_DATABASE=1 to use DB_*.
The session fixture imports the bundled baseline before any test runs. The
suite never erases an existing database; constraint/corruption probes roll back.
"""
import importlib
import json
import os
from contextlib import nullcontext
from pathlib import Path
import sys

import psycopg
import pytest
from fastapi.testclient import TestClient


local_backend = Path(__file__).resolve().parents[1] / "backend"
if local_backend.is_dir():
    sys.path.insert(0, str(local_backend))

bootstrap_module = importlib.import_module("app.bootstrap")
api = importlib.import_module("app.main")
from app.db import connect
from app.queries import QUERIES


pytestmark = pytest.mark.skipif(
    not (os.getenv("DATABASE_URL") or os.getenv("SCARD_TEST_DATABASE") == "1"),
    reason="Set DATABASE_URL or SCARD_TEST_DATABASE=1 for a disposable test database",
)


@pytest.fixture(scope="session", autouse=True)
def public_baseline():
    """Every test may run independently; none relies on another test importing."""
    bootstrap_module.bootstrap()
    root = bootstrap_module.project_root()
    return {
        "manifest": json.loads((root / "data/processed/manifest.json").read_text(encoding="utf-8")),
        "model": json.loads((root / "frontend/public/model.json").read_text(encoding="utf-8")),
    }


def table_counts():
    tables = (
        "dataset_source", "public_message", "split_assignment", "model_registry",
        "filter_profile", "evaluation_result", "test_prediction",
    )
    with connect() as conn:
        return {table: conn.execute(f"SELECT count(*)::integer AS n FROM {table}").fetchone()["n"]
                for table in tables}


def test_bootstrap_is_idempotent(public_baseline):
    before = table_counts()
    bootstrap_module.bootstrap()
    assert table_counts() == before
    manifest = public_baseline["manifest"]
    assert before == {
        "dataset_source": 1, "public_message": manifest["clean_rows"],
        "split_assignment": manifest["clean_rows"], "model_registry": 1,
        "filter_profile": len(manifest["profiles"]),
        "evaluation_result": 2 * len(manifest["profiles"]),
        "test_prediction": manifest["split_counts"]["test"],
    }


def test_demo_queries_match_frozen_release(public_baseline):
    manifest = public_baseline["manifest"]
    with connect() as conn:
        results = {name: conn.execute(query["sql"]).fetchall() for name, query in QUERIES.items()}
    split_totals = {}
    label_totals = {}
    for row in results["distribution"]:
        assert row["source"] == manifest["dataset"]
        split_totals[row["split"]] = split_totals.get(row["split"], 0) + row["messages"]
        label_totals[row["label"]] = label_totals.get(row["label"], 0) + row["messages"]
    assert split_totals == manifest["split_counts"]
    assert label_totals == manifest["label_counts"]
    metrics = {row["profile"]: row for row in results["metrics"]}
    assert len(metrics) == len(manifest["profiles"])
    for profile in manifest["profiles"]:
        row = metrics[profile["name"]]
        for key in ("tp", "fp", "tn", "fn", "recall", "false_positive_rate"):
            assert row[key] == pytest.approx(profile["test"][key], abs=1e-12)
        assert sum(row[key] for key in ("tp", "fp", "tn", "fn")) == manifest["split_counts"]["test"]
    protect = next(p for p in manifest["profiles"] if p["profile_id"] == "protect")
    assert len(results["false_positives"]) == protect["test"]["fp"]
    assert all(row["body"] and row["spam_score"] >= protect["threshold"]
               for row in results["false_positives"])
    assert results["model_registry"] == [{
        "model_id": manifest["model_id"], "algorithm": public_baseline["model"]["algorithm"],
        "feature_count": manifest["features"], "model_sha256": manifest["model_sha256"],
        "training_source": manifest["dataset"],
    }]


def test_incomplete_retained_database_is_rejected(public_baseline):
    """A full message count cannot hide a missing evaluation or prediction."""
    manifest, model = public_baseline["manifest"], public_baseline["model"]
    probes = (
        ("DELETE FROM evaluation_result WHERE profile_id = 'protect' AND split = 'test'", "evaluation results"),
        ("DELETE FROM test_prediction WHERE message_id = (SELECT message_id FROM test_prediction LIMIT 1)",
         "test predictions"),
    )
    with connect() as conn:
        for sql, component in probes:
            try:
                conn.execute(sql)
                with pytest.raises(RuntimeError, match=component):
                    bootstrap_module.validate_public_data(conn, manifest, model, manifest["model_sha256"])
            finally:
                conn.rollback()
    bootstrap_module.bootstrap()


def test_model_version_cannot_be_reused_for_different_artifact(monkeypatch):
    with connect() as conn:
        try:
            conn.execute("UPDATE model_registry SET model_sha256 = %s", ("0" * 64,))
            # Use this uncommitted transaction so the probe never persists.
            monkeypatch.setattr(bootstrap_module, "connect", lambda: nullcontext(conn))
            with pytest.raises(RuntimeError, match="different artifact digest"):
                bootstrap_module.bootstrap()
        finally:
            conn.rollback()


@pytest.mark.parametrize("sql, params, exception", [
    ("UPDATE public_message SET label = %s WHERE message_id = (SELECT message_id FROM public_message LIMIT 1)",
     ("invalid-label",), psycopg.errors.CheckViolation),
    ("INSERT INTO split_assignment (message_id, split) VALUES (%s, %s)",
     ("missing-public-message", "test"), psycopg.errors.ForeignKeyViolation),
    ("UPDATE filter_profile SET threshold = %s WHERE profile_id = 'protect'",
     (1.5,), psycopg.errors.CheckViolation),
    ("UPDATE test_prediction SET spam_score = %s WHERE message_id = (SELECT message_id FROM test_prediction LIMIT 1)",
     (-0.1,), psycopg.errors.CheckViolation),
])
def test_database_constraints(sql, params, exception):
    with connect() as conn:
        try:
            with pytest.raises(exception):
                conn.execute(sql, params)
        finally:
            conn.rollback()


def test_training_messages_cannot_have_test_predictions(public_baseline):
    with connect() as conn:
        train_id = conn.execute("SELECT message_id FROM split_assignment WHERE split = 'train' LIMIT 1").fetchone()["message_id"]
        try:
            with pytest.raises(psycopg.errors.RaiseException, match="only for the test split"):
                conn.execute("INSERT INTO test_prediction (model_id, message_id, spam_score) VALUES (%s, %s, %s)",
                             (public_baseline["manifest"]["model_id"], train_id, 0.5))
        finally:
            conn.rollback()


def test_api_exposes_public_read_only_demo(public_baseline):
    with connect() as conn:
        tables = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        ).fetchall()
    assert not {row["table_name"] for row in tables}.intersection(
        {"user", "users", "private_message", "feedback", "quarantine"}
    )
    with TestClient(api.app) as client:
        assert client.get("/health").json()["status"] == "OK"
        readiness = client.get("/ready").json()
        assert (readiness["status"], readiness["database"], readiness["public_messages"]) == (
            "OK", "connected", public_baseline["manifest"]["clean_rows"])
        summary = client.get("/summary")
        assert summary.status_code == 200
        assert summary.json()["dataset"][0]["cleaned_rows"] == public_baseline["manifest"]["clean_rows"]
        for name, query in QUERIES.items():
            response = client.get(f"/demo/{name}")
            assert response.status_code == 200
            assert response.json()["sql"] == query["sql"]
            assert response.json()["rows"]
        assert client.get("/demo/arbitrary-sql").status_code == 404
        assert client.get("/samples", params={"label": "spam' OR '1'='1"}).status_code == 422
        for path in ("/classify", "/messages", "/quarantine", "/corrections", "/preferences"):
            assert client.post(path, json={"text": "private test message"}).status_code == 404
        assert client.post("/demo/metrics", json={"sql": "DELETE FROM public_message"}).status_code == 405
        for label in ("ham", "spam"):
            response = client.get("/samples", params={"label": label})
            assert response.status_code == 200
            rows = response.json()
            assert len(rows) == 4
            assert all(row["label"] == label for row in rows)
            with connect() as conn:
                for row in rows:
                    assert conn.execute(
                        """SELECT count(*)::integer AS n FROM public_message m
                           JOIN split_assignment s USING (message_id)
                           WHERE m.body = %s AND m.label = %s AND s.split = 'train'""",
                        (row["body"], label),
                    ).fetchone()["n"] == 1


def test_database_errors_are_sanitized(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_DB", "false")
    secret = "sentinel-password-that-must-not-leak"

    def unavailable():
        raise RuntimeError(f"connection failed with password {secret}")

    monkeypatch.setattr(api, "connect", unavailable)
    with TestClient(api.app) as client:
        assert client.get("/health").status_code == 200
        for path in ("/ready", "/summary", "/demo/metrics", "/samples"):
            response = client.get(path)
            assert response.status_code == 200
            assert secret not in response.text
        assert client.get("/ready").json()["database"] == "bundled-sqlite"


def test_empty_database_is_not_ready(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_DB", "false")
    monkeypatch.setattr(api, "read_rows", lambda *_args, **_kwargs: ([{"messages": 0}], "PostgreSQL"))
    with TestClient(api.app) as client:
        assert client.get("/health").status_code == 200
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json()["detail"] == "Public dataset has not been imported"
