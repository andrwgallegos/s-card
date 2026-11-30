"""Rebuild the source-separated character-reader study (no network requests).

python ml/train_transfer.py --sources /path/to/pinned-files --output /tmp/study
The first stage uses only training and validation labels for fitting and selection.
Run with --validation-only to stop before evaluating the final holdouts.
"""

import argparse
import hashlib
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from train_character import BUDGETS, ROOT, SEED, as_json, char_ngrams, needs_review
from nus_source import NUS_SHA
from transfer_data import SOURCES, digest, prepare, study_text, template

sys.path.insert(0, str(ROOT / "evaluation"))
from gateway_holdout import sample_messages, SOURCE_SHA256

MODEL_ID = "sms-char-transfer-v2"
RELEASE = ROOT / "frontend/public/character-model-v1.json"
RELEASE_SHA = "d4f0f96b9928c1726540ce59542ebb07d4e5884a8bcf041b16243ddaeee2ac19"


def reviews(row, text, n):
    return row["text"].strip().isdecimal() or needs_review(text, n)


def tune(validation, probabilities, known, normalized, profile):
    # Evaluate tied scores together and select the best worst-source recall.
    sources = sorted({r["source"] for r in validation})
    den = Counter((r["source"], r["label"]) for r in validation)
    cap = BUDGETS[profile] / den["uci", "ham"]
    ceilings = {s: int(cap * den[s, "ham"] + 1e-9) for s in sources if den[s, "ham"] >= 50}
    by_score = defaultdict(Counter)
    for row, prob, n, text in zip(validation, probabilities, known, normalized, strict=True):
        if not reviews(row, text, n):
            by_score[float(prob)][row["source"], row["label"]] += 1
    tp_fp = Counter()
    ordered = sorted(by_score, reverse=True)
    best = (0.0, 0.0, 0, 1.0)
    for i, score in enumerate(ordered):
        tp_fp.update(by_score[score])
        if any(tp_fp[s, "ham"] > limit for s, limit in ceilings.items()):
            break
        recalls = [tp_fp[s, "spam"] / den[s, "spam"] for s in sources if den[s, "spam"] >= 20]
        lower = ordered[i + 1] if i + 1 < len(ordered) else 0.0
        best = max(
            best,
            (
                min(recalls),
                sum(recalls) / len(recalls),
                -sum(tp_fp[s, "ham"] for s in sources),
                (score + lower) / 2,
            ),
        )
    return best[-1], ceilings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--validation-only", action="store_true")
    parser.add_argument(
        "--write-exclusion-keys",
        type=Path,
        metavar="PATH",
        help="Local-only normalized templates for checking independent evaluation overlap.",
    )
    args = parser.parse_args()
    if hashlib.sha256(RELEASE.read_bytes()).hexdigest() != RELEASE_SHA:
        raise ValueError("Incumbent artifact checksum mismatch")
    original = json.loads(RELEASE.read_text())
    gateway, rows = sample_messages(args.sources / "gateway.csv")
    corpus, audit = prepare(args.sources, (t for _, t in rows))
    train = [r for r in corpus if r["split"] == "train"]
    val = [r for r in corpus if r["split"] == "validation"]
    if args.write_exclusion_keys:
        keys = sorted({template(r["text"]) for r in corpus})
        args.write_exclusion_keys.parent.mkdir(exist_ok=True, parents=True)
        args.write_exclusion_keys.write_text("\n".join(keys) + "\n", encoding="utf-8")
    # Lock the lexicon to existing, public UCI features. The new corpus cannot
    # add a string or contact to this export. Refit IDF and LR using training only.
    vocab = sorted(original["features"])
    vectorizer = TfidfVectorizer(analyzer=char_ngrams, binary=True, vocabulary=vocab, norm="l2")
    matrix = vectorizer.fit_transform([study_text(r["text"]) for r in train])
    y = [r["label"] == "spam" for r in train]
    counts = Counter((r["source"], r["label"]) for r in train)
    sources = set(SOURCES) | {"nus_proxy"}
    weights = []
    for r in train:
        name, label = r["source"], r["label"]
        if name == "uci":
            weights.append(1.0)
        else:
            slots = sum(counts[s, label] > 0 for s in sources)
            weights.append(min(1.0, counts["uci", label] / (slots * counts[name, label])))
    model = LogisticRegression(C=16, solver="liblinear", random_state=SEED, max_iter=1000)
    model.fit(matrix, y, sample_weight=weights)
    val_text = [study_text(r["text"]) for r in val]
    val_x = vectorizer.transform(val_text)
    vprobs = model.predict_proba(val_x)[:, 1]
    thresholds, budgets = {}, {}
    for profile in BUDGETS:
        thresholds[profile], budgets[profile] = tune(
            val, vprobs, val_x.getnnz(axis=1), val_text, profile
        )
    artifact = {
        "model_id": MODEL_ID,
        "format_version": 1,
        "intercept": float(model.intercept_[0]),
        "profiles": thresholds,
        "features": {
            term: [round(float(vectorizer.idf_[i]), 8), round(float(model.coef_[0, i]), 8)]
            for i, term in enumerate(vocab)
        },
    }
    evaluated = val if args.validation_only else [r for r in corpus if r["split"] != "train"]
    normalized = [study_text(r["text"]) for r in evaluated]
    test_x = vectorizer.transform(normalized)
    probs = model.predict_proba(test_x)[:, 1]
    examples = [
        dict(r, normalized=t, expected=float(p), review=reviews(r, t, n))
        for r, t, p, n in zip(evaluated, normalized, probs, test_x.getnnz(axis=1), strict=True)
    ]
    scored = subprocess.run(
        ["node", str(ROOT / "evaluation/score_transfer.mjs")],
        input=as_json({"artifact": artifact, "examples": examples}),
        text=True,
        capture_output=True,
    )
    if scored.returncode:
        raise RuntimeError(scored.stderr)
    metrics = json.loads(scored.stdout)
    blob = as_json(artifact).encode()
    report = {
        "model_id": MODEL_ID,
        "incumbent": original["model_id"],
        "incumbent_sha256": RELEASE_SHA,
        "artifact_sha256": hashlib.sha256(blob).hexdigest(),
        "artifact_bytes": len(blob),
        "feature_count": len(vocab),
        "dependencies": {"sklearn": sklearn.__version__, "numpy": np.__version__},
        "source_file_sha256": dict((s, c[1]) for s, c in SOURCES.items()),
        "nus_proxy_zip_sha256": NUS_SHA,
        "status": "Offline research only. The new weights are not used in the visitor or personal checker.",
        "validation_policy": {
            "minimum_historical_protect_spam_caught": "incumbent minus 2 on the fixed validation set",
            "maximum_historical_protect_false_flags": "incumbent plus 1 on the fixed validation set",
            "ordinary_external_guard": "A candidate whose false-alarm rate rises by over 2 percentage points against the incumbent on either profile on an independent labeled source with at least 100 ordinary texts is ineligible for deployment.",
            "parameter_selection": "One candidate using the released C. For each profile, maximize minimum validation spam recall across sources with at least 20 spam validation examples under source-specific historical false-alarm ceilings for sources with at least 50 ordinary validation messages. Break ties by mean recall, then fewer false alarms, then a higher cutoff. Review remains in the recall denominator.",
        },
        "excluded_gateway": {
            "file_sha256": SOURCE_SHA256,
            "sample_size": gateway["sample_n"],
            "sample_ids_sha256": gateway["sample_ids_sha256"],
        },
        "added_data": audit,
        "uci_split_sizes": dict(Counter(r["split"] for r in corpus if r["source"] == "uci")),
        "split_membership_sha256": {
            s: digest(
                "\n".join(
                    sorted(r["family"] for r in corpus if r["source"] != "uci" and r["split"] == s)
                )
            )
            for s in ("train", "validation", "test")
        },
        "training": {
            "solver": "liblinear",
            "C": 16,
            "seed": SEED,
            "class_source_sample_weights": {
                source: {
                    label: float(
                        next(
                            (
                                w
                                for r, w in zip(train, weights)
                                if r["source"] == source and r["label"] == label
                            ),
                            0,
                        )
                    )
                    for label in ["ham", "spam"]
                }
                for source in sorted({"uci", *sources})
            },
            "validation_fp_ceilings": budgets,
            "thresholds": thresholds,
        },
        **metrics,
    }
    args.output.mkdir(exist_ok=True, parents=True)
    (args.output / "character-transfer-v2.json").write_bytes(blob)
    (args.output / ("validation-only.json" if args.validation_only else "comparison.json")).write_text(
        json.dumps(report, indent=2) + "\n"
    )
    print(json.dumps({k: report[k] for k in ("artifact_sha256", "added_data", "parity")}, indent=2))


if __name__ == "__main__":
    main()
