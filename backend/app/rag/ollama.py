"""Minimal Ollama client (standard library only).

Embeddings come from /api/embed and answers from /api/chat. Structured output
uses Ollama's `format` field with a JSON schema, so the model must return JSON
that matches the schema. Network failures become LLMUnavailable (HTTP 503),
with timeouts distinguished as LLMTimeout (HTTP 504), without a stack trace.
"""
import json
import os
import time
import urllib.error
import urllib.request


class LLMUnavailable(RuntimeError):
    pass


class LLMTimeout(LLMUnavailable):
    pass


def host():
    # OLLAMA_BASE_URL is set by docker-compose.yml; OLLAMA_HOST is accepted for local runs.
    return (os.getenv("OLLAMA_BASE_URL") or os.getenv("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")


def llm_model():
    return os.getenv("OLLAMA_MODEL") or os.getenv("LLM_MODEL") or "llama3.2:3b"


def embed_model():
    return os.getenv("EMBED_MODEL", "nomic-embed-text")


def _request(path, body=None, timeout=30):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(host() + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        # The model error body can echo the prompt. Keep it out of exceptions, responses, and logs.
        status = exc.code
        exc.read()
        hint = " Pull the model with `ollama pull`." if status == 404 else ""
        raise LLMUnavailable(f"Ollama returned HTTP {status} for {path}.{hint}") from None
    except TimeoutError:
        raise LLMTimeout("The model request timed out") from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise LLMTimeout("The model request timed out") from None
        raise LLMUnavailable(f"Ollama at {host()} is unreachable ({exc.__class__.__name__}).") from None
    except OSError as exc:
        raise LLMUnavailable(f"Ollama at {host()} is unreachable ({exc.__class__.__name__}).") from None


# nomic-embed-text was trained with task prefixes: questions and stored passages
# get different ones. Other embedding models are used without a prefix.
_NOMIC_PREFIX = {"query": "search_query: ", "document": "search_document: "}


def embed(texts, kind, batch_size=64, *, timeout=180):
    if kind not in _NOMIC_PREFIX:
        raise ValueError("kind must be 'query' or 'document'")
    prefix = _NOMIC_PREFIX[kind] if "nomic" in embed_model() else ""
    vectors = []
    for start in range(0, len(texts), batch_size):
        batch = [prefix + text for text in texts[start:start + batch_size]]
        vectors.extend(_request("/api/embed", {"model": embed_model(), "input": batch}, timeout=timeout)["embeddings"])
    return vectors


def chat(messages, schema=None, temperature=0.0, timeout=170, *, num_predict=700):
    """Return (text, stats). temperature 0 + fixed seed keeps answers repeatable for evaluation."""
    body = {"model": llm_model(), "messages": messages, "stream": False,
            # num_predict caps the answer length so a runaway generation cannot hang a request.
            "options": {"temperature": temperature, "seed": 42, "num_predict": num_predict}}
    if schema is not None:
        body["format"] = schema
    started = time.perf_counter()
    data = _request("/api/chat", body, timeout=timeout)
    return data["message"]["content"], {
        "llm_ms": round((time.perf_counter() - started) * 1000),
        "prompt_tokens": data.get("prompt_eval_count"),
        "output_tokens": data.get("eval_count"),
    }


def available_models():
    return sorted(model["name"] for model in _request("/api/tags", timeout=5).get("models", []))
