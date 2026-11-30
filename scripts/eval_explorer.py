"""Historical Sprint 3 free-form generator experiment.

Run inside the configured backend container after preparing and indexing the corpus:
  python scripts/eval_explorer.py --repeats 3
Use --repeats 1 for 40 attempts. No live model calls occur during --summarize.
The showcase Explorer uses source selection and exact quotations. For the current
public API use scripts/check_showcase_explorer.py. This script preserves the
original experiment for reproducing archived runs.
An internal-only override freezes one retrieved context per question. It is not an
API request field. This is a controlled component experiment, not HTTP load testing.
"""
import argparse
import copy
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import random
import re
import statistics
import subprocess
import sys
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONDITIONS = (("zero_shot", False), ("few_shot", False), ("zero_shot", True), ("few_shot", True))
CONTEXT_FIELDS = ("chunk_id", "source_type", "title", "label", "split", "similarity", "content",
                  "metadata", "message_id", "source_row", "source_url", "doc_path")


def condition_name(strategy, retrieval):
    return strategy + ("_with_retrieval" if retrieval else "_without_retrieval")


def fingerprint(sources):
    """Hash the exact ordered context, including text, labels, ids and ranking scores."""
    canonical = [{key: row.get(key) for key in CONTEXT_FIELDS} for row in sources]
    payload = json.dumps(canonical, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_questions(data):
    questions = data["questions"]
    ids = [row["id"] for row in questions]
    if not questions or len(ids) != len(set(ids)):
        raise ValueError("Question IDs must be nonempty and unique")
    for row in questions:
        if not isinstance(row.get("query"), str) or not 3 <= len(row["query"].strip()) <= 500:
            raise ValueError("Evaluation queries must contain 3 to 500 characters")
        if row.get("label", "all") not in ("all", "ham", "spam"):
            raise ValueError("Unknown label filter")
    return questions


def validate_context(sources, k, label):
    if not isinstance(sources, list) or len(sources) > k:
        raise ValueError("Retrieval did not return a bounded source list")
    identities = []
    for row in sources:
        if row.get("source_type") != "public_message" or row.get("split") != "train":
            raise ValueError("Evaluation requires public training messages only")
        if row.get("label") not in ("ham", "spam") or (label != "all" and row["label"] != label):
            raise ValueError("Retrieval returned an incompatible label")
        if not row.get("chunk_id") or not isinstance(row.get("content"), str):
            raise ValueError("Retrieval source lacks its id or text")
        identities.append(row.get("message_id") or row["chunk_id"])
    if len(identities) != len(set(identities)):
        raise ValueError("Retrieval returned duplicate message identities")


def execute(questions, connect, retrieve, generate, repeats=3, k=3, order_seed=42, on_attempt=None, on_context=None):
    """Injectable execution core. Every scheduled attempt is retained, including failures."""
    if repeats < 1 or not 1 <= k <= 5:
        raise ValueError("repeats must be positive and k must be between 1 and 5")
    contexts, records = [], []
    rng = random.Random(order_seed)
    for question in questions:
        label = question.get("label", "all")
        labels = None if label == "all" else [label]
        capture = {"question_id": question["id"], "query": question["query"], "label": label,
                   "k": k, "sources": [], "status": "ok"}
        started = time.perf_counter()
        try:
            with connect() as conn:
                capture["sources"] = retrieve(conn, question["query"], "ask", k,
                                               labels=labels, source="public_message")
            validate_context(capture["sources"], k, label)
            capture["context_sha256"] = fingerprint(capture["sources"])
        except Exception as error:
            capture.update(status="retrieval_failed", error_type=type(error).__name__)
            capture["sources"] = []
            capture["context_sha256"] = None
        capture["retrieval_ms"] = round((time.perf_counter() - started) * 1000, 3)
        contexts.append(capture)
        if on_context:
            on_context(copy.deepcopy(capture))
        # Rotate/randomize the four conditions within each repetition to avoid a
        # fixed cold/warm ordering advantage. The actual order is saved below.
        for repeat in range(1, repeats + 1):
            order = list(CONDITIONS)
            rng.shuffle(order)
            for strategy, use_retrieval in order:
                record = {"attempt_id": f"{question['id']}:{repeat}:{condition_name(strategy, use_retrieval)}",
                          "question_id": question["id"], "query": question["query"], "label": label,
                          "repeat": repeat, "condition": condition_name(strategy, use_retrieval),
                          "strategy": strategy, "use_retrieval": use_retrieval, "k": k,
                          "started_utc": datetime.now(timezone.utc).isoformat(),
                          "execution_order": len(records) + 1, "status": "ok",
                          "context_sha256": capture["context_sha256"] if use_retrieval else fingerprint([]),
                          "first_pass_json_valid": False, "final_json_valid": False,
                          "citation_ids_valid": False, "response": None, "generation_invoked": False,
                          "expected_abstention": (question.get("expected_abstention_with_retrieval")
                                                  if use_retrieval else True)}
                started = time.perf_counter()
                try:
                    if use_retrieval and capture["status"] != "ok":
                        raise RuntimeError("retrieval_failed")
                    with connect() as conn:
                        record["generation_invoked"] = True
                        result = generate(conn, question["query"], mode="ask", strategy=strategy, k=k,
                                          use_retrieval=use_retrieval, labels=labels, source="public_message",
                                          sources_override=copy.deepcopy(capture["sources"]) if use_retrieval else None)
                    record["response"] = result
                    record["first_pass_json_valid"] = result.get("first_pass_json_valid", result.get("json_valid")) is True
                    record["final_json_valid"] = result.get("final_json_valid", result.get("json_valid")) is True
                    actual_sources = result.get("sources", [])
                    expected_sources = capture["sources"] if use_retrieval else []
                    if fingerprint(actual_sources) != fingerprint(expected_sources):
                        record["failure_reason"] = "frozen_context_mismatch"
                        raise ValueError("Context changed during the controlled comparison")
                    allowed = {source["chunk_id"] for source in expected_sources}
                    cited = result.get("cited_ids", [])
                    record["citation_ids_valid"] = (record["final_json_valid"] and isinstance(cited, list)
                        and all(isinstance(item, str) and item in allowed for item in cited)
                        and not result.get("unsupported_citations"))
                    record["abstained"] = (result.get("response") or {}).get("insufficient_context")
                    if (not record["final_json_valid"] or result.get("response_valid") is False
                            or result.get("generation_status") == "invalid"):
                        record["status"] = "invalid_output"
                except Exception as error:
                    record["status"] = ("retrieval_failed" if use_retrieval and capture["status"] != "ok"
                                        else "failed")
                    record["error_type"] = type(error).__name__
                record["generation_call_ms"] = (round((time.perf_counter() - started) * 1000, 3)
                                                if record["generation_invoked"] else None)
                # Frozen contexts remove retrieval from generation timing. Adding the
                # one measured retrieval capture is a component estimate, not an HTTP timing.
                record["component_total_estimate_ms"] = (record["generation_call_ms"] + (
                    capture["retrieval_ms"] if use_retrieval and capture["status"] == "ok" else 0)
                    if record["generation_call_ms"] is not None else None)
                records.append(record)
                if on_attempt:
                    on_attempt(record)
    return contexts, records


def mean(values):
    return statistics.mean(values) if values else None


def percentile95(values):
    return sorted(values)[max(0, math.ceil(0.95 * len(values)) - 1)] if values else None


def retrieval_metrics(context, judgment):
    """Relevance is supplied by a reviewer, never inferred from ham/spam labels."""
    ids = list(dict.fromkeys(row.get("message_id") or row["chunk_id"] for row in context["sources"]))
    labels = (judgment or {}).get("message_relevance", {})
    precision = (sum(labels[i] is True for i in ids) / len(ids)
                 if ids and all(type(labels.get(i)) is bool for i in ids) else None)
    recall = None
    judged_size = (judgment or {}).get("judged_corpus_size")
    complete = bool((judgment or {}).get("complete_judged_corpus") is True
                    and (judgment or {}).get("judged_corpus_id") and (judgment or {}).get("reviewer")
                    and type(judged_size) is int and judged_size > 0 and len(labels) == judged_size
                    and all(type(value) is bool for value in labels.values()))
    relevant = {i for i, label in labels.items() if label is True}
    if complete and relevant and all(i in labels for i in ids):
        recall = len(set(ids) & relevant) / len(relevant)
    return {"question_id": context["question_id"], "returned_unique_messages": len(ids),
            "precision_at_k": precision, "recall_at_k": recall,
            "complete_judged_corpus": complete,
            "judged_corpus_size": judged_size,
            "judged_corpus_id": (judgment or {}).get("judged_corpus_id")}


def summarize(records, contexts, reviews=None, relevance=None):
    reviews, relevance = reviews or {}, relevance or {}
    table = []
    for strategy, retrieval in CONDITIONS:
        rows = [r for r in records if r["condition"] == condition_name(strategy, retrieval)]
        attempted = len(rows)
        reviewed = [reviews[r["attempt_id"]] for r in rows if r["attempt_id"] in reviews
                    and reviews[r["attempt_id"]].get("reviewer")]
        support = [r for r in reviewed if type(r.get("supported_factual_claims")) is int
                   and type(r.get("total_factual_claims")) is int
                   and 0 <= r["supported_factual_claims"] <= r["total_factual_claims"]]
        claims = sum(r["total_factual_claims"] for r in support)
        quality = [r["quality_score"] for r in reviewed if type(r.get("quality_score")) is int
                   and r["quality_score"] in (0, 1, 2)]
        citation_support = [r["citations_support_claims"] for r in reviewed
                            if type(r.get("citations_support_claims")) is bool]
        abstention_reviews = [r["correct_abstention"] for r in reviewed
                              if type(r.get("correct_abstention")) is bool]
        timings = [r["generation_call_ms"] for r in rows if r["generation_call_ms"] is not None]
        token_rows = [(r.get("response") or {}).get("tokens", {}) for r in rows]
        prompt = [r["prompt"] for r in token_rows if isinstance(r.get("prompt"), (int, float))]
        output = [r["output"] for r in token_rows if isinstance(r.get("output"), (int, float))]
        table.append({"condition": condition_name(strategy, retrieval), "attempts": attempted,
            "failures": sum(r["status"] != "ok" for r in rows),
            "generation_calls": sum(r.get("generation_invoked", False) for r in rows),
            "first_pass_json_rate": sum(r["first_pass_json_valid"] for r in rows) / attempted if attempted else None,
            "final_json_rate": sum(r["final_json_valid"] for r in rows) / attempted if attempted else None,
            "citation_membership_rate": sum(r["citation_ids_valid"] for r in rows) / attempted if attempted else None,
            "abstentions": sum(r.get("abstained") is True for r in rows),
            "generation_call_median_ms": statistics.median(timings) if timings else None,
            "generation_call_p95_ms": percentile95(timings),
            "mean_prompt_tokens": mean(prompt), "mean_output_tokens": mean(output),
            "token_records": len([r for r in token_rows if r]),
            "human_quality_mean": mean(quality), "quality_reviews": len(quality),
            "human_citation_support_rate": mean(citation_support), "citation_support_reviews": len(citation_support),
            "human_correct_abstention_rate": mean(abstention_reviews), "abstention_reviews": len(abstention_reviews),
            "supported_claim_fraction": sum(r["supported_factual_claims"] for r in support) / claims if claims else None,
            "reviewed_factual_claims": claims})
    return {"conditions": table, "recorded_attempts": len(records),
            "retrieval": [retrieval_metrics(c, relevance.get(c["question_id"])) for c in contexts],
            "retrieval_capture_median_ms": statistics.median([c["retrieval_ms"] for c in contexts]) if contexts else None,
            "retrieval_capture_p95_ms": percentile95([c["retrieval_ms"] for c in contexts]),
            "human_review_note": "Citation membership is not claim support. Null quality/relevance values mean not reviewed."}


def review_template(record):
    return {"attempt_id": record["attempt_id"], "reviewer": None, "quality_score": None,
            "supported_factual_claims": None, "total_factual_claims": None,
            "citations_support_claims": None, "correct_abstention": None,
            "consistency_notes": None, "failure_case": None}


def relevance_template(contexts):
    return {c["question_id"]: {"reviewer": None, "complete_judged_corpus": False,
            "judged_corpus_id": None, "judged_corpus_size": None,
            "recall_note": "Do not mark a retrieved candidate pool complete. Supply a Boolean judgment for every message in the stated judged corpus, and state its scope and size.",
            "message_relevance": {
                row.get("message_id") or row["chunk_id"]: None for row in c["sources"]}}
            for c in contexts}


def fmt(value, percent=False):
    if value is None:
        return "Not measured"
    return f"{value * 100:.1f}%" if percent else f"{value:.3f}"


def write_summary(path, meta, summary):
    scheduled = meta.get("scheduled_attempts", meta["question_count"] * meta["repeats"] * len(CONDITIONS))
    recorded = summary["recorded_attempts"]
    lines = ["# Public SMS Explorer evaluation", "", f"Run: `{meta['run_id']}`. "
             f"Questions: {meta['question_count']}; repeats: {meta['repeats']}; k: {meta['k']}.",
             f"Recorded attempts: {recorded} of {scheduled}; "
             f"status: {'complete' if recorded == scheduled else 'partial run' }.", "",
             "This controlled component run freezes one real retrieved context per question. "
             "It does not measure HTTP throughput. Generation timing excludes the frozen retrieval capture.", "",
             "| Condition | Attempts | Failures | First JSON | Final JSON | Citation IDs | Generation median ms | Generation p95 ms | Prompt tokens | Output tokens | Human quality | Claim support |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for row in summary["conditions"]:
        values = [row["condition"], str(row["attempts"]), str(row["failures"]),
                  fmt(row["first_pass_json_rate"], True), fmt(row["final_json_rate"], True),
                  fmt(row["citation_membership_rate"], True), fmt(row["generation_call_median_ms"]),
                  fmt(row["generation_call_p95_ms"]), fmt(row["mean_prompt_tokens"]),
                  fmt(row["mean_output_tokens"]), fmt(row["human_quality_mean"]),
                  fmt(row["supported_claim_fraction"], True)]
        lines.append("| " + " | ".join(values) + " |")
    lines += ["", "JSON and citation rates include all recorded attempts, including failed calls. "
              "A complete run records every scheduled attempt. Uninvoked model calls have no generation latency. "
              "Citation IDs checks membership only; it does not verify facts. Human quality uses scores 0, 1, 2. "
              "Review counts and abstentions are in summary.json.", "",
              f"Retrieval capture median: {fmt(summary['retrieval_capture_median_ms'])} ms; "
              f"p95: {fmt(summary['retrieval_capture_p95_ms'])} ms.", "",
              "| Question | Returned unique messages | Human precision at k | Human recall at k | Complete judged corpus |",
              "|---|---:|---:|---:|---|"]
    for row in summary["retrieval"]:
        lines.append(f"| {row['question_id']} | {row['returned_unique_messages']} | "
                     f"{fmt(row['precision_at_k'], True)} | {fmt(row['recall_at_k'], True)} | "
                     f"{row['complete_judged_corpus']} |")
    lines += ["", "Recall is withheld unless a reviewer supplies a complete judged corpus and relevant message IDs. "
              "Its explicit size must match the number of Boolean message judgments. State that corpus's scope; "
              "do not interpret a candidate pool as a complete search corpus. "
              "No label-agreement or keyword heuristic is presented as relevance or hallucination. "
              "Review failure cases, citation support and consistency in review_template.jsonl. "
              "Use --summarize with completed review files to update reviewed results.", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def collect_metadata(ollama, pipeline, question_path):
    app_root = ROOT / "backend/app" if (ROOT / "backend/app").is_dir() else ROOT / "app"
    files = [question_path, app_root / "rag/prompts.py", app_root / "rag/pipeline.py",
             app_root / "rag/ollama.py", app_root / "rag/store.py",
             ROOT / "data/processed/explorer/corpus_manifest.json"]
    digests = {str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else p.name:
               hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()}
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, stderr=subprocess.DEVNULL,
                                         timeout=5, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        commit = None
    try:
        with urllib.request.urlopen(ollama.host() + "/api/tags", timeout=10) as response:
            tags = json.load(response).get("models", [])
    except (OSError, ValueError):
        tags = []
    try:
        with urllib.request.urlopen(ollama.host() + "/api/version", timeout=10) as response:
            ollama_version = json.load(response).get("version")
    except (OSError, ValueError):
        ollama_version = None
    selected = {"llm": ollama.llm_model(), "embedding": ollama.embed_model()}
    models = {kind: {"requested_name": name, "digest": next((row.get("digest") for row in tags
               if row.get("name") == name or row.get("name") == name + ":latest"), None)}
              for kind, name in selected.items()}
    versions = {}
    for package in ("fastapi", "pydantic", "psycopg"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    return {"models": models, "ollama_url": ollama.host(), "ollama_version": ollama_version,
            "file_sha256": digests,
            "code_commit": commit, "runner_host": {"platform": platform.platform(), "machine": platform.machine(),
            "python": platform.python_version(), "logical_cpus": os.cpu_count()}, "package_versions": versions,
            "inference_host_note": "Server hardware is not probed; record its GPU/CPU and memory separately.",
            "generation_settings": {"temperature": 0, "seed": 42, "num_predict": pipeline.PUBLIC_SUMMARY_NUM_PREDICT,
                                    "num_ctx": None, "generation_budget_seconds": pipeline.GENERATION_BUDGET_SECONDS,
                                    "context_note": "num_ctx is not configured; model runtime defaults apply"}}


def load_reviews(path):
    if path is None:
        return {}
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len({row["attempt_id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate attempt IDs in review file")
    return {row["attempt_id"]: row for row in rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, default=ROOT / "evaluation/explorer_questions.json")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--k", type=int, default=3)
    parser.add_argument("--order-seed", type=int, default=42)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--skip-warmup", action="store_true")
    parser.add_argument("--code-commit", help="Source commit, useful when a Docker image contains no .git directory")
    parser.add_argument("--summarize", type=Path, help="Existing run directory; makes no model or database calls")
    parser.add_argument("--reviews", type=Path, help="Completed JSONL copy of review_template.jsonl")
    parser.add_argument("--relevance", type=Path, help="Completed JSON copy of relevance_template.json")
    args = parser.parse_args()
    if args.summarize:
        out = args.summarize
        meta = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
        contexts = json.loads((out / "retrieval_contexts.json").read_text(encoding="utf-8"))
        records = [json.loads(line) for line in (out / "attempts.jsonl").read_text(encoding="utf-8").splitlines() if line]
    else:
        data = json.loads(args.questions.read_text(encoding="utf-8"))
        questions = validate_questions(data)
        if args.repeats < 1 or not 1 <= args.k <= 5:
            parser.error("repeats must be positive and k must be between 1 and 5")
        if args.code_commit and not re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", args.code_commit):
            parser.error("code-commit must be a full hexadecimal Git commit ID")
        sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
        from app.db import connect
        from app.rag import ollama, pipeline, prompts
        run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
        out = args.out or ROOT / "evidence/sprint3" / run_id
        out.mkdir(parents=True, exist_ok=False)
        (out / "questions.json").write_text(args.questions.read_text(encoding="utf-8"), encoding="utf-8")
        meta = {"run_id": run_id, "protocol_version": data.get("protocol_version"),
                "question_count": len(questions), "repeats": args.repeats, "k": args.k,
                "scheduled_attempts": len(questions) * args.repeats * len(CONDITIONS),
                "execution_order_seed": args.order_seed, "started_utc": datetime.now(timezone.utc).isoformat(),
                **collect_metadata(ollama, pipeline, args.questions)}
        if args.code_commit:
            meta["code_commit"] = args.code_commit.lower()
            meta["code_commit_source"] = "operator supplied"
        meta["warmup"] = {"requested": not args.skip_warmup, "status": "skipped"}
        if not args.skip_warmup:
            started = time.perf_counter()
            try:
                ollama.embed(["Public SMS evaluation warmup."], "query")
                ollama.chat([{"role": "system", "content": "Return a short evidence limitation in the required JSON."},
                             {"role": "user", "content": "No source passages are provided."}],
                            schema=prompts.schema_for("ask", "zero_shot"),
                            num_predict=pipeline.PUBLIC_SUMMARY_NUM_PREDICT)
                meta["warmup"]["status"] = "completed"
            except Exception as error:
                meta["warmup"].update(status="failed", error_type=type(error).__name__)
            meta["warmup"]["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 3)
        (out / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        with (out / "attempts.jsonl").open("w", encoding="utf-8") as handle:
            persisted_contexts = []
            def persist_context(context):
                persisted_contexts.append(context)
                (out / "retrieval_contexts.json").write_text(
                    json.dumps(persisted_contexts, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
            def persist(record):
                handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
                handle.flush()
                print(record["attempt_id"], record["status"], flush=True)
            contexts, records = execute(questions, connect, pipeline.retrieve, pipeline.run,
                                       args.repeats, args.k, args.order_seed, persist, persist_context)
        (out / "retrieval_contexts.json").write_text(json.dumps(contexts, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
        (out / "review_template.jsonl").write_text("".join(json.dumps(review_template(r)) + "\n" for r in records), encoding="utf-8")
        (out / "relevance_template.json").write_text(json.dumps(relevance_template(contexts), indent=2) + "\n", encoding="utf-8")
        meta["finished_utc"] = datetime.now(timezone.utc).isoformat()
        (out / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    summary = summarize(records, contexts, load_reviews(args.reviews),
                        json.loads(args.relevance.read_text(encoding="utf-8")) if args.relevance else None)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    write_summary(out / "summary.md", meta, summary)
    print(f"Saved {out}; human relevance and claim-support review must be completed before quoting quality scores.")


if __name__ == "__main__":
    main()
