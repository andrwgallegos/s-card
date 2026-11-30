"""Build (or refresh) the pgvector index used by the RAG layer.

    docker compose exec backend python -m app.rag.build_index

Indexes:
  * training public messages only, using an optional prepared chunk export
  * project documents, split into sections: README, data provenance, data dictionary,
    any Markdown file in knowledge/, and a model card generated from the frozen manifest

Loading is repeatable. Each run:
  1. upserts chunk text into rag_chunk (rows whose text, title and release are unchanged are not written),
  2. deletes chunks whose source is gone (messages are skipped for a --limit run, which sees part of the corpus),
  3. embeds only chunks with no vector for the current embedding model, or a stale one,
  4. records its counts in rag_index_run.
A second run over unchanged inputs writes 0 chunks and 0 vectors. An interrupted run can be
restarted: vectors are committed per batch and the next run embeds the rest.
"""
import argparse
from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import time

from ..bootstrap import project_root
from ..db import connect
from ..explorer_text import prepare_display_text
from . import ollama, store

DOC_FILES = ("README.md", "DATA_PROVENANCE.md", "database/DATA_DICTIONARY.md")
MAX_CHARS = 1200


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split_markdown(text):
    """Split on headings, then pack paragraphs into chunks of at most MAX_CHARS."""
    sections, title, body = [], "Overview", []
    for line in text.splitlines():
        heading = re.match(r"^#{1,3}\s+(.*)", line)
        if heading:
            if "".join(body).strip():
                sections.append((title, "\n".join(body).strip()))
            title, body = heading.group(1).strip(), []
        else:
            body.append(line)
    if "".join(body).strip():
        sections.append((title, "\n".join(body).strip()))
    chunks = []
    for title, section in sections:
        current = ""
        for paragraph in re.split(r"\n\s*\n", section):
            if current and len(current) + len(paragraph) > MAX_CHARS:
                chunks.append((title, current.strip()))
                current = ""
            current += paragraph + "\n\n"
        if current.strip():
            chunks.append((title, current.strip()))
    return chunks


def pct(value):
    return f"{value * 100:.1f}%"


def model_card(manifest, model):
    """Readable facts generated from the frozen manifest, so numbers in answers match the database."""
    m = manifest
    cards = [
        ("Dataset and cleaning counts",
         f"S-Card uses the {m['dataset']} ({m['source_url']}). The raw download has {m['raw_rows']:,} labeled rows. "
         f"Normalized deduplication removed {m['duplicate_rows']:,} duplicate rows, leaving {m['clean_rows']:,} unique "
         f"messages: {m['label_counts']['ham']:,} ham (legitimate) and {m['label_counts']['spam']:,} spam. "
         f"Spam is {pct(m['label_counts']['spam'] / m['clean_rows'])} of the cleaned data."),
        ("Train, validation and test split",
         f"The {m['clean_rows']:,} messages are split with seed {m['seed']}, stratified by class: "
         f"{m['split_counts']['train']:,} train, {m['split_counts']['validation']:,} validation and "
         f"{m['split_counts']['test']:,} test. Training alone fits the vocabulary and model; validation alone sets "
         f"the two thresholds; the test split is held out for final evaluation and is not in the RAG index."),
        ("Model card",
         f"Model {m['model_id']} is {model['algorithm']} with {m['features']:,} vocabulary features, trained with "
         f"Python {m['python']} and scikit-learn {m['sklearn']}. It runs in the browser from model.json "
         f"({m['model_bytes']:,} bytes). Scope: {model['scope']} Evaluation scope: {m['evaluation_scope']}"),
    ]
    for profile in m["profiles"]:
        lines = [f"Filter profile '{profile['name']}' (id {profile['profile_id']}) targets a false-positive rate "
                 f"of at most {pct(profile['fpr_limit'])} and uses decision threshold {profile['threshold']:.4f}."]
        for split in ("validation", "test"):
            r = profile[split]
            lines.append(f"On the {split} split: accuracy {pct(r['accuracy'])}, precision {pct(r['precision'])}, "
                         f"recall {pct(r['recall'])}, false-positive rate {pct(r['false_positive_rate'])} "
                         f"(TP {r['tp']}, FP {r['fp']}, TN {r['tn']}, FN {r['fn']}).")
        cards.append((f"Filter profile: {profile['name']}", " ".join(lines)))
    return cards


def document_chunks(root):
    chunks = []
    paths = [root / name for name in DOC_FILES] + sorted((root / "knowledge").glob("*.md"))
    for path in paths:
        if not path.is_file():
            print(f"  skipped missing document {path.relative_to(root)}")
            continue
        rel = path.relative_to(root).as_posix()
        for index, (title, text) in enumerate(split_markdown(path.read_text(encoding="utf-8"))):
            chunks.append({"chunk_id": f"doc:{rel}#{index}", "source_type": "project_doc", "doc_path": rel,
                           "chunk_index": index, "title": title, "content": text})
    manifest = json.loads((root / "data/processed/manifest.json").read_text(encoding="utf-8"))
    model = json.loads((root / "frontend/public/model.json").read_text(encoding="utf-8"))
    for index, (title, text) in enumerate(model_card(manifest, model)):
        chunks.append({"chunk_id": f"doc:manifest#{index}", "source_type": "project_doc",
                       "doc_path": "data/processed/manifest.json", "chunk_index": index,
                       "title": title, "content": text})
    return chunks


def message_chunks(conn, limit=None):
    rows = conn.execute(
        """SELECT m.message_id, m.body, m.label, s.split
           FROM public_message m JOIN split_assignment s USING (message_id)
           WHERE s.split = 'train'
           ORDER BY m.message_id"""
        + (" LIMIT %s" if limit else ""), (limit,) if limit else None,
    ).fetchall()
    return [{"chunk_id": store.message_chunk_id(row["message_id"]), "source_type": "public_message",
             "message_id": row["message_id"], "chunk_index": 0,
             "title": f"Public {row['label']} message ({row['split']} split)",
             "content": prepare_display_text(row["body"])[0]}
            for row in rows]



def prepared_message_chunks(path, root=None):
    """Validate a complete prepared export before any embedding or database write.

    Paths refer to a corpus directory or its prepared_chunks.jsonl. Hashes are
    integrity checks, not signatures. Content must also match a span of the
    contact-masked canonical training record; changing a hash cannot bypass that.
    """
    root = Path(root) if root is not None else project_root()
    directory = Path(path)
    if directory.is_file():
        if directory.name != "prepared_chunks.jsonl":
            raise ValueError("Use the prepared corpus directory or prepared_chunks.jsonl")
        directory = directory.parent
    manifest = json.loads((directory / "corpus_manifest.json").read_text(encoding="utf-8"))
    source_path = root / "data/processed/public_messages.csv"
    source_manifest_path = root / "data/processed/manifest.json"
    source_manifest = json.loads(source_manifest_path.read_text(encoding="utf-8"))
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    if not digest == manifest["source_csv_sha256"] == source_manifest["processed_sha256"]:
        raise ValueError("Prepared corpus source CSV hash does not match the frozen source")
    if hashlib.sha256(source_manifest_path.read_bytes()).hexdigest() != manifest["source_manifest_sha256"]:
        raise ValueError("Prepared corpus source manifest hash does not match")
    settings = manifest["settings"]
    if settings["split_policy"] != "train_only" or settings["input_sha256"] != digest:
        raise ValueError("Prepared corpus must use the frozen training split")
    if not 32 <= settings["max_input_units"] <= 200:
        raise ValueError("Prepared corpus input budget must be between 32 and 200")
    expected_version = "explorer-" + hashlib.sha256(
        (json.dumps(settings, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    ).hexdigest()[:16]
    if manifest["corpus_version"] != expected_version:
        raise ValueError("Prepared corpus version does not match its settings")
    payload = (directory / "prepared_chunks.jsonl").read_bytes()
    if hashlib.sha256(payload).hexdigest() != manifest["prepared_chunks_sha256"]:
        raise ValueError("Prepared chunk file hash does not match its manifest")
    with source_path.open(encoding="utf-8", newline="") as handle:
        all_rows = list(csv.DictReader(handle))
    source_rows = {row["message_id"]: row for row in all_rows if row["split"] == "train"}
    if len(all_rows) != source_manifest["clean_rows"] or len(source_rows) != source_manifest["split_counts"]["train"]:
        raise ValueError("Frozen source counts are inconsistent")
    chunks = [json.loads(line) for line in payload.decode("utf-8").splitlines() if line.strip()]
    counts = manifest["counts"]
    if counts["chunks"] != len(chunks) or counts["eligible_messages"] != len(source_rows):
        raise ValueError("Prepared corpus counts are inconsistent")
    if counts["source_records"] != len(all_rows) or counts["held_out_messages_excluded"] != len(all_rows) - len(source_rows):
        raise ValueError("Prepared corpus source or held-out counts are inconsistent")
    if counts["eligible_labels"] != dict(Counter(row["label"] for row in source_rows.values())):
        raise ValueError("Prepared corpus label totals are inconsistent")
    ids, seen_messages, ordinals, spans = set(), set(), {}, {}
    for chunk in chunks:
        message_id = chunk["message_id"]
        if message_id not in source_rows:
            raise ValueError("Prepared corpus contains a held-out or unknown message")
        original = source_rows[message_id]
        if (chunk["split"] != "train" or chunk["source_type"] != "public_message"
                or chunk["label"] != original["label"] or chunk["source_row"] != int(original["source_row"])
                or chunk["source_url"] != source_manifest["source_url"]
                or chunk["dataset"] != source_manifest["dataset"]
                or chunk["title"] != f"Public {original['label']} message (train split)"):
            raise ValueError("Prepared chunk source metadata does not match the frozen record")
        number = chunk["chunk_no"]
        if type(number) is not int or number < 0 or chunk["chunk_id"] != f"msg:{message_id}#{number}":
            raise ValueError("Prepared chunk ID does not match its message and ordinal")
        if chunk["chunk_id"] in ids:
            raise ValueError("Prepared corpus contains duplicate chunk IDs")
        ids.add(chunk["chunk_id"])
        seen_messages.add(message_id)
        ordinals.setdefault(message_id, []).append(number)
        if chunk["corpus_version"] != expected_version or chunk["preparation_version"] != settings["preparation_version"]:
            raise ValueError("Prepared chunk version does not match the manifest")
        content = chunk["content"]
        prepared = prepare_display_text(original["text"])[0]
        start, end = chunk["display_start"], chunk["display_end"]
        if (type(start) is not int or type(end) is not int or not 0 <= start < end <= len(prepared)
                or prepared[start:end] != content or not content.strip()
                or chunk["display_text"] != content or chunk["index_text"] != content):
            raise ValueError("Prepared chunk text is not a span of the masked source record")
        spans.setdefault(message_id, []).append((number, start, end))
        if chunk["content_sha256"] != sha(content) or chunk["original_content_sha256"] != sha(original["text"]):
            raise ValueError("Prepared chunk content hash does not match")
        units = chunk["budget_units"]
        if type(units) is not int or not 0 < units <= settings["max_input_units"]:
            raise ValueError("Prepared chunk exceeds its declared input budget")
        if settings["tokenization"]["mode"] == "utf8_bytes_with_special_reserve" and units != len(content.encode("utf-8")) + 2:
            raise ValueError("Prepared chunk byte budget is incorrect")
    if any(sorted(numbers) != list(range(len(numbers))) for numbers in ordinals.values()):
        raise ValueError("Prepared chunk ordinals must be contiguous")
    for message_id, positions in spans.items():
        text = prepare_display_text(source_rows[message_id]["text"])[0]
        covered = 0
        for _number, start, end in sorted(positions):
            if end <= covered or text[covered:start].strip():
                raise ValueError("Prepared chunks do not cover their complete masked source")
            covered = end
        if text[covered:].strip():
            raise ValueError("Prepared chunks omit the end of a masked source")
    excluded = json.loads((directory / "excluded_records.json").read_text(encoding="utf-8"))
    excluded_ids = set()
    for item in excluded:
        key = item["message_id"]
        if key not in source_rows or key in excluded_ids or item["reason"] != "empty_after_preparation":
            raise ValueError("Prepared corpus exclusions are invalid")
        if prepare_display_text(source_rows[key]["text"])[0]:
            raise ValueError("A nonempty training record was excluded")
        excluded_ids.add(key)
    if (seen_messages & excluded_ids or seen_messages | excluded_ids != set(source_rows)
            or counts["excluded_messages"] != len(excluded_ids)
            or counts["prepared_messages"] != len(seen_messages)):
        raise ValueError("Prepared corpus omits training records or has incorrect exclusion totals")
    for chunk in chunks:
        chunk["chunk_index"] = chunk["chunk_no"]
    return chunks

def check_chunks(chunks):
    """Chunk ids are derived from source keys; a collision would merge two sources."""
    seen = {}
    for chunk in chunks:
        key = chunk.get("message_id") or (chunk["doc_path"], chunk["chunk_index"])
        if seen.setdefault(chunk["chunk_id"], key) != key:
            raise RuntimeError(f"Chunk id {chunk['chunk_id']} would be shared by two sources")
        if not chunk["content"].strip():
            raise RuntimeError(f"Refusing to index empty chunk {chunk['chunk_id']}")


def load_chunks(conn, chunks, release_id):
    """Upsert chunk text. Returns the number of rows inserted or changed; unchanged rows are not written."""
    check_chunks(chunks)
    written = 0
    with conn.cursor() as cur:
        for chunk in chunks:
            cur.execute(
                """INSERT INTO rag_chunk (chunk_id, source_type, message_id, doc_path, chunk_index, title,
                                          content, content_sha256, release_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (chunk_id) DO UPDATE SET
                       title = EXCLUDED.title, content = EXCLUDED.content,
                       content_sha256 = EXCLUDED.content_sha256, release_id = EXCLUDED.release_id,
                       updated_at = now()
                   WHERE (rag_chunk.title, rag_chunk.content_sha256, rag_chunk.release_id)
                         IS DISTINCT FROM (EXCLUDED.title, EXCLUDED.content_sha256, EXCLUDED.release_id)""",
                (chunk["chunk_id"], chunk["source_type"], chunk.get("message_id"), chunk.get("doc_path"),
                 chunk["chunk_index"], chunk["title"], chunk["content"], sha(chunk["content"]), release_id),
            )
            written += cur.rowcount
    return written


def prune_chunks(conn, source_type, keep_ids):
    """Delete chunks of one source type that the current inputs no longer produce. Vectors cascade."""
    return conn.execute(
        "DELETE FROM rag_chunk WHERE source_type = %s AND NOT (chunk_id = ANY(%s))",
        (source_type, list(keep_ids)),
    ).rowcount


def pending_embeddings(conn, embedding_model):
    """Chunks with no vector for this model, or a vector computed from older text."""
    return conn.execute(
        """SELECT c.chunk_id, c.content, c.content_sha256
           FROM rag_chunk c
           LEFT JOIN rag_embedding e ON e.chunk_id = c.chunk_id AND e.embedding_model = %s
           WHERE e.chunk_id IS NULL OR e.content_sha256 <> c.content_sha256
           ORDER BY c.chunk_id""",
        (embedding_model,),
    ).fetchall()


def embed_chunks(conn, todo, embedding_model, batch_size=256):
    """Embed and store vectors, committing each batch so an interrupted run keeps its progress."""
    for start in range(0, len(todo), batch_size):
        batch = todo[start:start + batch_size]
        vectors = ollama.embed([row["content"] for row in batch], "document")
        validate_vectors(vectors, len(batch))
        with conn.cursor() as cur:
            for row, vector in zip(batch, vectors):
                cur.execute(
                    """INSERT INTO rag_embedding (chunk_id, embedding_model, content_sha256, embedding)
                       VALUES (%s, %s, %s, %s::vector)
                       ON CONFLICT (chunk_id, embedding_model) DO UPDATE SET
                           content_sha256 = EXCLUDED.content_sha256, embedding = EXCLUDED.embedding,
                           embedded_at = now()""",
                    (row["chunk_id"], embedding_model, row["content_sha256"], store.vector_literal(vector)),
                )
        conn.commit()
        print(f"  embedded {start + len(batch)}/{len(todo)}", flush=True)
    return len(todo)


def start_run(conn, embedding_model, release_id, limit):
    run_id = conn.execute(
        """INSERT INTO rag_index_run (embedding_model, release_id, message_limit)
           VALUES (%s, %s, %s) RETURNING run_id""",
        (embedding_model, release_id, limit),
    ).fetchone()["run_id"]
    conn.commit()
    return run_id


def finish_run(conn, run_id, status, counts=None):
    counts = counts or {}
    conn.execute(
        """UPDATE rag_index_run SET status = %s, finished_at = now(), chunks_seen = %s,
               chunks_written = %s, chunks_deleted = %s, embeddings_written = %s
           WHERE run_id = %s""",
        (status, counts.get("chunks_seen"), counts.get("chunks_written"), counts.get("chunks_deleted"),
         counts.get("embeddings_written"), run_id),
    )
    conn.commit()


def validate_vectors(vectors, expected_count):
    """Reject a malformed complete batch before inserting any vector in that batch."""
    if not isinstance(vectors, list) or len(vectors) != expected_count:
        raise RuntimeError("Embedding service returned a different number of vectors")
    for vector in vectors:
        if not isinstance(vector, list) or len(vector) != store.EMBEDDING_DIMENSIONS:
            raise RuntimeError(f"rag_embedding requires {store.EMBEDDING_DIMENSIONS}-dimension vectors")
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in vector):
            raise RuntimeError("Embedding vectors must contain finite numeric values")
        if not any(value != 0 for value in vector):
            raise RuntimeError("Embedding vectors must not be zero vectors")


def validate_prepared_database(conn, messages, root=None):
    """Do not load canonical exports into a different or damaged database."""
    actual = {row["message_id"]: row for row in conn.execute(
        "SELECT m.message_id, m.source_row, m.label, m.body, s.split "
        "FROM public_message m JOIN split_assignment s USING(message_id) WHERE s.split = 'train'"
    ).fetchall()}
    root = Path(root) if root is not None else project_root()
    with (root / "data/processed/public_messages.csv").open(encoding="utf-8", newline="") as handle:
        canonical = {row["message_id"]: row for row in csv.DictReader(handle) if row["split"] == "train"}
    if set(actual) != set(canonical):
        raise ValueError("Database training records do not match the complete canonical training source")
    for key, source in canonical.items():
        row = actual[key]
        if (row["source_row"] != int(source["source_row"]) or row["label"] != source["label"]
                or sha(row["body"]) != sha(source["text"])):
            raise ValueError("Database training records do not match the complete canonical training source")
    for chunk in messages:
        row = actual.get(chunk["message_id"])
        if (row is None or row["source_row"] != chunk["source_row"] or row["label"] != chunk["label"]
                or sha(row["body"]) != chunk["original_content_sha256"]):
            raise ValueError("Database training records do not match the prepared corpus")


def build(conn, root, embedding_model, release_id, limit=None, prepared_corpus=None):
    """Load chunks, prune removed sources, embed pending chunks. Returns the run counts."""
    if prepared_corpus is not None and limit is not None:
        raise ValueError("--prepared-corpus requires a complete refresh; do not combine it with --limit")
    docs = document_chunks(root)
    messages = prepared_message_chunks(prepared_corpus, root) if prepared_corpus is not None else message_chunks(conn, limit)
    if prepared_corpus is not None:
        validate_prepared_database(conn, messages, root)
    counts = {"chunks_seen": len(docs) + len(messages)}
    # Remove legacy single-message ids before loading full-id chunked replacements.
    # This stays in the same text-stage transaction as load_chunks. Prepared
    # exports require a complete refresh; legacy --limit runs do not use this.
    replaced = 0
    if prepared_corpus is not None and messages:
        replaced = conn.execute(
            "DELETE FROM rag_chunk WHERE source_type = 'public_message' "
            "AND message_id = ANY(%s) AND NOT (chunk_id = ANY(%s))",
            (list({chunk["message_id"] for chunk in messages}), [chunk["chunk_id"] for chunk in messages]),
        ).rowcount
    counts["chunks_written"] = load_chunks(conn, docs + messages, release_id)
    counts["chunks_deleted"] = replaced + prune_chunks(conn, "project_doc", [chunk["chunk_id"] for chunk in docs])
    if not limit:
        counts["chunks_deleted"] += prune_chunks(conn, "public_message", [chunk["chunk_id"] for chunk in messages])
    conn.commit()
    print(f"  chunks: {counts['chunks_seen']} seen, {counts['chunks_written']} written, "
          f"{counts['chunks_deleted']} deleted", flush=True)
    counts["embeddings_written"] = embed_chunks(conn, pending_embeddings(conn, embedding_model), embedding_model)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, help="index only the first N messages (quick smoke test)")
    parser.add_argument("--prepared-corpus", type=Path,
                        help="Complete corpus directory or prepared_chunks.jsonl; cannot be combined with --limit")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.prepared_corpus is not None and args.limit is not None:
        parser.error("--prepared-corpus requires a complete refresh; do not combine it with --limit")
    model = ollama.embed_model()
    release_id = store.current_release()
    print(f"Embedding model {model} via {ollama.host()}, release {release_id}")
    started = time.perf_counter()
    with connect() as conn:
        store.ensure_schema(conn)
        store.register_embedding_model(conn, model)
        conn.commit()
        run_id = start_run(conn, model, release_id, args.limit)
        try:
            counts = build(conn, project_root(), model, release_id, args.limit, args.prepared_corpus)
        except BaseException:
            conn.rollback()
            finish_run(conn, run_id, "failed")
            raise
        finish_run(conn, run_id, "complete", counts)
        index = store.index_counts(conn)
    print(f"Done in {time.perf_counter() - started:.1f}s (run {run_id}): {counts}. Index now: {index}")


if __name__ == "__main__":
    main()
