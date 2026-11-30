"""Offline tests for the Sprint 3 RAG layer: no Ollama and no database needed.

    docker compose cp tests/test_rag.py backend:/tmp/test_rag.py
    docker compose exec -T -e PYTHONPATH=/app backend python -m pytest /tmp/test_rag.py -q
"""
import importlib
import json
import sys
from pathlib import Path

local_backend = Path(__file__).resolve().parents[1] / "backend"
if local_backend.is_dir():
    sys.path.insert(0, str(local_backend))

pipeline = importlib.import_module("app.rag.pipeline")
prompts = importlib.import_module("app.rag.prompts")
build_index = importlib.import_module("app.rag.build_index")
bootstrap = importlib.import_module("app.bootstrap")


def source(chunk_id, label=None, similarity=0.8, source_type="public_message"):
    return {"chunk_id": chunk_id, "source_type": source_type, "title": "t", "content": "c",
            "label": label, "similarity": similarity}


def test_parse_json_accepts_objects_only():
    assert pipeline.parse_json('{"answer": "x"}') == ({"answer": "x"}, True)
    assert pipeline.parse_json("[1, 2]") == ({}, False)
    assert pipeline.parse_json("not json") == ({}, False)


def test_cited_ids_merges_list_and_inline_citations():
    parsed = {"cited_sources": ["[doc:manifest#0]", "doc:manifest#0"],
              "answer": "5,159 remain [doc:DATA_PROVENANCE.md#1]. See msg:0123456789ab."}
    assert pipeline.cited_ids(parsed) == ["doc:manifest#0", "doc:DATA_PROVENANCE.md#1", "msg:0123456789ab"]


def test_grounding_rules():
    retrieved = {"doc:a#0", "doc:b#1"}
    assert pipeline.grounding({}, ["doc:a#0"], retrieved, True) is True
    assert pipeline.grounding({}, ["doc:zzz#9"], retrieved, True) is False           # cites something not retrieved
    assert pipeline.grounding({}, [], retrieved, True) is False                      # answers without citing
    assert pipeline.grounding({"insufficient_context": True}, [], retrieved, True) is True  # abstaining is grounded
    assert pipeline.grounding({}, [], set(), False) is None                          # no retrieval: not applicable


def test_retrieval_vote_is_similarity_weighted():
    vote = pipeline.retrieval_vote([source("msg:1", "spam", 0.9), source("msg:2", "ham", 0.3), source("msg:3", "ham", 0.3)])
    assert vote == {"label": "spam", "spam_share": 0.6}
    assert pipeline.retrieval_vote([source("doc:x#0", source_type="project_doc")]) is None


def test_cot_schema_requires_reasoning_first():
    for mode in prompts.MODES:
        schema = prompts.schema_for(mode, "cot")
        assert list(schema["properties"])[0] == "reasoning_steps"
        assert schema["required"][0] == "reasoning_steps"
        assert "reasoning_steps" not in prompts.schema_for(mode, "zero_shot")["properties"]


def test_few_shot_examples_match_their_schemas():
    for mode in prompts.MODES:
        schema = prompts.schema_for(mode, "few_shot")
        for _, example in prompts.FEW_SHOT[mode]:
            assert set(schema["required"]) <= set(example)


def test_build_messages_shapes():
    sources = [source("msg:aaaaaaaaaaaa", "spam", 0.9), source("msg:bbbbbbbbbbbb", "ham", 0.5)]
    zero = prompts.build_messages("explain", "zero_shot", "WIN a prize", sources, True)
    assert [m["role"] for m in zero] == ["system", "user"]
    assert "[msg:aaaaaaaaaaaa] (label spam" in zero[-1]["content"]
    assert "Neighbour vote: 1 of 2 similar examples are spam" in zero[-1]["content"]
    few = prompts.build_messages("ask", "few_shot", "How many?", sources, True)
    assert [m["role"] for m in few] == ["system", "user", "assistant", "user", "assistant", "user"]
    json.loads(few[2]["content"])
    no_rag = prompts.build_messages("ask", "zero_shot", "How many?", sources, False)
    assert "Context passages" not in no_rag[-1]["content"]


def test_markdown_chunks_respect_size_and_headings():
    text = "# A\n\n" + "\n\n".join(["word " * 60] * 10) + "\n\n## B\n\nshort"
    chunks = build_index.split_markdown(text)
    assert {title for title, _ in chunks} == {"A", "B"}
    assert all(len(body) <= build_index.MAX_CHARS + 400 for _, body in chunks)


def test_reasoning_steps_are_scanned_for_citations():
    parsed = {"answer": "IndexedDB", "cited_sources": [], "insufficient_context": False,
              "confidence": "high", "reasoning_steps": ["doc:README.md#2 says browser storage"]}
    assert pipeline.cited_ids(parsed) == ["doc:README.md#2"]


def test_payload_rejects_missing_fields_and_accepts_few_shot_examples():
    assert pipeline.payload_valid({"answer": "x"}, "ask", "zero_shot") is False
    for mode in prompts.MODES:
        for _, example in prompts.FEW_SHOT[mode]:
            assert pipeline.payload_valid(example, mode, "few_shot")


def test_unsupported_citations_are_removed():
    parsed = {"answer": "See [doc:real#0] and [doc:fake#9].",
              "cited_sources": ["doc:real#0", "doc:fake#9"],
              "insufficient_context": False, "confidence": "high"}
    cleaned, supported, unsupported = pipeline.restrict_citations(parsed, {"doc:real#0"})
    assert supported == ["doc:real#0"]
    assert unsupported == ["doc:fake#9"]
    assert cleaned["cited_sources"] == ["doc:real#0"]
    assert "doc:fake#9" not in pipeline.drop_unsupported_mentions(parsed["answer"], unsupported)
    assert pipeline.grounding(parsed, pipeline.cited_ids(parsed), {"doc:real#0"}, True) is False


def test_system_prompt_does_not_answer_q07_or_q09():
    blob = " ".join(prompts.SYSTEM.values()).lower()
    for leaked in ("logistic", "tf-idf", "uci", "indexeddb", "browser storage"):
        assert leaked not in blob


def test_model_card_numbers_come_from_manifest():
    root = bootstrap.project_root()
    manifest = json.loads((root / "data/processed/manifest.json").read_text(encoding="utf-8"))
    model = json.loads((root / "frontend/public/model.json").read_text(encoding="utf-8"))
    text = " ".join(body for _, body in build_index.model_card(manifest, model))
    assert f"{manifest['clean_rows']:,}" in text and f"{manifest['duplicate_rows']:,}" in text
    assert "86.7%" in text  # protect profile test recall
