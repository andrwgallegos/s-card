"""RAG pipeline: embed question -> retrieve top-k from pgvector -> prompt -> LLM -> validate.

Each answer carries the sources it was given, the ids the model cited, a grounding
check (every cited id must be one of the retrieved ids) and a latency breakdown.
This membership check does not measure whether each factual claim is supported.
"""
from copy import deepcopy
import json
import re
import time

from pydantic import ValidationError

from . import ollama, prompts, store

_ID_PATTERN = re.compile(r"\b((?:msg|doc):[A-Za-z0-9_.\-/]+(?:#\d+)?)")
_PUBLIC_REFERENCE_PATTERN = re.compile(r"\[?(\b(?:ref|demo):\d+\b)\]?")


def parse_json(text):
    try:
        value = json.loads(text)
        return (value, True) if isinstance(value, dict) else ({}, False)
    except (TypeError, ValueError):
        return {}, False


def cited_ids(parsed, *, public_refs=None):
    """Ids from cited_sources plus any id written in the answer or reasoning."""
    if not isinstance(parsed, dict):
        return []
    items = parsed.get("cited_sources")
    ids = [item.strip().strip("[]") for item in items if isinstance(item, str)] if isinstance(items, list) else []
    parts = [str(parsed.get(key, "")) for key in ("answer", "explanation")]
    steps = parsed.get("reasoning_steps") or []
    if isinstance(steps, list):
        parts.extend(str(step) for step in steps)
    text = " ".join(parts)
    ids += [match.rstrip(".") for match in _ID_PATTERN.findall(text)]
    if public_refs is not None:
        ids += _PUBLIC_REFERENCE_PATTERN.findall(text)
        ids = [public_refs.get(item, item) for item in ids]
    return list(dict.fromkeys(item for item in ids if item))


def payload_valid(parsed, mode, strategy):
    """Validate generated fields with the same strict Pydantic model as the JSON schema."""
    if not isinstance(parsed, dict):
        return False
    try:
        prompts.output_model(mode, strategy).model_validate(parsed)
        return True
    except (ValidationError, ValueError, TypeError):
        # Validation exceptions include raw input; never log or return them.
        return False


def drop_unsupported_mentions(text, unsupported, *, strip_public_refs=False):
    if strip_public_refs:
        text = _PUBLIC_REFERENCE_PATTERN.sub("", text)
    for item in unsupported:
        text = text.replace(f"[{item}]", "").replace(item, "")
    cleaned = " ".join(text.split())
    return re.sub(r"\s+([,.;:!?])", r"\1", cleaned) if strip_public_refs else cleaned


def restrict_citations(parsed, retrieved_ids, *, public_refs=None):
    """Keep only citations whose ids were actually retrieved.

    The model copy is left unchanged. Unsupported ids are returned separately so
    the caller can reject them without hiding that the model invented them.
    """
    found = cited_ids(parsed, public_refs=public_refs)
    allowed = set(retrieved_ids)
    supported = [item for item in found if item in allowed]
    unsupported = [item for item in found if item not in allowed]
    cleaned = dict(parsed) if isinstance(parsed, dict) else {}
    if cleaned:
        cleaned["cited_sources"] = supported
    return cleaned, supported, unsupported


def grounding(parsed, cited, retrieved_ids, use_retrieval):
    """True when the answer only cites retrieved passages and either cites something or abstains."""
    if not use_retrieval:
        return None
    unsupported = [item for item in cited if item not in retrieved_ids]
    abstained = bool(parsed.get("insufficient_context"))
    return not unsupported and (bool(cited) or abstained)


def retrieval_vote(sources):
    """Similarity-weighted label vote of retrieved messages: a retrieval-only baseline classifier."""
    weights = {"spam": 0.0, "ham": 0.0}
    for source in sources:
        if source.get("label") in weights:
            weights[source["label"]] += max(source["similarity"], 0.0)
    total = sum(weights.values())
    if not total:
        return None
    return {"label": max(weights, key=weights.get), "spam_share": round(weights["spam"] / total, 3)}


def retrieve(conn, question, mode, k, labels=None, source="all"):
    """Distinct top-k chunks for the question.

    labels restricts the example messages in ask mode. Explain mode never takes a
    label filter: the neighbour vote must see both classes to mean anything.
    """
    if mode == "explain" and labels:
        raise ValueError("explain mode does not accept a label filter")
    query_vector = ollama.embed([question], "query")[0]
    model = ollama.embed_model()
    if source != "all" and mode == "ask":
        options = {"labels": labels}
        if source == "public_message":
            options["distinct_messages"] = True
        return store.search(conn, query_vector, k, [source], model, **options)
    if mode == "explain":
        return store.search(conn, query_vector, k, ["public_message"], model)
    # Project documents answer most questions; a few similar messages give examples.
    docs = store.search(conn, query_vector, k, ["project_doc"], model)
    messages = store.search(conn, query_vector, max(2, k // 2), ["public_message"], model, labels=labels)
    return docs + messages


SOURCE_FIELDS = ("chunk_id", "source_type", "title", "label", "split", "similarity", "content", "metadata",
                 "message_id", "source_row", "source_url", "doc_path")


GENERATION_BUDGET_SECONDS = 170
PUBLIC_SUMMARY_NUM_PREDICT = 120


def inspect_output(raw, mode, strategy, retrieved_ids, use_retrieval, *, public_refs=None):
    parsed, parsed_ok = parse_json(raw)
    schema_ok = parsed_ok and payload_valid(parsed, mode, strategy)
    found = cited_ids(parsed, public_refs=public_refs) if parsed_ok else list(dict.fromkeys(
        match.rstrip(".") for match in _ID_PATTERN.findall(raw if isinstance(raw, str) else "")))
    cleaned, supported, unsupported = restrict_citations(
        parsed if parsed_ok else {"cited_sources": found}, retrieved_ids, public_refs=public_refs)
    grounded = grounding(parsed if parsed_ok else {}, found, set(retrieved_ids), use_retrieval)
    citation_ok = not unsupported and (bool(grounded) if use_retrieval else not found)
    answer_has_text = True
    if public_refs is not None:
        answer = parsed["answer"] if schema_ok else ""
        answer_text = _ID_PATTERN.sub("", _PUBLIC_REFERENCE_PATTERN.sub("", answer))
        # A lead-in followed only by references is still an incomplete answer.
        answer_tail = answer_text.rpartition(":")[2]
        answer_has_text = any(word.casefold() not in {"and", "or"} for word in re.findall(r"[^\W_]+", answer_tail))
    return {"parsed": parsed, "schema_ok": schema_ok, "cleaned": cleaned,
            "supported": supported, "unsupported": unsupported, "grounded": grounded,
            "answer_has_text": answer_has_text,
            "response_valid": schema_ok and citation_ok and answer_has_text}


def combine_stats(attempts, key):
    values = [stats.get(key) for stats in attempts]
    # Missing token counts remain unknown rather than looking like a free call.
    return None if any(value is None for value in values) else sum(values)


def run(conn, question, mode="ask", strategy="zero_shot", k=5, use_retrieval=True, labels=None, source="all",
        *, sources_override=None):
    """Run generation with one bounded repair.

    sources_override is an internal evaluation hook. Public requests cannot set it.
    No-retrieval conditions always discard context, including a supplied override.
    """
    started = time.perf_counter()
    deadline = started + GENERATION_BUDGET_SECONDS
    if not use_retrieval:
        sources = []
    elif sources_override is not None:
        if not isinstance(sources_override, list) or any(not isinstance(item, dict) for item in sources_override):
            raise ValueError("sources_override must be a trusted list of retrieved records")
        sources = deepcopy(sources_override)
    elif source == "all":
        # Keep the existing call shape for project clients and evaluation hooks.
        sources = retrieve(conn, question, mode, k, labels)
    else:
        sources = retrieve(conn, question, mode, k, labels, source=source)
    retrieval_ms = round((time.perf_counter() - started) * 1000)

    # Public Explorer comparisons are evidence controls: keep instructions fixed
    # and change only the supplied context. Legacy project assistants retain
    # their general-knowledge no-retrieval prompt.
    public_sms = source == "public_message" and mode == "ask"
    retrieved_ids = [item["chunk_id"] for item in sources]
    schema = prompts.schema_for(mode, strategy)
    model_options = {}
    public_refs = None
    prompt_sources = sources
    if public_sms:
        public_refs = {f"ref:{index}": chunk_id for index, chunk_id in enumerate(retrieved_ids, start=1)}
        prompt_sources = [{**item, "chunk_id": ref} for ref, item in zip(public_refs, sources)]
        schema["properties"]["answer"]["maxLength"] = 240
        citations = schema["properties"]["cited_sources"]
        citations["maxItems"] = min(2, len(public_refs))
        if public_refs:
            citations["items"]["enum"] = list(public_refs)
        if strategy != "cot":
            model_options["num_predict"] = PUBLIC_SUMMARY_NUM_PREDICT
    messages = prompts.build_messages(mode, strategy, question, prompt_sources, use_retrieval or public_sms,
                                     public_sms=public_sms)
    remaining = deadline - time.perf_counter()
    if remaining <= 0:
        raise ollama.LLMTimeout("Generation deadline exhausted")
    raw, stats = ollama.chat(messages, schema=schema, timeout=remaining, **model_options)
    attempts = [stats]
    first = inspect_output(raw, mode, strategy, retrieved_ids, use_retrieval, public_refs=public_refs)
    checked = first
    repair_attempted = False
    if not first["response_valid"] and deadline - time.perf_counter() > 1:
        repair_attempted = True
        repair_messages = deepcopy(messages)
        # Preserve the same query and context; do not feed raw malformed model text
        # into the prompt or expose a Pydantic exception that contains private input.
        repair_messages[-1]["content"] += (
            "\nYour preceding attempt failed the output or citation checks. Generate one corrected JSON object"
            " matching every required field and type, without extra fields. Cite only current context IDs."
            " If current context is insufficient, abstain using the schema's insufficient-context field."
        )
        if public_sms:
            repair_messages[-1]["content"] += (
                " State a concrete detail from the examples in answer, such as an amount or requested action."
                " Put references only in cited_sources."
            )
        raw, stats = ollama.chat(repair_messages, schema=schema,
                                 timeout=max(0.001, deadline - time.perf_counter()), **model_options)
        attempts.append(stats)
        checked = inspect_output(raw, mode, strategy, retrieved_ids, use_retrieval, public_refs=public_refs)

    schema_ok = checked["schema_ok"]
    supported, unsupported = checked["supported"], checked["unsupported"]
    if schema_ok:
        # Retain the legacy structurally-valid response shape, but make a failed
        # citation check explicitly invalid. The frontend withholds these answers.
        response = checked["cleaned"]
        for key in ("answer", "explanation"):
            if isinstance(response.get(key), str):
                response[key] = drop_unsupported_mentions(response[key], unsupported, strip_public_refs=public_sms)
        if isinstance(response.get("reasoning_steps"), list):
            response["reasoning_steps"] = [drop_unsupported_mentions(step, unsupported, strip_public_refs=public_sms)
                                            for step in response["reasoning_steps"]]
    else:
        # Invalid output can repeat the submitted query or source text. Return no raw excerpt.
        response = {"error": "invalid_model_output"}
    response_valid = checked["response_valid"]
    result = {
        "mode": mode, "strategy": strategy, "use_retrieval": use_retrieval, "k": k,
        "llm_model": ollama.llm_model(), "embedding_model": ollama.embed_model(),
        "response": response,
        "json_valid": schema_ok,
        "first_pass_json_valid": first["schema_ok"],
        "first_pass_response_valid": first["response_valid"],
        "first_pass_unsupported_citations": first["unsupported"],
        "repair_attempted": repair_attempted,
        "final_json_valid": schema_ok,
        "response_valid": response_valid,
        "generation_status": ("repaired" if repair_attempted else "ok") if response_valid else "invalid",
        "cited_ids": supported,
        "grounded": checked["grounded"] if schema_ok else False,
        "unsupported_citations": unsupported,
        "labels": list(labels) if labels else None,
        "sources": [{key: item.get(key) for key in SOURCE_FIELDS} for item in sources],
        "latency_ms": {"retrieval": retrieval_ms, "llm": combine_stats(attempts, "llm_ms"),
                       "total": round((time.perf_counter() - started) * 1000)},
        "tokens": {"prompt": combine_stats(attempts, "prompt_tokens"),
                   "output": combine_stats(attempts, "output_tokens")},
    }
    if public_sms:
        result["answer_has_text"] = checked["answer_has_text"]
    if mode == "explain" and use_retrieval:
        result["retrieval_vote"] = retrieval_vote(sources)
    log(conn, result)
    return result


def log(conn, result):
    """Audit row without the question text (privacy rule: pasted text is not stored)."""
    conn.execute(
        """INSERT INTO rag_query_log
           (mode, strategy, use_retrieval, k, llm_model, source_ids, cited_ids, json_valid, grounded,
            retrieval_ms, llm_ms)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (result["mode"], result["strategy"], result["use_retrieval"], result["k"], result["llm_model"],
         [source["chunk_id"] for source in result["sources"]], result["cited_ids"], result["json_valid"],
         result["grounded"], result["latency_ms"]["retrieval"], result["latency_ms"]["llm"]),
    )
