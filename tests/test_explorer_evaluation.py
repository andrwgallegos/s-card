"""Controlled evaluation protocol checks; no model, network or database required."""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("eval_explorer", ROOT / "scripts/eval_explorer.py")
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


class Connection:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def source(identity="a", **changes):
    return {"chunk_id": f"msg:{identity}#0", "message_id": identity,
            "source_type": "public_message", "label": "ham", "split": "train",
            "title": "Public example", "content": "Meet me at the library.", "similarity": 0.8,
            "source_row": 1, **changes}


def question(identity="Q04", **changes):
    return {"id": identity, "query": "Find public messages about meetings.", "label": "ham",
            "expected_abstention_with_retrieval": False, **changes}


def generate(conn, text, **options):
    sources = options["sources_override"] or []
    return {"sources": sources, "json_valid": True, "first_pass_json_valid": True,
            "final_json_valid": True, "cited_ids": [s["chunk_id"] for s in sources],
            "unsupported_citations": [], "response": {"insufficient_context": not bool(sources)},
            "tokens": {"prompt": 20, "output": 5}}


def test_questions_match_report_and_include_all_four_conditions():
    data = json.loads((ROOT / "evaluation/explorer_questions.json").read_text())
    questions = evaluation.validate_questions(data)
    assert len(questions) == 10
    assert questions[0]["query"] == "Show public messages that offer prizes."
    assert questions[5]["query"] == "Compare the wording of the retrieved prize offers."
    assert questions[3]["label"] == "ham"
    assert set(data["conditions"]) == {evaluation.condition_name(*c) for c in evaluation.CONDITIONS}
    assert ("few_shot", False) in evaluation.CONDITIONS
    assert data["default_repeats"] * len(questions) * len(evaluation.CONDITIONS) == 120


def test_retrieval_is_frozen_once_across_strategies_and_repeats():
    retrieval_calls, generated = [], []

    def retrieve(conn, text, mode, k, **options):
        retrieval_calls.append(options)
        return [source()]

    def observe(conn, text, **options):
        generated.append(copy.deepcopy(options))
        return generate(conn, text, **options)

    saved_contexts, saved_attempts = [], []
    contexts, records = evaluation.execute([question()], Connection, retrieve, observe,
                                         on_attempt=saved_attempts.append, on_context=saved_contexts.append)
    assert retrieval_calls == [{"labels": ["ham"], "source": "public_message"}]
    assert len(records) == len(saved_attempts) == 12
    assert len(saved_contexts) == 1
    assert {r["condition"] for r in records} == {evaluation.condition_name(*c) for c in evaluation.CONDITIONS}
    with_retrieval = [r for r in records if r["use_retrieval"]]
    assert {r["context_sha256"] for r in with_retrieval} == {contexts[0]["context_sha256"]}
    assert all(options["source"] == "public_message" and options["k"] == 3 for options in generated)
    assert all(options["sources_override"] == [source()] for options in generated if options["use_retrieval"])
    assert all(options["sources_override"] is None for options in generated if not options["use_retrieval"])


def test_retrieval_failure_retains_all_scheduled_attempts_and_other_conditions():
    def retrieve(*_, **__):
        raise OSError("database unavailable")

    contexts, records = evaluation.execute([question()], Connection, retrieve, generate)
    assert len(records) == 12
    assert contexts[0]["status"] == "retrieval_failed"
    assert sum(r["status"] == "retrieval_failed" for r in records) == 6
    assert sum(r["status"] == "ok" for r in records) == 6
    assert all(not r["final_json_valid"] for r in records if r["use_retrieval"])


def test_failed_generation_is_in_json_rate_denominator_and_repair_flags_remain_separate():
    called = 0

    def partial_failure(conn, text, **options):
        nonlocal called
        if options["strategy"] == "few_shot" and not options["use_retrieval"]:
            called += 1
            if called == 1:
                raise TimeoutError("model timeout")
        result = generate(conn, text, **options)
        result["first_pass_json_valid"] = False
        result["final_json_valid"] = True
        return result

    contexts, records = evaluation.execute([question()], Connection, lambda *a, **k: [source()], partial_failure)
    summary = evaluation.summarize(records, contexts)
    entry = next(r for r in summary["conditions"] if r["condition"] == "few_shot_without_retrieval")
    assert entry["attempts"] == 3 and entry["failures"] == 1
    assert entry["first_pass_json_rate"] == 0
    assert entry["final_json_rate"] == pytest.approx(2 / 3)
    assert entry["human_quality_mean"] is None
    assert entry["supported_claim_fraction"] is None


def test_changed_generation_context_is_reported_as_failure():
    def changed(conn, text, **options):
        result = generate(conn, text, **options)
        if options["use_retrieval"]:
            result["sources"][0]["content"] = "Different message text"
        return result

    contexts, records = evaluation.execute([question()], Connection, lambda *a, **k: [source()], changed, repeats=1)
    assert contexts[0]["sources"][0]["content"] == source()["content"]
    assert all(r["status"] == "failed" for r in records if r["use_retrieval"])
    assert all(r["error_type"] == "ValueError" for r in records if r["use_retrieval"])


@pytest.mark.parametrize("bad", [source(split="test"), source(source_type="project_doc"), source(label="spam")])
def test_context_validation_rejects_heldout_wrong_source_or_label(bad):
    with pytest.raises(ValueError):
        evaluation.validate_context([bad], 3, "ham")


def test_recall_requires_explicit_complete_judged_corpus():
    context = {"question_id": "Q01", "sources": [source("a"), source("b"), source("c")]}
    judgments = {"message_relevance": {"a": True, "b": False, "c": True, "d": True},
                 "reviewer": "Reviewer 1", "judged_corpus_id": "reviewed-all-train-v1", "judged_corpus_size": 4}
    metrics = evaluation.retrieval_metrics(context, judgments)
    assert metrics["precision_at_k"] == pytest.approx(2 / 3)
    assert metrics["recall_at_k"] is None
    judgments["complete_judged_corpus"] = True
    assert evaluation.retrieval_metrics(context, judgments)["recall_at_k"] == pytest.approx(2 / 3)
    judgments["message_relevance"]["d"] = None
    assert evaluation.retrieval_metrics(context, judgments)["recall_at_k"] is None


def test_human_claim_support_and_quality_are_not_inferred_from_citation_membership():
    contexts, records = evaluation.execute([question()], Connection, lambda *a, **k: [source()], generate, repeats=1)
    without_review = evaluation.summarize(records, contexts)
    assert all(row["human_quality_mean"] is None for row in without_review["conditions"])
    assert all(row["supported_claim_fraction"] is None for row in without_review["conditions"])
    record = records[0]
    reviewed = evaluation.summarize(records, contexts, {record["attempt_id"]: {
        "reviewer": "Reviewer 1", "quality_score": 1, "supported_factual_claims": 1,
        "total_factual_claims": 2, "citations_support_claims": False}})
    entry = next(r for r in reviewed["conditions"] if r["condition"] == record["condition"])
    assert entry["human_quality_mean"] == 1
    assert entry["supported_claim_fraction"] == 0.5
    assert entry["human_citation_support_rate"] == 0


def test_context_hash_includes_text_labels_and_order():
    original = evaluation.fingerprint([source("a"), source("b")])
    assert evaluation.fingerprint([source("a"), source("b")]) == original
    assert evaluation.fingerprint([source("b"), source("a")]) != original
    assert evaluation.fingerprint([source("a", content="Changed"), source("b")]) != original
    assert evaluation.fingerprint([source("a", label="spam"), source("b")]) != original


def test_default_review_files_contain_no_fabricated_scores():
    contexts, records = evaluation.execute([question()], Connection, lambda *a, **k: [source()], generate, repeats=1)
    template = evaluation.review_template(records[0])
    assert template["quality_score"] is None
    assert template["supported_factual_claims"] is None
    relevance = evaluation.relevance_template(contexts)["Q04"]
    assert relevance["complete_judged_corpus"] is False
    assert relevance["message_relevance"] == {"a": None}


def test_summarize_cli_runs_without_importing_models_or_database(tmp_path, monkeypatch):
    contexts, records = evaluation.execute([question()], Connection, lambda *a, **k: [source()], generate, repeats=1)
    meta = {"run_id": "offline-test-only", "question_count": 1, "repeats": 1, "k": 3,
            "scheduled_attempts": 4}
    (tmp_path / "metadata.json").write_text(json.dumps(meta))
    (tmp_path / "retrieval_contexts.json").write_text(json.dumps(contexts))
    (tmp_path / "attempts.jsonl").write_text("".join(json.dumps(row) + "\n" for row in records))
    monkeypatch.setattr("sys.argv", ["eval_explorer.py", "--summarize", str(tmp_path)])
    evaluation.main()
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["recorded_attempts"] == 4
    assert all(row["human_quality_mean"] is None for row in summary["conditions"])
    assert "status: complete" in (tmp_path / "summary.md").read_text()


def test_interrupted_run_is_identified_as_partial(tmp_path):
    contexts, records = evaluation.execute([question()], Connection, lambda *a, **k: [source()], generate, repeats=1)
    summary = evaluation.summarize(records[:1], contexts)
    path = tmp_path / "summary.md"
    evaluation.write_summary(path, {"run_id": "partial-test", "question_count": 1, "repeats": 1,
                                   "k": 3, "scheduled_attempts": 4}, summary)
    assert "Recorded attempts: 1 of 4" in path.read_text()
    assert "partial run" in path.read_text()
