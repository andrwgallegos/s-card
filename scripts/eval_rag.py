"""Legacy project-assistant evaluation through the running API (standard library only).

For the Public SMS Example Explorer and report Section 5, use eval_explorer.py.
This older runner's metadata questions and label-agreement proxy describe a different task.

    python3 scripts/eval_rag.py                 # full run, ~10 minutes on a laptop GPU
    python3 scripts/eval_rag.py --quick         # 4 questions, 4 messages: a 1-minute smoke test

Three parts:
  1. Retrieval relevance: every held-out TEST message is used as a search query. Because the test split is
     never indexed, a neighbour's label agreeing with the query's true label is an honest relevance signal
     (precision@k), and a similarity-weighted vote of the neighbours is a retrieval-only classifier.
  2. Question answering (mode=ask): answer correctness, abstention on unanswerable questions, citation
     grounding, JSON validity, latency and tokens for zero-shot / few-shot / chain-of-thought with retrieval,
     and zero-shot WITHOUT retrieval as the baseline.
  3. Message explanation (mode=explain): verdict accuracy on a balanced sample of test messages, same configs.

Writes evidence/sprint3/rag_eval_results.json (every record) and evidence/sprint3/rag_eval_summary.md.
"""
import argparse
import csv
import json
import os
import re
import statistics
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = [("zero_shot", True), ("few_shot", True), ("cot", True), ("zero_shot", False)]


def post(base, path, body, timeout=200):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        return {"error": f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}"}
    except (urllib.error.URLError, TimeoutError) as exc:
        return {"error": f"{exc.__class__.__name__}: {exc}"}


def norm(text):
    # "5,159" == "5159" and "logistic-regression" == "logistic regression"
    return str(text).lower().replace(",", "").replace("-", " ")


def facts_found(text, expected):
    text = norm(text)
    return all(any(norm(alt) in text for alt in alternatives) for alternatives in expected)


def test_messages():
    with (ROOT / "data/processed/public_messages.csv").open(encoding="utf-8", newline="") as handle:
        return [row for row in csv.DictReader(handle) if row["split"] == "test"]


def label(config):
    strategy, retrieval = config
    return f"{strategy} + RAG" if retrieval else f"{strategy}, no retrieval"


def pct(value):
    return "n/a" if value is None else f"{value * 100:.1f}%"


def mean(values):
    values = [value for value in values if value is not None]
    return sum(values) / len(values) if values else None


def p95(values):
    values = sorted(values)
    return values[min(len(values) - 1, int(round(0.95 * (len(values) - 1))))] if values else None


# ------------------------------------------------------------------ 1. retrieval
def eval_retrieval(base, messages, k):
    records = []
    for row in messages:
        result = post(base, "/rag/search", {"query": row["text"], "k": k, "source": "public_message"})
        if "error" in result:
            records.append({"message_id": row["message_id"][:12], "error": result["error"]})
            continue
        hits = result["results"]
        agree = sum(hit["label"] == row["label"] for hit in hits)
        spam_weight = sum(hit["similarity"] for hit in hits if hit["label"] == "spam")
        total_weight = sum(hit["similarity"] for hit in hits) or 1.0
        records.append({"message_id": row["message_id"][:12], "label": row["label"],
                        "precision_at_k": agree / len(hits) if hits else 0.0,
                        "vote": "spam" if spam_weight / total_weight >= 0.5 else "ham",
                        "top1_similarity": hits[0]["similarity"] if hits else None})
    ok = [r for r in records if "error" not in r]
    spam = [r for r in ok if r["label"] == "spam"]
    ham = [r for r in ok if r["label"] == "ham"]
    return records, {
        "queries": len(ok), "errors": len(records) - len(ok), "k": k,
        "precision_at_k": mean([r["precision_at_k"] for r in ok]),
        "precision_at_k_spam": mean([r["precision_at_k"] for r in spam]),
        "precision_at_k_ham": mean([r["precision_at_k"] for r in ham]),
        "knn_vote_accuracy": mean([r["vote"] == r["label"] for r in ok]),
        "knn_vote_spam_recall": mean([r["vote"] == "spam" for r in spam]),
        "knn_vote_false_positive_rate": mean([r["vote"] == "spam" for r in ham]),
    }


# ------------------------------------------------------------------ 2 + 3. generation
def ask(base, text, mode, strategy, retrieval, k):
    return post(base, "/rag/ask", {"question": text, "mode": mode, "strategy": strategy, "k": k,
                                   "use_retrieval": retrieval})


ABSTAIN_TEXT = re.compile(r"insufficient.context|do not know|don't know|cannot (be )?determine", re.I)


def score_ask(record, question):
    """Correct = every expected fact in the answer (or, if unanswerable, the model abstained).

    Abstaining counts whether the model set insufficient_context or only wrote it in the answer text.
    """
    record["abstained"] = bool(record["abstained"]) or bool(ABSTAIN_TEXT.search(record["answer"] or ""))
    if question["answerable"]:
        record["correct"] = facts_found(record["answer"], question["expected"]) and not record["abstained"]
        record["hallucinated"] = not record["correct"] and not record["abstained"]
    else:
        record["correct"] = record["abstained"]
        record["hallucinated"] = not record["abstained"]


def eval_questions(base, questions, k):
    records = []
    for question in questions:
        for strategy, retrieval in CONFIGS:
            result = ask(base, question["question"], "ask", strategy, retrieval, k)
            record = {"id": question["id"], "question": question["question"], "config": label((strategy, retrieval)),
                      "answerable": question["answerable"]}
            if "error" in result:
                record["error"] = result["error"]
                records.append(record)
                continue
            response = result["response"]
            answer = response.get("answer", response.get("raw_text", ""))
            abstained = bool(response.get("insufficient_context"))
            context = " ".join(source["content"] for source in result["sources"])
            record.update({
                "answer": answer, "abstained": abstained, "confidence": response.get("confidence"),
                "context_has_answer": facts_found(context, question["expected"]) if question["answerable"] and retrieval else None,
                "grounded": result["grounded"], "json_valid": result["json_valid"],
                "cited_ids": result["cited_ids"], "unsupported_citations": result["unsupported_citations"],
                "source_ids": [source["chunk_id"] for source in result["sources"]],
                "latency_ms": result["latency_ms"], "tokens": result["tokens"],
                "reasoning_steps": response.get("reasoning_steps"),
            })
            score_ask(record, question)
            records.append(record)
            print(f"  {question['id']} {record['config']:<24} correct={record['correct']!s:<5} "
                  f"{result['latency_ms']['total']} ms", flush=True)
    return records


def eval_explain(base, sample, k):
    records = []
    for row in sample:
        for strategy, retrieval in CONFIGS:
            result = ask(base, row["text"], "explain", strategy, retrieval, k)
            record = {"message_id": row["message_id"][:12], "label": row["label"], "text": row["text"],
                      "config": label((strategy, retrieval))}
            if "error" in result:
                record["error"] = result["error"]
                records.append(record)
                continue
            response = result["response"]
            record.update({
                "verdict": response.get("verdict"), "correct": response.get("verdict") == row["label"],
                "red_flags": response.get("red_flags"), "explanation": response.get("explanation"),
                "retrieval_vote": (result.get("retrieval_vote") or {}).get("label"),
                "grounded": result["grounded"], "json_valid": result["json_valid"],
                "cited_ids": result["cited_ids"], "unsupported_citations": result["unsupported_citations"],
                "latency_ms": result["latency_ms"], "tokens": result["tokens"],
            })
            records.append(record)
            print(f"  {row['message_id'][:8]} ({row['label']}) {record['config']:<24} verdict={record['verdict']} "
                  f"{result['latency_ms']['total']} ms", flush=True)
    return records


def summarize(records, kind):
    table = []
    for config in CONFIGS:
        rows = [r for r in records if r["config"] == label(config) and "error" not in r]
        errors = sum(1 for r in records if r["config"] == label(config) and "error" in r)
        totals = [r["latency_ms"]["total"] for r in rows]
        entry = {"config": label(config), "n": len(rows), "errors": errors,
                 "correct": mean([r["correct"] for r in rows]),
                 "json_valid": mean([r["json_valid"] for r in rows]),
                 "grounded": mean([r["grounded"] for r in rows]) if config[1] else None,
                 "median_ms": statistics.median(totals) if totals else None, "p95_ms": p95(totals),
                 "mean_prompt_tokens": mean([r["tokens"]["prompt"] for r in rows]),
                 "mean_output_tokens": mean([r["tokens"]["output"] for r in rows])}
        if kind == "ask":
            answerable = [r for r in rows if r["answerable"]]
            unanswerable = [r for r in rows if not r["answerable"]]
            entry.update({"answerable_correct": mean([r["correct"] for r in answerable]),
                          "abstained_when_unanswerable": mean([r["correct"] for r in unanswerable]),
                          "hallucination_rate": mean([r["hallucinated"] for r in rows]),
                          "context_has_answer": mean([r["context_has_answer"] for r in answerable]) if config[1] else None})
        table.append(entry)
    return table


def failures(ask_records, explain_records, limit=15):
    """Most serious first: errors, hallucinations, wrong answers, wrong verdicts, then missing citations."""
    found = []  # (severity, text)
    for r in ask_records:
        if "error" in r:
            found.append((0, f"**{r['id']} / {r['config']}**: request error `{r['error']}`"))
        elif not r["correct"]:
            if not r["answerable"]:
                found.append((1, f"**{r['id']} / {r['config']}**: answered an unanswerable question (hallucination). "
                                 f"Q: {r['question']} A: {r['answer'][:220]!r}"))
            elif r["abstained"] and r["context_has_answer"] is None:
                continue  # no retrieval, so abstaining is the honest outcome, not a failure
            elif r["abstained"]:
                found.append((2, f"**{r['id']} / {r['config']}**: abstained"
                                 f"{' although the answer was retrieved' if r['context_has_answer'] else ' (answer not retrieved)'}. "
                                 f"Q: {r['question']}"))
            else:
                kind = "made-up answer (no retrieval)" if r["context_has_answer"] is None else "wrong or incomplete answer"
                found.append((2, f"**{r['id']} / {r['config']}**: {kind}. Q: {r['question']} A: {r['answer'][:220]!r}"))
        elif r["grounded"] is False:
            found.append((4, f"**{r['id']} / {r['config']}**: correct but not grounded (cited {r['cited_ids'] or 'nothing'}). "
                             f"A: {r['answer'][:160]!r}"))
    for r in explain_records:
        if "error" in r:
            found.append((0, f"**{r['message_id']} / {r['config']}**: request error `{r['error']}`"))
        elif not r["json_valid"]:
            found.append((2, f"**{r['message_id']} / {r['config']}**: invalid or truncated JSON"))
        elif not r["correct"]:
            found.append((3, f"**{r['message_id']} / {r['config']}**: called a {r['label']} message {r['verdict']} "
                             f"(neighbour vote said {r.get('retrieval_vote') or 'n/a'}). Text: {r['text'][:140]!r}"))
    found.sort(key=lambda item: item[0])
    return [text for _, text in found[:limit]], len(found)


def table_md(entries, columns):
    head = "| " + " | ".join(name for name, _ in columns) + " |\n|" + "---|" * len(columns) + "\n"
    return head + "".join("| " + " | ".join(fmt(e) for _, fmt in columns) + " |\n" for e in entries)


def write_report(path, meta, retrieval, ask_table, explain_table, failure_list, failure_count):
    ms = lambda key: (lambda e: "n/a" if e[key] is None else f"{e[key] / 1000:.1f} s")
    tok = lambda key: (lambda e: "n/a" if e[key] is None else f"{e[key]:.0f}")
    common = [("Config", lambda e: e["config"]), ("n", lambda e: str(e["n"]))]
    tail = [("JSON valid", lambda e: pct(e["json_valid"])), ("Grounded", lambda e: pct(e["grounded"])),
            ("Median latency", ms("median_ms")), ("p95 latency", ms("p95_ms")),
            ("Prompt tokens", tok("mean_prompt_tokens")), ("Output tokens", tok("mean_output_tokens"))]
    lines = [
        "# Sprint 3 RAG evaluation (generated)", "",
        f"Run {meta['finished']}{' (re-scored ' + meta['rescored'] + ')' if meta.get('rescored') else ''} against `{meta['base_url']}`, LLM `{meta['llm_model']}`, embeddings "
        f"`{meta['embedding_model']}`, k = {meta['k']}, temperature 0, seed 42. Generated by `scripts/eval_rag.py`; "
        "re-run it after any change instead of editing these numbers.", "",
        "## 1. Retrieval relevance (held-out test messages as queries)", "",
        f"{retrieval['queries']} test-split messages searched against the {meta['index_messages']} indexed "
        f"train/validation messages. A neighbour counts as relevant when its label matches the query's true label.", "",
        "| Metric | Value |", "|---|---|",
        f"| Precision@{retrieval['k']} (all) | {pct(retrieval['precision_at_k'])} |",
        f"| Precision@{retrieval['k']} (spam queries) | {pct(retrieval['precision_at_k_spam'])} |",
        f"| Precision@{retrieval['k']} (ham queries) | {pct(retrieval['precision_at_k_ham'])} |",
        f"| Similarity-weighted k-NN vote accuracy | {pct(retrieval['knn_vote_accuracy'])} |",
        f"| k-NN vote spam recall | {pct(retrieval['knn_vote_spam_recall'])} |",
        f"| k-NN vote false-positive rate | {pct(retrieval['knn_vote_false_positive_rate'])} |", "",
        "## 2. Question answering over project data", "",
        f"{meta['questions']} questions ({meta['unanswerable']} deliberately unanswerable). Correct = every expected "
        "fact appears in the answer; for unanswerable questions, correct = the model abstained. Grounded = every "
        "cited id was actually retrieved, and the answer cites something or abstains.", "",
        table_md(ask_table, common + [
            ("Correct", lambda e: pct(e["correct"])), ("Answerable correct", lambda e: pct(e["answerable_correct"])),
            ("Abstained on unanswerable", lambda e: pct(e["abstained_when_unanswerable"])),
            ("Hallucination rate", lambda e: pct(e["hallucination_rate"])),
            ("Answer in retrieved context", lambda e: pct(e["context_has_answer"]))] + tail),
        "## 3. Message explanation (spam / ham verdicts)", "",
        f"{meta['explain_messages']} held-out test messages, balanced spam/ham.", "",
        table_md(explain_table, common + [("Verdict accuracy", lambda e: pct(e["correct"]))] + tail),
        f"## 4. Failure cases ({failure_count} total, first {len(failure_list)} shown)", "",
        *[f"- {item}" for item in failure_list], "",
        "## Reading these numbers", "",
        "- Small samples: one question is 7.7 points of the QA score. Treat differences under ~10 points as noise.",
        "- Keyword matching can mark a correct paraphrase wrong (or a lucky guess right); spot-check the JSON records.",
        "- Latency is a single laptop (native Ollama on Apple GPU); the course cluster or Docker CPU will differ.",
        "- Known confound: the system prompt itself says S-Card uses TF-IDF + logistic regression on the UCI SMS Spam "
        "Collection, so q07 and q08 can be answered without retrieval. Treat the no-retrieval score on those two as "
        "prompt leakage, not model knowledge.", "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default=os.getenv("APP_URL", "http://localhost:8680") + "/api")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--explain-per-label", type=int, default=10)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--out", default=str(ROOT / "evidence/sprint3"))
    parser.add_argument("--rescore", metavar="RESULTS_JSON",
                        help="re-score saved answers with the current matching rules (no LLM calls)")
    args = parser.parse_args()
    base = args.url.rstrip("/")
    if args.rescore:
        return rescore(Path(args.rescore))

    status = json.load(urllib.request.urlopen(base + "/rag/status", timeout=10))
    if status.get("ollama") != "reachable" or not status.get("index") or status.get("models_missing"):
        raise SystemExit(f"RAG layer is not ready: {status}")
    questions = json.loads((ROOT / "evaluation/rag_eval_set.json").read_text(encoding="utf-8"))["questions"]
    messages = sorted(test_messages(), key=lambda row: row["message_id"])
    per_label = 2 if args.quick else args.explain_per_label
    sample = [r for r in messages if r["label"] == "spam"][:per_label] + [r for r in messages if r["label"] == "ham"][:per_label]
    if args.quick:
        questions = [q for q in questions if q["id"] in ("q01", "q05", "q09", "q11")]
        messages = messages[:50]

    print(f"1/3 retrieval over {len(messages)} test messages")
    started = time.time()
    retrieval_records, retrieval = eval_retrieval(base, messages, args.k)
    print(f"2/3 question answering: {len(questions)} questions x {len(CONFIGS)} configs")
    ask_records = eval_questions(base, questions, args.k)
    print(f"3/3 message explanation: {len(sample)} messages x {len(CONFIGS)} configs")
    explain_records = eval_explain(base, sample, args.k)

    ask_table, explain_table = summarize(ask_records, "ask"), summarize(explain_records, "explain")
    failure_list, failure_count = failures(ask_records, explain_records)
    index_messages = sum(row["chunks"] for row in status["index"] if row["source_type"] == "public_message")
    meta = {"finished": time.strftime("%Y-%m-%d %H:%M"), "base_url": base, "llm_model": status["llm_model"],
            "embedding_model": status["embedding_model"], "k": args.k, "questions": len(questions),
            "unanswerable": sum(not q["answerable"] for q in questions), "explain_messages": len(sample),
            "index_messages": index_messages, "seconds": round(time.time() - started), "quick": args.quick}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    suffix = "_quick" if args.quick else ""
    (out / f"rag_eval_results{suffix}.json").write_text(json.dumps({
        "meta": meta, "retrieval": retrieval, "ask_summary": ask_table, "explain_summary": explain_table,
        "ask_records": ask_records, "explain_records": explain_records, "retrieval_records": retrieval_records,
    }, indent=2), encoding="utf-8")
    write_report(out / f"rag_eval_summary{suffix}.md", meta, retrieval, ask_table, explain_table, failure_list, failure_count)
    print(f"Done in {meta['seconds']} s. Wrote {out / f'rag_eval_summary{suffix}.md'}")


def rescore(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    questions = {q["id"]: q for q in json.loads((ROOT / "evaluation/rag_eval_set.json").read_text(encoding="utf-8"))["questions"]}
    for record in data["ask_records"]:
        if "error" not in record:
            score_ask(record, questions[record["id"]])
    data["ask_summary"] = summarize(data["ask_records"], "ask")
    data["meta"]["rescored"] = time.strftime("%Y-%m-%d %H:%M")
    failure_list, failure_count = failures(data["ask_records"], data["explain_records"])
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    summary = path.with_name(path.name.replace("rag_eval_results", "rag_eval_summary")).with_suffix(".md")
    write_report(summary, data["meta"], data["retrieval"], data["ask_summary"], data["explain_summary"],
                 failure_list, failure_count)
    print(f"Re-scored {path.name}; wrote {summary}")


if __name__ == "__main__":
    main()
