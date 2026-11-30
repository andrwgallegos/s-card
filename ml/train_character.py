"""Fit an independent character-pattern reader on the frozen public SMS training split.

Usage: python ml/train_character.py --validate-only
       python ml/train_character.py
The final run also verifies both browser decision profiles against Python.
"""
import argparse
import csv
import hashlib
import io
import json
import re
import subprocess
from pathlib import Path

import numpy as np
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data/processed/public_messages.csv"
REGISTRY_SHA = "a0dfde8d8c3eea148fc9e80c97ad38002deb8d5072c561bf0d2b11fecead5b9a"
MODEL_FILE = ROOT / "frontend/public/character-model-v1.json"
REPORT_FILE = ROOT / "evidence/showcase/character-v1.json"
SUMMARY_FILE = ROOT / "frontend/public/character-evaluation-v1.json"
MODEL_ID = "sms-char-lr-v1"
# Same validation false-alarm ceilings as the two released word-model profiles.
BUDGETS = {"protect": 4, "catch": 18}
SEED = 42


def char_ngrams(text):
    """Characters inside ASCII words, padded at both ends. Discard specific digits."""
    for word in re.findall(r"[A-Za-z0-9]+", text):
        padded = " " + re.sub(r"[0-9]", "0", word.lower()) + " "
        for size in (3, 4, 5):
            for offset in range(len(padded) - size + 1):
                yield padded[offset:offset + size]


def needs_review(text, known):
    if not text.strip() or len(text.encode("utf-16-le")) > 10000 or text.strip().isdecimal():
        return True
    return bool(known < 3 or not re.search("[A-Za-z]", text))


def classify(rows, scores, known, threshold):
    counts = {label: {"spam": 0, "ham": 0, "review": 0} for label in ("spam", "ham")}
    for row, score, features in zip(rows, scores, known, strict=True):
        decision = ("review" if needs_review(row["text"], features)
                    else "spam" if score >= threshold else "ham")
        counts[row["label"]][decision] += 1
    return counts


def operating_point(rows, scores, known, budget):
    """Maximize caught spam, then minimize false alarms, on validation only."""
    usable = [i for i, row in enumerate(rows) if not needs_review(row["text"], known[i])]
    usable.sort(key=lambda i: -scores[i])
    grouped = {}
    for i in usable:
        group = grouped.setdefault(float(scores[i]), [0, 0])
        group[int(rows[i]["label"] == "ham")] += 1
    ordered = list(grouped)
    best = (0, 0, 1.0)
    tp = fp = 0
    for i, score in enumerate(ordered):
        n_spam, n_ham = grouped[score]
        tp += n_spam
        fp += n_ham
        if fp > budget:
            break
        # Midpoint keeps the operating point stable under a last-bit difference.
        next_score = ordered[i + 1] if i + 1 < len(ordered) else 0.0
        best = max(best, (tp, -fp, (score + next_score) / 2))
    return {"threshold": best[2], "caught_spam": best[0], "false_alarms": -best[1]}


def as_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validate-only", action="store_true", help="select settings without scoring test or writing files")
    args = parser.parse_args()
    raw = REGISTRY.read_bytes()
    if hashlib.sha256(raw).hexdigest() != REGISTRY_SHA:
        raise ValueError("Frozen SMS registry checksum mismatch")
    parts = {part: [] for part in ("train", "validation", "test")}
    for row in csv.DictReader(io.StringIO(raw.decode("utf-8"), newline="")):
        parts[row["split"]].append(row)
    train, val = parts["train"], parts["validation"]
    vectorizer = TfidfVectorizer(analyzer=char_ngrams, binary=True, min_df=2, max_features=5000, norm="l2")
    x_train = vectorizer.fit_transform([row["text"] for row in train])
    x_val = vectorizer.transform([row["text"] for row in val])
    y_train = [row["label"] == "spam" for row in train]
    trials = []
    selected = None
    for c in (4.0, 16.0):
        estimator = LogisticRegression(C=c, solver="liblinear", random_state=SEED, max_iter=1000)
        estimator.fit(x_train, y_train)
        scores = estimator.predict_proba(x_val)[:, 1]
        known = x_val.getnnz(axis=1)
        points = {key: operating_point(val, scores, known, limit) for key, limit in BUDGETS.items()}
        trials.append({"C": c, "validation": points})
        # Prioritize the protect profile, then catch. Prefer fewer total false alarms and lower C in a tie.
        ranking = (points["protect"]["caught_spam"], points["catch"]["caught_spam"],
                   -sum(point["false_alarms"] for point in points.values()), -c)
        if selected is None or ranking > selected[0]:
            selected = (ranking, c, estimator, points)
    _, c, estimator, points = selected
    print(json.dumps({"candidates": trials, "selected_C": c}, indent=2))
    if args.validate_only:
        return

    artifact = {
        "model_id": MODEL_ID, "format_version": 1,
        "intercept": float(estimator.intercept_[0]),
        "profiles": {key: point["threshold"] for key, point in points.items()},
        "features": {term: [round(float(vectorizer.idf_[idx]), 8), round(float(estimator.coef_[0, idx]), 8)]
                     for term, idx in vectorizer.vocabulary_.items()},
    }
    # Evaluate frozen settings. Never refit after reading any test scores.
    test = parts["test"]
    x_test = vectorizer.transform([row["text"] for row in test])
    test_scores = estimator.predict_proba(x_test)[:, 1]
    known = x_test.getnnz(axis=1)
    val_scores = estimator.predict_proba(x_val)[:, 1]
    results = {}
    for key, point in points.items():
        threshold = point["threshold"]
        results[key] = {"validation": classify(val, val_scores, x_val.getnnz(axis=1), threshold),
                        "test": classify(test, test_scores, known, threshold)}

    model_bytes = as_json(artifact).encode("utf-8")
    comparisons = []
    for split, matrix, probabilities in (
        ("train", x_train, estimator.predict_proba(x_train)[:, 1]),
        ("validation", x_val, val_scores), ("test", x_test, test_scores),
    ):
        for row, probability, n in zip(parts[split], probabilities, matrix.getnnz(axis=1), strict=True):
            comparisons.append({"split": split, "label": row["label"], "text": row["text"], "score": float(probability),
                                "review": needs_review(row["text"], n)})
    # Verify in memory before updating either release file.
    parity_run = subprocess.run(
        ["node", str(ROOT / "tests/character_inference.mjs"), "--parity"],
        input=as_json({"model": artifact, "examples": comparisons}), text=True, capture_output=True, check=True,
    )
    evidence = {
        "model_id": MODEL_ID, "dataset": "UCI SMS Spam Collection (historical English SMS)",
        "source": "https://doi.org/10.24432/C5CC84", "license": "CC BY 4.0",
        "registry_sha256": REGISTRY_SHA,
        "base_model_id": "sms-tfidf-lr-v1", "sklearn": sklearn.__version__, "seed": SEED,
        "train_messages": len(train), "validation_messages": len(val), "test_messages": len(test),
        "feature_count": len(artifact["features"]), "artifact_bytes": len(model_bytes),
        "artifact_sha256": hashlib.sha256(model_bytes).hexdigest(),
        "method": "Binary within-word character 3- to 5-gram TF-IDF with L2 normalization and logistic regression. ASCII digits share one symbol. Vocabulary, IDF and weights fitted on training messages only.",
        "selection": "Two regularization values; maximize validation spam caught at protect, then catch, then minimize combined validation false alarms, then prefer smaller C. Thresholds maximize validation spam caught within each ceiling and then minimize false alarms.",
        "operating_point_validation_fp_ceilings": BUDGETS, "candidate_trials": trials, "selected_C": c,
        "counts_by_actual_label_then_browser_decision": results, **json.loads(parity_run.stdout),
        "scope": "Historical split; near-duplicate campaigns may cross partitions. Review is counted separately. The comparison does not measure present-day inbox accuracy or adaptation. User inputs never enter fitting.",
    }
    # Small public record for the Models panel. Pair flags come from the actual browser decisions.
    summary = {"model_id": MODEL_ID, "source": "UCI SMS Spam Collection, held-out historical messages",
               "test": {label: sum(row["label"] == label for row in test) for label in ("spam", "ham")},
               "profiles": {}}
    for key, labels in evidence["heldout_spam_flags_by_profile_and_true_label"].items():
        summary["profiles"][key] = {
            "word": {"spam_flagged": labels["spam"]["both_flagged"] + labels["spam"]["word_only"],
                     "legitimate_flagged": labels["ham"]["both_flagged"] + labels["ham"]["word_only"]},
            "character": {"spam_flagged": results[key]["test"]["spam"]["spam"],
                          "legitimate_flagged": results[key]["test"]["ham"]["spam"],
                          "legitimate_review": results[key]["test"]["ham"]["review"]},
        }
    SUMMARY_FILE.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    MODEL_FILE.write_bytes(model_bytes)
    REPORT_FILE.write_text(json.dumps(evidence, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"test": {k: v["test"] for k, v in results.items()},
                      "parity": evidence["python_js_parity"]}, indent=2))


if __name__ == "__main__":
    main()
