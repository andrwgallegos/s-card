"""Pure-Python helpers for the Sprint 4 Spark lakehouse job.

Nothing here imports pyspark, so these functions are unit-tested on any machine
(tests/test_lakehouse_common.py). The Spark job lives in spark_lakehouse.py.
"""
from itertools import groupby
import math
import re

# The browser baseline (ml/train.py) tokenizes lowercase text with
# r"(?u)\b[a-z0-9_]{2,}\b". This is the same pattern in Java regex syntax ((?U)
# makes \b Unicode-aware, like Python's (?u)), so the Spark model sees the same words.
SPARK_TOKEN_REGEX = r"(?U)\b[a-z0-9_]{2,}\b"
SPARK_TOKEN_CAPTURE = r"(?U)(\b[a-z0-9_]{2,}\b)"  # same, as group 1 for regexp_extract_all

# Product profiles copied from ml/train.py so Spark thresholds are comparable.
PROFILES = [
    {"profile_id": "protect", "name": "Protect important messages", "fpr_limit": 0.005},
    {"profile_id": "catch", "name": "Catch more spam", "fpr_limit": 0.02},
]

# Spark SQL questions answered over the Gold layer and the model output.
# Each entry: (query_id, question, sql). Views are registered in spark_lakehouse.py.
SQL_QUESTIONS = [
    ("q1_spam_vs_ham_profile",
     "How do spam and ham messages differ in length, numbers, links and money symbols?",
     """SELECT label,
              COUNT(*) AS messages,
              ROUND(AVG(char_count), 1) AS avg_chars,
              ROUND(AVG(word_count), 1) AS avg_words,
              ROUND(100 * AVG(CAST(has_long_number AS INT)), 1) AS pct_with_long_number,
              ROUND(100 * AVG(CAST(has_url AS INT)), 1) AS pct_with_url,
              ROUND(100 * AVG(CAST(has_currency AS INT)), 1) AS pct_with_currency,
              ROUND(AVG(upper_ratio), 3) AS avg_upper_ratio
         FROM gold_message_features
        GROUP BY label
        ORDER BY label"""),
    ("q2_split_balance",
     "Is the spam share the same in the train, validation and test splits?",
     """SELECT split,
              COUNT(*) AS messages,
              CAST(SUM(label_index) AS INT) AS spam_messages,
              ROUND(100 * AVG(label_index), 2) AS spam_pct
         FROM gold_message_features
        GROUP BY split
        ORDER BY CASE split WHEN 'train' THEN 1 WHEN 'validation' THEN 2 ELSE 3 END"""),
    ("q3_top_spam_tokens",
     "Which words (seen in at least 20 training messages) are most often spam?",
     """SELECT token, docs, spam_docs, ROUND(spam_rate, 3) AS spam_rate
         FROM gold_token_stats
        WHERE docs >= 20
        ORDER BY spam_rate DESC, docs DESC, token
        LIMIT 15"""),
]

# Asked after the model has scored the test split.
SQL_MODEL_QUESTIONS = [
    ("q4_test_outcomes",
     "Where does the Spark model go right and wrong on the held-out test split?",
     """SELECT outcome,
              COUNT(*) AS messages,
              ROUND(AVG(char_count), 1) AS avg_chars,
              ROUND(AVG(spam_probability), 3) AS avg_spam_probability
         FROM test_predictions
        GROUP BY outcome
        ORDER BY CASE outcome WHEN 'true_positive' THEN 1 WHEN 'false_negative' THEN 2
                              WHEN 'false_positive' THEN 3 ELSE 4 END"""),
    ("q5_agreement_with_browser_model",
     ("How often does the Spark model (threshold 0.5) agree with the Sprint 1 browser model "
      "(its 'protect' threshold) on the test split?"),
     """SELECT p.label,
              SUM(CASE WHEN p.predicted_spam = b.baseline_spam THEN 1 ELSE 0 END) AS agree,
              SUM(CASE WHEN p.predicted_spam <> b.baseline_spam THEN 1 ELSE 0 END) AS disagree,
              -- Pearson correlation; TRY_DIVIDE gives NULL instead of an ANSI error when a score is constant
              ROUND(TRY_DIVIDE(COVAR_POP(p.spam_probability, b.spam_score),
                               STDDEV_POP(p.spam_probability) * STDDEV_POP(b.spam_score)), 3) AS score_correlation
         FROM test_predictions p
         JOIN baseline_predictions b ON p.message_id = b.message_id
        GROUP BY p.label
        ORDER BY p.label"""),
]

_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+|\b\S+\.(?:com|co\.uk|net|org)\b\S*")
_LONG_NUMBER = re.compile(r"\d[\d ]{3,}\d")


def mask_contacts(text):
    """Hide links and long numbers before a message is written to evidence files."""
    return _LONG_NUMBER.sub("[number]", _URL.sub("[link]", text))


def confusion_metrics(tp, fp, fn, tn):
    """Classification metrics from confusion-matrix counts (spam is the positive class)."""
    total = tp + fp + fn + tn
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "accuracy": (tp + tn) / total if total else 0.0,
            "precision": precision, "recall": recall, "f1": f1,
            "false_positive_rate": fp / (fp + tn) if fp + tn else 0.0}


def metrics_at(labels, scores, threshold):
    tp = sum(1 for y, s in zip(labels, scores) if y == 1 and s >= threshold)
    fp = sum(1 for y, s in zip(labels, scores) if y == 0 and s >= threshold)
    fn = sum(1 for y, s in zip(labels, scores) if y == 1 and s < threshold)
    tn = sum(1 for y, s in zip(labels, scores) if y == 0 and s < threshold)
    return confusion_metrics(tp, fp, fn, tn)


def wilson_bounds(events, total, z=1.959963984540054):
    """Pointwise binomial score interval; a missing denominator has no interval."""
    if not total:
        return None
    rate = events / total
    denominator = 1 + z * z / total
    center = (rate + z * z / (2 * total)) / denominator
    half = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total**2)) / denominator
    return [max(0.0, center - half), min(1.0, center + half)]


def operating_intervals(metrics):
    return {
        "recall": wilson_bounds(metrics["tp"], metrics["tp"] + metrics["fn"]),
        "false_positive_rate": wilson_bounds(metrics["fp"], metrics["fp"] + metrics["tn"]),
    }


def select_threshold(labels, scores, fpr_limit, conservative=False):
    """Choose among validation scores, breaking recall ties with fewer false alarms.

    The conservative option compares a one-sided 95% Wilson upper bound with
    the budget. On samples too small to certify even zero false alarms, use
    the strictest empirical budget (zero false alarms) and report that limit.
    """
    if len(labels) != len(scores) or not labels:
        raise ValueError("labels_and_scores_must_be_non_empty_and_aligned")
    if set(labels) != {0, 1} or not 0 <= fpr_limit <= 1:
        raise ValueError("both_classes_and_valid_budget_required")
    if any(not math.isfinite(score) or not 0 <= score <= 1 for score in scores):
        raise ValueError("invalid_probability")
    ham = labels.count(0)
    max_fp = math.floor(fpr_limit * ham)
    if conservative:
        while max_fp > 0 and wilson_bounds(max_fp, ham, 1.6448536269514722)[1] > fpr_limit:
            max_fp -= 1
    best_key = (0, 0, math.nextafter(1.0, math.inf))
    tp = fp = 0
    for threshold, group in groupby(sorted(zip(scores, labels), reverse=True), key=lambda item: item[0]):
        for _, label in group:
            tp += label
            fp += 1 - label
        if fp > max_fp:
            break
        best_key = max(best_key, (tp, -fp, threshold))
    return best_key[2]


def threshold_report(profile, labels, scores):
    threshold = select_threshold(labels, scores, profile["fpr_limit"], conservative=True)
    metrics = metrics_at(labels, scores, threshold)
    upper = wilson_bounds(metrics["fp"], metrics["fp"] + metrics["tn"], 1.6448536269514722)[1]
    return {**profile, "threshold": threshold, "validation": metrics,
            "validation_intervals_95": operating_intervals(metrics),
            "validation_fpr_upper_95_one_sided": upper,
            "validation_upper_within_budget": upper <= profile["fpr_limit"]}


def class_weights(spam, ham):
    """Weights that make spam and ham contribute equally to the training loss."""
    if spam <= 0 or ham <= 0:
        raise ValueError("both_classes_required")
    total = spam + ham
    return {"spam": total / (2 * spam), "ham": total / (2 * ham)}


def markdown_table(rows):
    """Render a list of dicts (Spark SQL output) as a GitHub markdown table."""
    if not rows:
        return "_no rows_\n"
    columns = []
    for row in rows:
        columns += [c for c in row if c not in columns]
    lines = ["| " + " | ".join(columns) + " |", "| " + " | ".join("---" for _ in columns) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(row.get(c, "")).replace("|", "\\|") for c in columns) + " |")
    return "\n".join(lines) + "\n"
