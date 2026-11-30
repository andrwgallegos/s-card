"""Reproduce the public SMS baseline. Never point this script at private messages."""
from pathlib import Path
import argparse
import csv
import hashlib
import json
import platform
import re
import time

import numpy as np
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[1]
TOKEN_PATTERN = r"(?u)\b[a-z0-9_]{2,}\b"


def normalize(text):
    return " ".join(text.lower().split())


def evaluate(labels, scores, threshold):
    tn, fp, fn, tp = confusion_matrix(labels, scores >= threshold, labels=[0, 1]).ravel()
    return {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp),
            "accuracy": float((tn + tp) / len(labels)),
            "precision": float(tp / (tp + fp)) if tp + fp else 0.0,
            "recall": float(tp / (tp + fn)), "false_positive_rate": float(fp / (fp + tn))}


def select_threshold(labels, scores, fpr_limit):
    # Validation only. Test labels never influence thresholds or vocabulary.
    choices = sorted(set([0.5, 1.0, *[float(x) for x in scores]]))
    eligible = [(evaluate(labels, scores, t)["recall"], -t, t) for t in choices
                if evaluate(labels, scores, t)["false_positive_rate"] <= fpr_limit]
    return max(eligible)[2]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=ROOT / "data/raw/SMSSpamCollection")
    args = parser.parse_args()
    records, seen, conflicts = [], {}, set()
    raw_rows = 0
    for line_number, line in enumerate(args.input.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        raw_rows += 1
        label, text = line.split("\t", 1)
        if label not in ("ham", "spam") or not text.strip():
            raise ValueError(f"Invalid public row {line_number}")
        digest = hashlib.sha256(normalize(text).encode()).hexdigest()
        if digest in seen:
            if seen[digest]["label"] != label:
                conflicts.add(digest)
            continue
        seen[digest] = {"message_id": digest, "source_row": line_number,
                        "label": label, "text": text.strip()}
    records = [r for digest, r in seen.items() if digest not in conflicts]
    records.sort(key=lambda r: r["message_id"])
    indices = np.arange(len(records))
    labels = np.array([r["label"] == "spam" for r in records], dtype=int)
    train_idx, rest = train_test_split(indices, test_size=0.4, stratify=labels, random_state=42)
    valid_idx, test_idx = train_test_split(rest, test_size=0.5, stratify=labels[rest], random_state=42)
    for split, ids in [("train", train_idx), ("validation", valid_idx), ("test", test_idx)]:
        for i in ids:
            records[i]["split"] = split
    texts = [r["text"] for r in records]
    vectorizer = TfidfVectorizer(token_pattern=TOKEN_PATTERN, max_features=12000,
                                 lowercase=True, norm="l2", dtype=np.float64)
    x_train = vectorizer.fit_transform([texts[i] for i in train_idx])
    estimator = LogisticRegression(C=4.0, solver="liblinear", random_state=42, max_iter=1000)
    estimator.fit(x_train, labels[train_idx])
    x_valid = vectorizer.transform([texts[i] for i in valid_idx])
    valid_scores = estimator.predict_proba(x_valid)[:, 1]
    profiles = [
        {"profile_id": "protect", "name": "Protect important messages", "fpr_limit": 0.005},
        {"profile_id": "catch", "name": "Catch more spam", "fpr_limit": 0.02},
    ]
    x_test = vectorizer.transform([texts[i] for i in test_idx])
    test_scores = estimator.predict_proba(x_test)[:, 1]
    for p in profiles:
        p["threshold"] = select_threshold(labels[valid_idx], valid_scores, p["fpr_limit"])
        p["validation"] = evaluate(labels[valid_idx], valid_scores, p["threshold"])
        p["test"] = evaluate(labels[test_idx], test_scores, p["threshold"])
    weights = estimator.coef_[0]
    vocabulary = {str(token): [float(vectorizer.idf_[idx]), float(weights[idx])]
                  for token, idx in sorted(vectorizer.vocabulary_.items())}
    model = {"model_id": "sms-tfidf-lr-v1", "format_version": 1,
             "algorithm": "TF-IDF and logistic regression", "intercept": float(estimator.intercept_[0]),
             "token_pattern": TOKEN_PATTERN, "features": vocabulary, "profiles": profiles,
             "scope": "Historical English SMS baseline. Score is uncalibrated. No phishing claim."}
    processed = ROOT / "data/processed"
    processed.mkdir(parents=True, exist_ok=True)
    with (processed / "public_messages.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["message_id", "source_row", "label", "text", "split"])
        w.writeheader(); w.writerows(records)
    with (processed / "test_predictions.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["message_id", "spam_score"])
        w.writeheader()
        w.writerows({"message_id": records[i]["message_id"], "spam_score": float(score)}
                    for i, score in zip(test_idx, test_scores))
    model_bytes = json.dumps(model, separators=(",", ":"), ensure_ascii=True).encode()
    (ROOT / "frontend/public/model.json").write_bytes(model_bytes)
    manifest = {"dataset": "UCI SMS Spam Collection", "source_url": "https://archive.ics.uci.edu/dataset/228/sms+spam+collection",
                "dataset_sha256": hashlib.sha256(args.input.read_bytes()).hexdigest(),
                "processed_sha256": hashlib.sha256((processed / "public_messages.csv").read_bytes()).hexdigest(),
                "predictions_sha256": hashlib.sha256((processed / "test_predictions.csv").read_bytes()).hexdigest(),
                "model_sha256": hashlib.sha256(model_bytes).hexdigest(), "model_id": model["model_id"],
                "raw_rows": raw_rows, "clean_rows": len(records), "duplicate_rows": raw_rows - len(seen),
                "conflicting_groups_removed": len(conflicts),
                "split_counts": {s: sum(r["split"] == s for r in records) for s in ["train", "validation", "test"]},
                "label_counts": {s: sum(r["label"] == s for r in records) for s in ["ham", "spam"]},
                "seed": 42, "features": len(vocabulary), "model_bytes": len(model_bytes),
                "python": platform.python_version(), "sklearn": sklearn.__version__, "profiles": profiles,
                "evaluation_scope": "Deduplicated public historical SMS. Near-duplicate campaigns may remain. No email, multilingual, phishing, mobile battery or production claims."}
    (processed / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
