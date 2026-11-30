"""Pure helpers behind the Sprint 4 Spark job. No Spark, database or model needed."""
import json
from pathlib import Path
import re
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "processing"))
import lakehouse_common as common

VIEWS = {"gold_message_features", "gold_token_stats", "test_predictions", "baseline_predictions"}


def test_mask_contacts_hides_numbers_and_links_only():
    text = "WIN! Call 08712460324 or 87121 now, see www.prize-site.com/claim. Meet at 5pm"
    masked = common.mask_contacts(text)
    assert "08712460324" not in masked and "87121" not in masked
    assert "www.prize-site.com" not in masked
    assert masked.count("[number]") == 2 and "[link]" in masked
    assert "Meet at 5pm" in masked


def test_confusion_metrics():
    m = common.confusion_metrics(tp=8, fp=2, fn=2, tn=88)
    assert m["accuracy"] == pytest.approx(0.96)
    assert m["precision"] == pytest.approx(0.8)
    assert m["recall"] == pytest.approx(0.8)
    assert m["f1"] == pytest.approx(0.8)
    assert m["false_positive_rate"] == pytest.approx(2 / 90)
    assert common.confusion_metrics(0, 0, 0, 0)["precision"] == 0.0


def test_select_threshold_respects_the_fpr_limit():
    labels = [0] * 98 + [1, 1]
    scores = [i / 200 for i in range(98)] + [0.9, 0.47]   # ham scores run 0 .. 0.485
    threshold = common.select_threshold(labels, scores, fpr_limit=0.0)
    chosen = common.metrics_at(labels, scores, threshold)
    assert chosen["false_positive_rate"] == 0.0
    assert chosen["recall"] == 0.5          # 0.47 is under the top ham score, so it can't be caught
    loose = common.select_threshold(labels, scores, fpr_limit=0.05)   # 4 of 98 ham may be flagged
    assert common.metrics_at(labels, scores, loose)["recall"] == 1.0


def test_select_threshold_rejects_bad_input():
    with pytest.raises(ValueError, match="aligned"):
        common.select_threshold([0, 1], [0.1], 0.01)


def test_class_weights_balance_the_classes():
    w = common.class_weights(spam=385, ham=2710)
    assert 385 * w["spam"] == pytest.approx(2710 * w["ham"])
    with pytest.raises(ValueError):
        common.class_weights(0, 10)


def test_markdown_table_unions_columns_and_escapes_pipes():
    table = common.markdown_table([{"a": 1}, {"a": "x|y", "b": 2}])
    lines = table.strip().splitlines()
    assert lines[0] == "| a | b |"
    assert lines[2] == "| 1 |  |"
    assert lines[3] == "| x\\|y | 2 |"
    assert common.markdown_table([]) == "_no rows_\n"


def test_sql_questions_only_use_registered_views():
    for qid, question, sql in common.SQL_QUESTIONS + common.SQL_MODEL_QUESTIONS:
        assert question.endswith("?")
        tables = set(re.findall(r"\b(?:FROM|JOIN)\s+(\w+)", sql))
        assert tables and tables <= VIEWS, (qid, tables)


def test_spark_token_regex_matches_the_browser_baseline():
    # ml/train.py: TfidfVectorizer(token_pattern=r"(?u)\b[a-z0-9_]{2,}\b", lowercase=True)
    text = "free entry: txt WIN to 87121! café £1000 a b_c"
    python_form = common.SPARK_TOKEN_REGEX.replace("(?U)", "(?u)")
    expected = re.findall(r"(?u)\b[a-z0-9_]{2,}\b", text.lower())
    assert re.findall(python_form, text.lower()) == expected
    assert "caf" not in expected


def test_threshold_ties_do_not_add_false_alarms():
    # Each cutoff catches both positive examples. Only the highest avoids both false alarms.
    assert common.select_threshold([1, 1, 0, 0], [.9, .8, .4, .3], 1.0) == .8


def test_conservative_threshold_reports_denominators_and_uncertainty():
    labels = [0] * 903 + [1] * 129
    scores = [0.1] * 899 + [0.8, 0.7, 0.6, 0.5] + [0.95] * 120 + [0.55] * 9
    r = common.threshold_report(common.PROFILES[0], labels, scores)
    assert r["validation"]["fp"] <= 1
    assert r["validation_upper_within_budget"]
    bounds = r["validation_intervals_95"]["recall"]
    assert bounds[0] < 120 / 129 < bounds[1]
    tiny = common.threshold_report(common.PROFILES[0], [0, 1], [.2, .9])
    assert tiny["validation"]["fp"] == 0
    assert not tiny["validation_upper_within_budget"]
    assert common.wilson_bounds(0, 0) is None


def test_dashboard_matches_its_evidence():
    from export_spark_results import export
    published = json.loads((ROOT / "frontend/public/spark-results.json").read_text())
    assert published == export(ROOT / published["source"],
                               ROOT / "evidence/sprint4" / published["baseline"]["run_id"] / "run_summary.json")
    numeric = next(s for s in published["slices"] if s["name"] == "Digits only")
    assert numeric["n"] > 0 and numeric["reviewed"] == numeric["n"]
    assert next(row for row in published["sample_predictions"] if row["message_id"] == "34ea67114771")["review_decision"] == "review"
    assert published["policy"]["reviewed"] + sum(published["policy"]["covered_metrics"][k]
                                                 for k in ("tp", "tn", "fp", "fn")) == published["policy"]["total"]
