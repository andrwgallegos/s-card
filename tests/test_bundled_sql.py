"""Exercise the public views when no database server or model service is installed."""
import importlib
from pathlib import Path
import sqlite3
import sys

from fastapi.testclient import TestClient
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
api = importlib.import_module("app.main")


def test_bundled_sql_uses_frozen_release_and_has_no_write_path(monkeypatch):
    monkeypatch.setenv("SCARD_PUBLIC_DB", "sqlite")
    with TestClient(api.app) as client:
        readiness = client.get("/ready").json()
        assert readiness["database"] == "bundled-sqlite"
        assert readiness["public_messages"] == 5159
        expected = {"distribution": 6, "metrics": 2, "false_positives": 5, "model_registry": 1}
        for name, count in expected.items():
            data = client.get(f"/demo/{name}").json()
            assert len(data["rows"]) == count
            assert data["engine"] == "SQLite (bundled release)"
            assert data["sql"] == api.QUERIES[name]["sql"]
        assert sum(row["messages"] for row in client.get("/demo/distribution").json()["rows"]) == 5159
        assert [row["tp"] for row in client.get("/demo/metrics").json()["rows"]] == [111, 118]
        assert client.get("/summary").json()["dataset"][0]["raw_rows"] == 5574
        assert len(client.get("/samples?label=ham").json()) == 4
        assert client.get("/samples?label=unknown").status_code == 422
        assert client.post("/demo/metrics", json={"sql": "SELECT 1"}).status_code == 405
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            api.app.state.bundled.rows("DELETE FROM evaluation_result")


def test_optional_database_failure_keeps_sql_available(monkeypatch):
    monkeypatch.setenv("SCARD_PUBLIC_DB", "postgres")

    def missing():
        raise OSError("unreachable host")

    monkeypatch.setattr(api, "bootstrap", missing)
    with TestClient(api.app) as client:
        assert client.get("/ready").json()["database"] == "bundled-sqlite"
        assert client.get("/demo/metrics").json()["engine"] == "SQLite (bundled release)"


def test_public_training_lookup_masks_contacts_and_excludes_evaluation_records(monkeypatch):
    import csv
    monkeypatch.setenv("SCARD_PUBLIC_DB", "sqlite")
    with (api.project_root() / "data/processed/public_messages.csv").open(encoding="utf8") as source:
        rows = list(csv.DictReader(source))
    training = next(r for r in rows if r["source_row"] == "790")
    with TestClient(api.app) as client:
        base = "/explorer/messages/"
        found = client.get(base + training["message_id"])
        assert found.status_code == 200
        record = found.json()
        assert record["message_id"] == training["message_id"] and record["source_row"] == 790
        assert record["split"] == "train" and record["label"] == "spam"
        assert "[PHONE]" in record["display_text"] and "087018728737" not in found.text
        for split in ["validation", "test"]:
            held_out = next(r for r in rows if r["split"] == split)
            assert client.get(base + held_out["message_id"]).status_code == 404
        assert client.get(base + "0" * 64).status_code == 404
        assert client.get(base + "invalid").status_code == 422
