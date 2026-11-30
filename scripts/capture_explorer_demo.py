"""Capture live public Explorer demonstrations for Q01 and Q06.

Requires the real app, a prepared/embedded index, and Ollama. This script does
not create screenshots or assign relevance/grounding scores automatically.
"""
import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = {
    "Q01": "Show public messages that offer prizes.",
    "Q06": "Compare the wording of the retrieved prize offers.",
}


def post(base, path, body):
    request = urllib.request.Request(
        base.rstrip("/") + "/api/explorer/" + path,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=190) as response:
            result = {"http_status": response.status, "response": json.load(response)}
    except urllib.error.HTTPError as error:
        # Avoid storing arbitrary proxy/exception bodies; these are not model evidence.
        result = {"http_status": error.code, "error": "service_rejected_request"}
    except (OSError, ValueError) as error:
        result = {"http_status": None, "error": type(error).__name__}
    result["client_elapsed_ms"] = round((time.perf_counter() - started) * 1000)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8680")
    parser.add_argument("--output", type=Path, default=ROOT / "evidence/explorer/live/demo_capture.json")
    args = parser.parse_args()
    runs = []
    for question_id, question in QUESTIONS.items():
        request = {"query": question, "k": 3, "source": "public_message", "label": "all"}
        search = post(args.base_url, "search", request)
        record = {"id": question_id, "query": question, "search": search, "generation": []}
        if search["http_status"] == 200:
            for strategy in ("zero_shot", "few_shot"):
                body = {"question": question, "k": 3, "source": "public_message",
                        "label": "all", "strategy": strategy, "mode": "ask", "use_retrieval": True}
                record["generation"].append({"strategy": strategy,
                                              **post(args.base_url, "ask", body)})
        runs.append(record)
    output = {"evidence_type": "live_http_capture", "base_url": args.base_url,
              "scope": "Q01/Q06 demonstration, not the 120-run team evaluation",
              "human_review_required": ["retrieval relevance", "claim support", "citation support"],
              "runs": runs}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {args.output}")
    failures = sum(r["search"]["http_status"] != 200 for r in runs)
    failures += sum(g["http_status"] != 200 for r in runs for g in r["generation"])
    print(f"Service failures: {failures}. Review retrieved text and claims before reporting quality.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
