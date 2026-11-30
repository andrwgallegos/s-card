"""pgvector storage and top-k retrieval.

Chunks (text + source keys) live in rag_chunk; vectors live in rag_embedding,
one per (chunk, embedding model). Retrieval joins the two through the
rag_source view so every result carries its source metadata.
"""
import json
from functools import lru_cache

from ..bootstrap import project_root, sql_statements
from ..explorer_text import prepare_display_text

EMBEDDING_DIMENSIONS = 768
SOURCE_TYPES = ("public_message", "project_doc")
LABELS = ("ham", "spam")
# Candidates fetched from the HNSW index before duplicates are removed.
MIN_POOL, MAX_POOL, POOL_FACTOR = 40, 400, 4


def ensure_schema(conn):
    script = (project_root() / "database/002_rag.sql").read_text(encoding="utf-8")
    for statement in sql_statements(script):
        conn.execute(statement)


@lru_cache(maxsize=1)
def current_release():
    """Model release (manifest model_id) that the bundled data split belongs to."""
    manifest = json.loads((project_root() / "data/processed/manifest.json").read_text(encoding="utf-8"))
    return manifest["model_id"]


def vector_literal(vector):
    return "[" + ",".join(f"{value:.7g}" for value in vector) + "]"


def message_chunk_id(message_id):
    return "msg:" + message_id[:12]


def register_embedding_model(conn, embedding_model, dimensions=EMBEDDING_DIMENSIONS):
    if dimensions != EMBEDDING_DIMENSIONS:
        raise ValueError(f"{embedding_model} returns {dimensions}-dimension vectors; "
                         f"rag_embedding stores {EMBEDDING_DIMENSIONS}")
    conn.execute(
        """INSERT INTO rag_embedding_model (embedding_model, dimensions) VALUES (%s, %s)
           ON CONFLICT (embedding_model) DO NOTHING""",
        (embedding_model, dimensions),
    )


def pool_size(k):
    return max(MIN_POOL, min(MAX_POOL, k * POOL_FACTOR))


def check_filters(k, source_types, labels):
    if k < 1:
        raise ValueError("k must be at least 1")
    source_types = list(source_types)
    if not source_types or any(item not in SOURCE_TYPES for item in source_types):
        raise ValueError(f"source_types must be a non-empty subset of {SOURCE_TYPES}")
    if labels is not None:
        labels = list(labels)
        if not labels or any(item not in LABELS for item in labels):
            raise ValueError(f"labels must be None or a non-empty subset of {LABELS}")
    return source_types, labels


SEARCH_SQL = """
WITH candidates AS (
    -- Version filters: this embedding model, a vector computed from the current
    -- chunk text (not a stale one), and a chunk loaded for this release.
    SELECT e.chunk_id, e.embedding <=> %(vec)s::vector AS distance
    FROM rag_embedding e
    JOIN rag_chunk c ON c.chunk_id = e.chunk_id
    LEFT JOIN public_message m ON m.message_id = c.message_id
    LEFT JOIN split_assignment s ON s.message_id = c.message_id
    WHERE e.embedding_model = %(model)s
      AND e.content_sha256 = c.content_sha256
      AND c.release_id = %(release)s
      AND c.source_type = ANY(%(types)s)
      AND (c.source_type = 'project_doc' OR s.split = 'train')
      AND (%(labels)s::text[] IS NULL OR m.label = ANY(%(labels)s::text[]))
    ORDER BY e.embedding <=> %(vec)s::vector
    LIMIT %(pool)s
),
distinct_text AS (
    -- Identical passages (same text hash) count once: keep the closest one.
    SELECT DISTINCT ON (r.content_sha256)
           r.*, c.distance
    FROM candidates c
    JOIN rag_source r ON r.chunk_id = c.chunk_id
    ORDER BY r.content_sha256, c.distance, r.chunk_id
),
distinct_source AS (
    -- The Explorer displays each message once even when it has several chunks.
    -- Legacy clients retain distinct-by-text behavior unless they request this.
    SELECT DISTINCT ON (
        CASE WHEN %(distinct_messages)s AND message_id IS NOT NULL
             THEN message_id ELSE chunk_id END
    ) *
    FROM distinct_text
    ORDER BY CASE WHEN %(distinct_messages)s AND message_id IS NOT NULL
                  THEN message_id ELSE chunk_id END, distance, chunk_id
)
SELECT chunk_id, source_type, title, content, content_sha256, release_id, updated_at,
       doc_path, chunk_index, message_id, source_row, label, split,
       (1 - distance)::float8 AS similarity
FROM distinct_source
ORDER BY distance, chunk_id
LIMIT %(k)s
"""


def format_hit(row, embedding_model):
    is_message = row["source_type"] == "public_message"
    return {
        "chunk_id": row["chunk_id"],
        "source_type": row["source_type"],
        "title": row["title"],
        "content": prepare_display_text(row["content"])[0],
        "label": row["label"],
        "split": row["split"],
        "similarity": round(row["similarity"], 4),
        "message_id": row["message_id"] if is_message else None,
        "source_row": row["source_row"],
        "source_url": "https://archive.ics.uci.edu/dataset/228/sms+spam+collection" if is_message else None,
        "doc_path": row["doc_path"],
        "metadata": {
            # Message ids are shortened like /samples; the full id stays in the database.
            "message_id": row["message_id"][:12] if is_message else None,
            "source_row": row["source_row"],
            "doc_path": row["doc_path"],
            "chunk_index": row["chunk_index"],
            "release_id": row["release_id"],
            "embedding_model": embedding_model,
            "content_sha256": row["content_sha256"],
            "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None,
        },
    }


def search(conn, query_vector, k, source_types, embedding_model, labels=None, release_id=None,
           distinct_messages=False):
    """Top-k distinct chunks by cosine similarity (1 - cosine distance).

    labels keeps only message chunks with one of these labels (documents have no
    label, so they are excluded when a label filter is set). release_id defaults
    to the bundled release. Ties are broken by chunk_id so results are repeatable.

    hnsw.iterative_scan keeps scanning the HNSW graph when the filters remove
    candidates, and ef_search is raised to the candidate pool so the index can
    return enough rows for de-duplication. A result may still have fewer than k
    rows when fewer than k distinct passages match the filters.
    """
    source_types, labels = check_filters(k, source_types, labels)
    pool = pool_size(k)
    conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
    conn.execute("SELECT set_config('hnsw.ef_search', %s, true)", (str(pool),))
    rows = conn.execute(SEARCH_SQL, {
        "vec": vector_literal(query_vector), "model": embedding_model,
        "release": release_id or current_release(), "types": source_types,
        "labels": labels, "pool": pool, "k": k, "distinct_messages": distinct_messages,
    }).fetchall()
    return [format_hit(row, embedding_model) for row in rows]


def index_counts(conn):
    """Chunks per source type with fresh and stale vectors per embedding model."""
    return conn.execute(
        """SELECT c.source_type, c.release_id, e.embedding_model,
                  count(*)::integer AS chunks,
                  count(*) FILTER (WHERE e.content_sha256 = c.content_sha256)::integer AS fresh,
                  count(*) FILTER (WHERE e.content_sha256 <> c.content_sha256)::integer AS stale
           FROM rag_chunk c
           LEFT JOIN rag_embedding e ON e.chunk_id = c.chunk_id
           GROUP BY c.source_type, c.release_id, e.embedding_model
           ORDER BY c.source_type, c.release_id, e.embedding_model"""
    ).fetchall()
