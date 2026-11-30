from contextlib import asynccontextmanager
import logging
import os
import threading
from typing import Literal

from fastapi import FastAPI, HTTPException, Path as PathParam, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .bootstrap import bootstrap, project_root
from .bundled_sql import BundledSQL
from .db import connect
from .explorer_text import prepare_display_text
from .presenter import PresenterSessions, router as presenter_router
from .queries import QUERIES
from .rag import ollama, pipeline, public_explorer, store

logger = logging.getLogger("scard")


def initialize_postgres():
    try:
        bootstrap()
    except Exception as exc:
        logger.warning("PostgreSQL initialization unavailable (%s). Serving the bundled release.", type(exc).__name__)
        return False
    try:
        with connect() as conn:
            store.ensure_schema(conn)
    except Exception as exc:
        logger.warning("Vector schema unavailable (%s).", type(exc).__name__)
    return True


@asynccontextmanager
async def lifespan(app):
    app.state.presenter = PresenterSessions(os.getenv("SCARD_PRESENTER_PASSWORD"))
    try:
        capacity = int(os.getenv("SCARD_MAX_GENERATIONS", "1"))
        if not 1 <= capacity <= 64:
            raise ValueError
    except ValueError:
        raise RuntimeError("SCARD_MAX_GENERATIONS must be an integer from 1 to 64") from None
    app.state.generation_slots = threading.BoundedSemaphore(capacity)
    app.state.generation_capacity = capacity
    default_db = "postgres" if os.getenv("DATABASE_URL") or os.getenv("DB_PASSWORD") else "sqlite"
    backend = os.getenv("SCARD_PUBLIC_DB", default_db)
    if backend not in {"sqlite", "postgres"}:
        raise RuntimeError("SCARD_PUBLIC_DB must be sqlite or postgres")
    app.state.bundled = BundledSQL(project_root())
    app.state.postgres_enabled = backend == "postgres"
    stop = threading.Event()
    if app.state.postgres_enabled and os.getenv("BOOTSTRAP_DB", "true").lower() == "true":
        app.state.postgres_enabled = initialize_postgres()
        if not app.state.postgres_enabled:
            def retry_initialization():
                while not stop.wait(15):
                    if initialize_postgres():
                        app.state.postgres_enabled = True
                        break
            threading.Thread(target=retry_initialization, name="public-database-retry", daemon=True).start()
    try:
        yield
    finally:
        stop.set()
        app.state.bundled.close()


app = FastAPI(title="S-Card public research API", version="0.4.1", lifespan=lifespan,
              docs_url=None, redoc_url=None)
app.include_router(presenter_router)


@app.exception_handler(RequestValidationError)
async def reject_invalid_request(request: Request, exc: RequestValidationError):
    # The default body includes the submitted question. Log the route only.
    logger.warning("Rejected request: %s %s", request.method, request.url.path)
    return JSONResponse(status_code=422, content={"detail": "Invalid request."})


@app.get("/health")
def health():
    return {"status": "OK", "service": "scard-backend"}


def read_rows(sql, params=()):
    if app.state.postgres_enabled:
        try:
            with connect() as conn:
                conn.execute("SET TRANSACTION READ ONLY")
                conn.execute("SET LOCAL statement_timeout = '5000ms'")
                rows = conn.execute(sql.replace("?", "%s"), params).fetchall()
                return rows, "PostgreSQL"
        except Exception as exc:
            logger.warning("PostgreSQL read unavailable (%s). Serving the bundled release.", type(exc).__name__)
    return app.state.bundled.rows(sql, params), "SQLite (bundled release)"


@app.get("/ready")
def ready():
    rows, engine = read_rows("SELECT count(*) AS messages FROM public_message")
    n = rows[0]["messages"]
    if n == 0:
        raise HTTPException(503, "Public dataset has not been imported")
    return {"status": "OK", "database": "connected" if engine == "PostgreSQL" else "bundled-sqlite",
            "public_messages": n, "public_corpus": public_explorer.corpus_status()}


@app.get("/summary")
def summary():
    dataset, _ = read_rows("SELECT name,raw_rows,cleaned_rows FROM dataset_source")
    evaluation, engine = read_rows(QUERIES["metrics"]["sql"])
    return {"dataset": dataset, "evaluation": evaluation, "engine": engine}


@app.get("/demo/{name}")
def demo_query(name: str):
    if name not in QUERIES:
        raise HTTPException(404, "Unknown demonstration query")
    query = QUERIES[name]
    rows, engine = read_rows(query["sql"])
    return {"name": name, "purpose": query["purpose"], "sql": query["sql"], "rows": rows, "engine": engine}


@app.get("/samples")
def samples(label: str = Query("spam", pattern="^(ham|spam)$")):
    rows, _ = read_rows("""SELECT substr(m.message_id,1,12) AS message_id, m.body, m.label
        FROM public_message m JOIN split_assignment s USING(message_id)
        WHERE m.label=? AND s.split='train' ORDER BY m.message_id LIMIT 4""", (label,))
    return rows


@app.get("/explorer/messages/{message_id}")
def public_training_message(message_id: str = PathParam(pattern=r"^[0-9a-f]{64}$")):
    """Resolve a public training record for on-device Spark comparison."""
    rows, engine = read_rows(
        """SELECT m.message_id, m.source_row, m.label, m.body
           FROM public_message m JOIN split_assignment s USING (message_id)
           WHERE m.message_id=? AND s.split='train'""", (message_id,)
    )
    if not rows:
        raise HTTPException(404, "Public training message unavailable.")
    row = rows[0]
    text, _ = prepare_display_text(row["body"])
    return {"message_id": row["message_id"], "source_row": row["source_row"],
            "label": row["label"], "display_text": text, "split": "train", "database": engine}


# The historical /rag routes retain their multi-source defaults for existing clients.
class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=3, max_length=1000)
    mode: Literal["ask", "explain"] = "ask"
    strategy: Literal["zero_shot", "few_shot", "cot"] = "zero_shot"
    k: int = Field(5, ge=1, le=10)
    use_retrieval: bool = True
    summary_mode: Literal["extractive", "llm"] = "extractive"
    # Explicit public-only scope is used by the Example explorer interface.
    source: Literal["all", "public_message", "project_doc"] = "all"
    # Restricts the example messages in ask mode. Rejected in explain mode (it would rig the neighbour vote).
    label: Literal["any", "all", "ham", "spam"] = "any"

    @model_validator(mode="after")
    def label_only_for_ask(self):
        if self.label == "all":
            self.label = "any"
        if self.mode == "explain" and self.label != "any":
            raise ValueError("label filter is not allowed in explain mode")
        return self


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=1000)
    k: int = Field(5, ge=1, le=20)
    source: Literal["all", "public_message", "project_doc"] = "all"
    # A label filter returns labeled messages only; documents have no label.
    label: Literal["any", "all", "ham", "spam"] = "any"

    @model_validator(mode="after")
    def normalize_label_alias(self):
        if self.label == "all":
            self.label = "any"
        return self


def label_filter(label):
    return None if label == "any" else [label]


def explorer_unavailable(exc):
    # Class name only. Exception text from Ollama can repeat the prompt.
    logger.error("Explorer request failed: %s", exc.__class__.__name__)
    if isinstance(exc, ollama.LLMTimeout):
        return HTTPException(504, "The language model request timed out. The retrieved examples remain available.")
    if isinstance(exc, ollama.LLMUnavailable):
        detail = "The language model is unavailable. Check that Ollama is running and the model is pulled."
    elif getattr(exc, "sqlstate", None) in {"42P01", "42704"}:
        detail = "Explorer index is unavailable. Run: docker compose exec backend python -m app.rag.build_index"
    else:
        detail = "Explorer request failed. Check that the database and model service are running."
    return HTTPException(503, detail)


def explorer_status():
    status = {"public_corpus": public_explorer.corpus_status(),
              "preferred_public_retriever": os.getenv("SCARD_EXPLORER_RETRIEVER", "bundled"),"ollama_host": ollama.host(), "llm_model": ollama.llm_model(),
              "embedding_model": ollama.embed_model()}
    try:
        models = ollama.available_models()
        status["ollama"] = "reachable"
        status["models_missing"] = [name for name in (ollama.llm_model(), ollama.embed_model())
                                    if not any(model == name or model.startswith(name + ":") for model in models)]
    except ollama.LLMUnavailable as exc:
        status["ollama"] = "unreachable"
        status["reason"] = exc.__class__.__name__
    try:
        with connect() as conn:
            status["index"] = store.index_counts(conn)
    except Exception:
        status["index"] = "unavailable"
    return status


def explorer_search(body: SearchRequest):
    if body.source == "public_message":
        try:
            limit = public_explorer.scope_limit(body.query)
            rows, method = ([], "none") if limit else public_explorer.retrieve(
                body.query, body.k, label_filter(body.label))
            return {"query_chars": len(body.query), "k": body.k, "source": body.source, "label": body.label,
                    "retrieval_method": method, "embedding_model": ollama.embed_model() if method == "pgvector" else None,
                    "release_id": store.current_release(), "scope_limit": limit, "results": rows}
        except Exception as exc:
            raise explorer_unavailable(exc) from None
    types = ["public_message", "project_doc"] if body.source == "all" else [body.source]
    if body.label != "any":
        types = [item for item in types if item == "public_message"]
        if not types:
            raise HTTPException(422, "Documents have no label. Use source 'all' or 'public_message' with a label filter.")
    try:
        vector = ollama.embed([body.query], "query")[0]
        with connect() as conn:
            options = {"labels": label_filter(body.label)}
            if body.source == "public_message":
                options["distinct_messages"] = True
            rows = store.search(conn, vector, body.k, types, ollama.embed_model(), **options)
    except Exception as exc:
        raise explorer_unavailable(exc) from None
    return {"query_chars": len(body.query), "k": body.k, "source": body.source, "label": body.label,
            "embedding_model": ollama.embed_model(), "release_id": store.current_release(), "results": rows}


def explorer_ask(body: AskRequest):
    slots = getattr(app.state, "generation_slots", None)
    if slots is None:
        raise HTTPException(503, "The generation service is not initialized.")
    if body.mode == "ask" and body.source == "public_message":
        try:
            return public_explorer.answer(body.question, body.k, label_filter(body.label), body.strategy,
                                          body.use_retrieval, body.summary_mode, slots)
        except Exception as exc:
            raise explorer_unavailable(exc) from None
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "The generation service is busy. Try again shortly.", headers={"Retry-After": "1"})
    try:
        with connect() as conn:
            return pipeline.run(conn, body.question, body.mode, body.strategy, body.k, body.use_retrieval,
                                labels=label_filter(body.label), source=body.source)
    except Exception as exc:
        raise explorer_unavailable(exc) from None
    finally:
        slots.release()


@app.get("/explorer/status")
@app.get("/rag/status")
def explorer_status_route():
    return explorer_status()


class PublicSearchRequest(SearchRequest):
    source: Literal["all", "public_message", "project_doc"] = "public_message"


class PublicAskRequest(AskRequest):
    source: Literal["all", "public_message", "project_doc"] = "public_message"


@app.post("/explorer/search")
def explorer_search_route(body: PublicSearchRequest):
    return explorer_search(body)


@app.post("/rag/search")
def rag_search_route(body: SearchRequest):
    return explorer_search(body)


@app.post("/explorer/ask")
def explorer_ask_route(body: PublicAskRequest):
    return explorer_ask(body)


@app.post("/rag/ask")
def rag_ask_route(body: AskRequest):
    return explorer_ask(body)
