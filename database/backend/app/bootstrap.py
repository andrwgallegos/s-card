"""Transactional, repeatable public-data import and model registry setup."""
from pathlib import Path
import csv
import hashlib
import json
import os
from .db import connect

ROOT = Path(os.getenv("PROJECT_ROOT", Path(__file__).resolve().parents[2]))


def bootstrap():
    manifest = json.loads((ROOT / "data/processed/manifest.json").read_text())
    model_path = ROOT / "frontend/public/model.json"
    for name, key in [("public_messages.csv", "processed_sha256"), ("test_predictions.csv", "predictions_sha256")]:
        if hashlib.sha256((ROOT / "data/processed" / name).read_bytes()).hexdigest() != manifest[key]:
            raise ValueError("Public data digest differs from manifest. Re-run training.")
    if hashlib.sha256(model_path.read_bytes()).hexdigest() != manifest["model_sha256"]:
        raise ValueError("Model digest differs from the evaluation manifest. Re-run training.")
    with connect() as conn:
        conn.execute((ROOT / "database/001_schema.sql").read_text())
        existing = conn.execute("SELECT artifact_sha256 FROM model_release WHERE model_id=%s",
                                (manifest["model_id"],)).fetchone()
        if existing and existing["artifact_sha256"] != manifest["model_sha256"]:
            raise ValueError("Version already exists with different model bytes. Bump model_id before importing.")
        conn.execute("""INSERT INTO dataset_source VALUES (%s,%s,%s,%s,%s,%s)
          ON CONFLICT(source_id) DO UPDATE SET raw_rows=EXCLUDED.raw_rows,cleaned_rows=EXCLUDED.cleaned_rows""",
          ("uci-sms-v1", manifest["dataset"], manifest["source_url"], manifest["dataset_sha256"],
           manifest["raw_rows"], manifest["clean_rows"]))
        rows = list(csv.DictReader((ROOT / "data/processed/public_messages.csv").open(encoding="utf-8")))
        if len(rows) != manifest["clean_rows"]:
            raise ValueError("Public data row count differs from manifest")
        with conn.cursor() as cur:
            cur.executemany("""INSERT INTO public_message(message_id,source_id,source_row,label,body)
              VALUES (%s,'uci-sms-v1',%s,%s,%s) ON CONFLICT(message_id) DO NOTHING""",
              [(r["message_id"], int(r["source_row"]), r["label"], r["text"]) for r in rows])
            cur.executemany("""INSERT INTO split_assignment VALUES (%s,%s,42)
              ON CONFLICT(message_id) DO NOTHING""", [(r["message_id"], r["split"]) for r in rows])
        conn.execute("""INSERT INTO model_release(model_id,source_id,algorithm,artifact_sha256,
          artifact_path,feature_count,training_rows) VALUES (%s,'uci-sms-v1',%s,%s,%s,%s,%s)
          ON CONFLICT(model_id) DO NOTHING""", (manifest["model_id"], "TF-IDF and logistic regression",
          manifest["model_sha256"], "/public/model.json", manifest["features"], manifest["split_counts"]["train"]))
        predictions = list(csv.DictReader((ROOT / "data/processed/test_predictions.csv").open()))
        for p in manifest["profiles"]:
            conn.execute("""INSERT INTO evaluation_profile VALUES(%s,%s,%s)
              ON CONFLICT(profile_id) DO NOTHING""", (p["profile_id"], p["name"], p["fpr_limit"]))
            run_id = manifest["model_id"] + "-" + p["profile_id"]
            conn.execute("""INSERT INTO evaluation_run(run_id,model_id,profile_id,threshold)
              VALUES(%s,%s,%s,%s) ON CONFLICT(run_id) DO NOTHING""",
              (run_id, manifest["model_id"], p["profile_id"], p["threshold"]))
            with conn.cursor() as cur:
                cur.executemany("""INSERT INTO public_prediction(run_id,message_id,spam_score,predicted_label)
                  VALUES(%s,%s,%s,%s) ON CONFLICT(run_id,message_id) DO NOTHING""",
                  [(run_id, r["message_id"], float(r["spam_score"]),
                    "spam" if float(r["spam_score"]) >= p["threshold"] else "ham") for r in predictions])
    return manifest["clean_rows"]


if __name__ == "__main__":
    print(f"Imported or verified {bootstrap()} public SMS messages")
