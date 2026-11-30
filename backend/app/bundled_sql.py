"""Read-only SQL over the same versioned files used by the PostgreSQL importer."""
import sqlite3
from threading import Lock

from .bootstrap import load_messages, load_predictions, release_files, sql_statements


class BundledSQL:
    def __init__(self, root):
        manifest, model, digest = release_files(root)
        messages, splits = load_messages(root / "data/processed/public_messages.csv")
        predictions = load_predictions(root / "data/processed/test_predictions.csv")
        self._lock = Lock()
        self._db = db = sqlite3.connect(":memory:", check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        for ddl in sql_statements((root / "database/001_schema.sql").read_text(encoding="utf-8")):
            if ddl.startswith(("CREATE TABLE ", "CREATE INDEX ")):
                db.execute(ddl)
        db.execute("""CREATE VIEW public_split_counts AS
            SELECT s.split, m.label, COUNT(*) AS messages
            FROM public_message m JOIN split_assignment s USING (message_id)
            GROUP BY s.split, m.label""")
        db.execute("INSERT INTO dataset_source VALUES (?, ?, ?, ?, ?)",
                   (manifest["dataset"], manifest["source_url"], manifest["raw_rows"],
                    manifest["clean_rows"], manifest["dataset_sha256"]))
        db.executemany("INSERT INTO public_message VALUES (?, ?, ?, ?)", messages)
        db.executemany("INSERT INTO split_assignment VALUES (?, ?)", splits)
        model_id = manifest["model_id"]
        db.execute("INSERT INTO model_registry VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (model_id, model["algorithm"], model["format_version"], model["intercept"],
                    digest, manifest["features"], manifest["seed"]))
        db.executemany("INSERT INTO test_prediction VALUES (?, ?, ?)",
                       ((model_id, mid, score) for mid, score in predictions))
        for profile in model["profiles"]:
            db.execute("INSERT INTO filter_profile VALUES (?, ?, ?, ?, ?)",
                       (profile["profile_id"], model_id, profile["name"],
                        profile["fpr_limit"], profile["threshold"]))
            for split in ("test", "validation"):
                stats = profile[split]
                fields = ("tn", "fp", "fn", "tp", "accuracy", "precision", "recall", "false_positive_rate")
                db.execute("INSERT INTO evaluation_result VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (model_id, profile["profile_id"], split, *(stats[key] for key in fields)))
        db.commit()
        db.execute("PRAGMA query_only=ON")

    def rows(self, sql, params=()):
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, params)]

    def close(self):
        self._db.close()
