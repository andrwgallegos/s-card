import csv
import hashlib
import json
import os
from pathlib import Path

from .db import connect


def project_root():
    return Path(os.environ.get("PROJECT_ROOT", Path(__file__).resolve().parents[2]))


def sql_statements(script):
    statements, chunk, in_dollar = [], [], False
    for line in script.splitlines():
        stripped = line.strip()
        if not in_dollar and (not stripped or stripped.startswith("--")):
            continue
        if line.count("$$") % 2:
            in_dollar = not in_dollar
        chunk.append(line)
        if not in_dollar and stripped.endswith(";"):
            statements.append("\n".join(chunk))
            chunk = []
    if chunk or in_dollar:
        raise RuntimeError("Schema SQL ended inside an unfinished statement")
    return statements


def load_messages(path):
    messages, splits = [], []
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            messages.append((row["message_id"], int(row["source_row"]), row["label"], row["text"]))
            splits.append((row["message_id"], row["split"]))
    return messages, splits


def load_predictions(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return [(row["message_id"], float(row["spam_score"])) for row in csv.DictReader(handle)]


def require_digest(path, expected, label):
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected:
        raise RuntimeError(f"{label} digest does not match the manifest")
    return actual


def copy_rows(conn, sql, rows):
    with conn.cursor() as cur:
        with cur.copy(sql) as copy:
            for row in rows:
                copy.write_row(row)


def validate_public_data(conn, manifest, model, digest):
    """Refuse to serve an incomplete or incompatible persisted baseline.

    A retained volume must contain the matching splits, model, profiles and
    results, not merely the right number of messages. Validation is read-only;
    existing data is never silently erased or replaced on application startup.
    """
    def require(condition, component):
        if not condition:
            raise RuntimeError(
                f"Persisted public database does not match the bundled {component}. "
                "Check the database and model release before restarting."
            )

    sources = conn.execute(
        "SELECT name, source_url, raw_rows, cleaned_rows, dataset_sha256 FROM dataset_source"
    ).fetchall()
    require(sources == [{
        "name": manifest["dataset"], "source_url": manifest["source_url"],
        "raw_rows": manifest["raw_rows"], "cleaned_rows": manifest["clean_rows"],
        "dataset_sha256": manifest["dataset_sha256"],
    }], "dataset provenance")
    splits = conn.execute(
        "SELECT split, count(*)::integer AS n FROM split_assignment GROUP BY split"
    ).fetchall()
    require({row["split"]: row["n"] for row in splits} == manifest["split_counts"], "data splits")
    labels = conn.execute(
        "SELECT label, count(*)::integer AS n FROM public_message GROUP BY label"
    ).fetchall()
    require({row["label"]: row["n"] for row in labels} == manifest["label_counts"], "message labels")
    registry = conn.execute(
        """SELECT model_id, algorithm, format_version, intercept, model_sha256, feature_count, seed
           FROM model_registry WHERE model_id = %s""", (model["model_id"],)
    ).fetchone()
    require(registry == {
        "model_id": model["model_id"], "algorithm": model["algorithm"],
        "format_version": model["format_version"], "intercept": model["intercept"],
        "model_sha256": digest, "feature_count": manifest["features"], "seed": manifest["seed"],
    }, "model registry")
    profiles = conn.execute(
        "SELECT profile_id, name, fpr_limit, threshold FROM filter_profile WHERE model_id = %s ORDER BY profile_id",
        (model["model_id"],),
    ).fetchall()
    require(profiles == sorted([
        {key: profile[key] for key in ("profile_id", "name", "fpr_limit", "threshold")}
        for profile in model["profiles"]
    ], key=lambda profile: profile["profile_id"]), "filter profiles")
    results = conn.execute(
        """SELECT profile_id, split, tn, fp, fn, tp, accuracy, precision, recall, false_positive_rate
           FROM evaluation_result WHERE model_id = %s ORDER BY profile_id, split""",
        (model["model_id"],),
    ).fetchall()
    expected_results = sorted([
        {"profile_id": profile["profile_id"], "split": split_name, **profile[split_name]}
        for profile in model["profiles"] for split_name in ("validation", "test")
    ], key=lambda result: (result["profile_id"], result["split"]))
    require(results == expected_results, "evaluation results")
    prediction_counts = conn.execute(
        """SELECT count(*)::integer AS total,
                  count(*) FILTER (WHERE s.split = 'test')::integer AS test_only
           FROM test_prediction t JOIN split_assignment s USING (message_id)
           WHERE t.model_id = %s""", (model["model_id"],)
    ).fetchone()
    require(prediction_counts["total"] == prediction_counts["test_only"] == manifest["split_counts"]["test"],
            "test predictions")
    for profile in model["profiles"]:
        confusion = conn.execute(
            """SELECT
               count(*) FILTER (WHERE m.label = 'ham' AND t.spam_score < %s)::integer AS tn,
               count(*) FILTER (WHERE m.label = 'ham' AND t.spam_score >= %s)::integer AS fp,
               count(*) FILTER (WHERE m.label = 'spam' AND t.spam_score < %s)::integer AS fn,
               count(*) FILTER (WHERE m.label = 'spam' AND t.spam_score >= %s)::integer AS tp
               FROM test_prediction t JOIN public_message m USING (message_id)
               WHERE t.model_id = %s""",
            (profile["threshold"],) * 4 + (model["model_id"],),
        ).fetchone()
        require(confusion == {key: profile["test"][key] for key in ("tn", "fp", "fn", "tp")},
                f"{profile['profile_id']} test confusion matrix")


def import_public_data(conn, root, manifest, model, digest):
    messages, splits = load_messages(root / "data/processed/public_messages.csv")
    predictions = load_predictions(root / "data/processed/test_predictions.csv")
    test_ids = {message_id for message_id, split in splits if split == "test"}
    outside_test = sum(message_id not in test_ids for message_id, _score in predictions)
    if outside_test:
        raise RuntimeError(f"{outside_test} predictions are not in the test split")
    if len(messages) != manifest["clean_rows"] or len(predictions) != manifest["split_counts"]["test"]:
        raise RuntimeError("Processed public files do not match the manifest row counts")

    conn.execute(
        """INSERT INTO dataset_source (name, source_url, raw_rows, cleaned_rows, dataset_sha256)
           VALUES (%s, %s, %s, %s, %s)""",
        (manifest["dataset"], manifest["source_url"], manifest["raw_rows"], manifest["clean_rows"], manifest["dataset_sha256"]),
    )
    copy_rows(conn, "COPY public_message (message_id, source_row, label, body) FROM STDIN", messages)
    copy_rows(conn, "COPY split_assignment (message_id, split) FROM STDIN", splits)
    conn.execute(
        """INSERT INTO model_registry
           (model_id, algorithm, format_version, intercept, model_sha256, feature_count, seed)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (model["model_id"], model["algorithm"], model["format_version"], model["intercept"],
         digest, manifest["features"], manifest["seed"]),
    )
    for profile in model["profiles"]:
        conn.execute(
            """INSERT INTO filter_profile (profile_id, model_id, name, fpr_limit, threshold)
               VALUES (%s, %s, %s, %s, %s)""",
            (profile["profile_id"], model["model_id"], profile["name"], profile["fpr_limit"], profile["threshold"]),
        )
        for split_name in ("validation", "test"):
            stats = profile[split_name]
            conn.execute(
                """INSERT INTO evaluation_result
                   (model_id, profile_id, split, tn, fp, fn, tp, accuracy, precision, recall, false_positive_rate)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (model["model_id"], profile["profile_id"], split_name, stats["tn"], stats["fp"], stats["fn"], stats["tp"],
                 stats["accuracy"], stats["precision"], stats["recall"], stats["false_positive_rate"]),
            )
    copy_rows(
        conn,
        "COPY test_prediction (message_id, model_id, spam_score) FROM STDIN",
        [(message_id, model["model_id"], score) for message_id, score in predictions],
    )
    false_positives = conn.execute(
        """SELECT count(*)::integer AS n
           FROM public_message m
           JOIN split_assignment s USING (message_id)
           JOIN test_prediction t USING (message_id)
           JOIN filter_profile p ON p.profile_id = 'protect' AND p.model_id = t.model_id
           WHERE s.split = 'test' AND m.label = 'ham' AND t.spam_score >= p.threshold"""
    ).fetchone()["n"]
    protect = next(profile for profile in model["profiles"] if profile["profile_id"] == "protect")
    if false_positives != protect["test"]["fp"]:
        raise RuntimeError("Imported false-positive count does not match the protected profile")
    print(f"Imported {len(messages)} public messages", flush=True)


def release_files(root):
    manifest = json.loads((root / "data/processed/manifest.json").read_text(encoding="utf-8"))
    require_digest(root / "data/processed/public_messages.csv", manifest["processed_sha256"], "Processed messages")
    require_digest(root / "data/processed/test_predictions.csv", manifest["predictions_sha256"], "Test predictions")
    digest = require_digest(root / "frontend/public/model.json", manifest["model_sha256"], "Model artifact")
    model = json.loads((root / "frontend/public/model.json").read_text(encoding="utf-8"))
    if model["model_id"] != manifest["model_id"] or model["profiles"] != manifest["profiles"]:
        raise RuntimeError("Model metadata does not match the public-data manifest")
    return manifest, model, digest


def bootstrap():
    root = project_root()
    manifest, model, digest = release_files(root)
    schema = (root / "database/001_schema.sql").read_text(encoding="utf-8")
    with connect() as conn:
        # API and optional index worker can initialize the same fresh database.
        conn.execute("SELECT pg_advisory_xact_lock(54321026)")
        for statement in sql_statements(schema):
            conn.execute(statement)
        stored = conn.execute(
            "SELECT model_sha256 FROM model_registry WHERE model_id = %s",
            (manifest["model_id"],),
        ).fetchone()
        if stored and stored["model_sha256"] != digest:
            raise RuntimeError("Refusing to reuse an existing model version with a different artifact digest")
        count = conn.execute("SELECT count(*)::integer AS n FROM public_message").fetchone()["n"]
        if count == manifest["clean_rows"]:
            validate_public_data(conn, manifest, model, digest)
            return
        if count:
            raise RuntimeError("Public database already contains a different number of messages")
        import_public_data(conn, root, manifest, model, digest)
        validate_public_data(conn, manifest, model, digest)


if __name__ == "__main__":
    bootstrap()
