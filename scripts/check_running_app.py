"""Smoke-test the site through its public URL, including the professor's Explorer cases."""
import argparse
import json
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8680")
    parser.add_argument("--require-neural", action="store_true",
                        help="also require real PostgreSQL, pgvector and a successful Ollama selection")
    args = parser.parse_args()

    def request(path, data=None):
        payload = None if data is None else json.dumps(data).encode()
        req = urllib.request.Request(args.url.rstrip("/") + path, data=payload,
                                     headers={"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=55 if args.require_neural else 25)

    def get(path, data=None):
        with request(path, data) as response:
            return json.load(response)

    for asset in ("app.mjs", "scorer.mjs", "store.mjs", "explorer.mjs", "showcase.mjs",
                  "visitor.mjs", "presenter.mjs", "presenter-evidence.mjs", "character-model.mjs"):
        with request("/" + asset) as response:
            content_type = response.headers.get_content_type()
            assert content_type in ("application/javascript", "text/javascript"), (asset, content_type)
    for asset, mime in (("Team7_Poster.pdf", "application/pdf"), ("architecture.svg", "image/svg+xml"),
                        ("sequence.svg", "image/svg+xml"), ("manifest.json", "application/json"),
                        ("browser-run.json", "application/json"),
                        ("character-transfer-exais-v2.json", "application/json")):
        with request("/public/release/" + asset) as response:
            assert response.headers.get_content_type() == mime, (asset, response.headers.get_content_type())
            assert response.read(1), asset
    assert get("/public/model.json")["features"]
    assert get("/public/character-model-v1.json")["model_id"] == "sms-char-lr-v1"
    assert get("/api/health")["status"] == "OK"
    ready = get("/api/ready")
    assert ready["public_messages"] == 5159 and ready["public_corpus"]["chunks"] == 3178, ready
    print(f"Ready: {ready['public_messages']} messages, {ready['public_corpus']['chunks']} training chunks.")
    for name, count in (("distribution", 6), ("metrics", 2), ("false_positives", 5), ("model_registry", 1)):
        result = get("/api/demo/" + name)
        assert len(result["rows"]) == count, result
        print(f"{name}: {count} rows from {result['engine']}")
    metrics = get("/api/demo/metrics")["rows"]
    assert [(r["tp"], r["fp"], r["tn"], r["fn"]) for r in metrics] == [(111,5,899,17),(118,19,885,10)]

    question = "Show public messages that advertise ringtones."
    options = {"source": "public_message", "label": "all", "k": 3}
    hits = get("/api/explorer/search", {"query": question, **options})
    assert len({row["message_id"] for row in hits["results"]}) == 3, hits
    assert all(row["split"] == "train" for row in hits["results"]), hits
    assert any("tone" in row["content"].lower() for row in hits["results"]), hits
    ask = {"question": question, "mode": "ask", "strategy": "few_shot", **options}
    if args.require_neural:
        ask["summary_mode"] = "llm"
    answer = get("/api/explorer/ask", ask)
    quoted = {row["chunk_id"]: row["content"] for row in answer["sources"]}
    assert answer["evidence"] and all(quoted[e["chunk_id"]] == e["quote"] for e in answer["evidence"]), answer
    if args.require_neural:
        assert ready["database"] == "connected", ready
        assert answer["retrieval_method"] == "pgvector" and answer["model_status"] == "used", answer
    print(f"Ringtones: {len(hits['results'])} sources, {len(answer['evidence'])} linked excerpts "
          f"({answer['retrieval_method']}, {answer['summary_method']}).")
    for override in ({"use_retrieval": False}, {"question": "What percentage of all modern SMS scams use prizes?"}):
        control = get("/api/explorer/ask", {**ask, **override})
        assert control["response"]["insufficient_context"] and not control["evidence"], control
    print("Passed the no-context and unsupported prevalence controls.")


if __name__ == "__main__":
    main()
