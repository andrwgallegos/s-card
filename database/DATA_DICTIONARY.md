# S-Card public research database

The running application uses `database/001_schema.sql` at the repository root.
The seven tables below describe that schema. The nested `database/database/`
and `database/backend/` folders preserve a teammate's earlier handoff; they are
reference material and are not the Docker runtime schema or importer.

| Table | Primary key | Stored fields and purpose |
| --- | --- | --- |
| `dataset_source` | `name` | Source URL, raw and cleaned row counts, and SHA-256 of the public source dataset. One source in this release. |
| `public_message` | `message_id` | Unique positive source row, `ham`/`spam` label, and public SMS body. Holds 5,159 deduplicated messages. |
| `split_assignment` | `message_id` | Foreign key to `public_message`; one `train`, `validation`, or `test` assignment per message. Holds 3,095 training, 1,032 validation, and 1,032 test assignments. |
| `model_registry` | `model_id` | Algorithm, export format version, intercept, artifact SHA-256, feature count, and random seed. Connects stored results to the browser model release. |
| `filter_profile` | `profile_id` | Foreign key to `model_registry`; display name, validation false-positive target, and frozen decision threshold. This release has `protect` and `catch`. |
| `evaluation_result` | `(model_id, profile_id, split)` | Foreign keys to model and profile; confusion counts (`tn`, `fp`, `fn`, `tp`) and accuracy, precision, recall, and false-positive rate for validation or test. Four rows in this release. |
| `test_prediction` | `(model_id, message_id)` | Foreign keys to model and public message; spam score between zero and one for each held-out test message. Holds 1,032 rows. |

`public_split_counts` is a view aggregating message counts by split and label.
Indexes support filtering by label and split. Check constraints reject invalid
labels, splits, negative confusion counts, and thresholds/scores outside [0, 1].
A trigger rejects predictions for messages outside the test partition.

Dataset content, split membership, model metadata, profile configuration, and
evaluation records are stored separately to avoid repeating those facts on
every message. The split view supports the demonstration without duplicating
the underlying records. The Sprint 3 vector index is described below. A star
schema, document database, and graph database are not implemented or required
by the current queries.

## Retrieval tables (Sprint 3, `database/002_rag.sql`)

| Table or view | Primary key | Stored fields and purpose |
| --- | --- | --- |
| `rag_embedding_model` | `embedding_model` | Embedding model name and tag, and its vector size. The CHECK allows 768 dimensions only, the size of the `rag_embedding.embedding` column. |
| `rag_chunk` | `chunk_id` | Retrievable text with its source keys: `message_id` (foreign key to `public_message`, unique) or `doc_path` + `chunk_index` (unique), title, text, text SHA-256, and `release_id` (foreign key to `model_registry`). Message ids are `msg:` + the first 12 characters of `message_id`; CHECKs keep ids and source keys consistent. A trigger rejects test-split messages. 4,127 messages and 24 document sections in this release. |
| `rag_embedding` | `(chunk_id, embedding_model)` | Foreign keys to `rag_chunk` (deleted with the chunk) and `rag_embedding_model`; a `vector(768)` and the SHA-256 of the text it was computed from. HNSW cosine index. One row per chunk per embedding model, so models can coexist. |
| `rag_source` (view) | — | Each chunk joined to its message's label, split and source row. Retrieval reads source metadata through it. |
| `rag_index_run` | `run_id` | One row per loader run: embedding model, release, optional message limit, status, and counts of chunks seen, written and deleted and vectors written. |
| `rag_query_log` | `query_id` | Audit row per Explorer request: mode, strategy, k, model, retrieved and cited ids, validity and timing. No question text. |

Search returns a chunk only when its vector was made by the requested
embedding model from the chunk's current text (`rag_embedding.content_sha256 =
rag_chunk.content_sha256`) and the chunk belongs to the current release. A
stale vector is skipped until the loader recomputes it. Results are distinct
by text hash, ordered by similarity and then `chunk_id`. A label filter keeps
only messages with that label.

`python -m app.rag.build_index` can be re-run at any time. It writes only
chunks whose title, text or release changed, deletes chunks whose source is
gone (vectors cascade), and embeds only chunks with a missing or stale vector.
A repeat run over unchanged inputs writes nothing. `--limit N` loads the first
N messages and does not delete the rest. Older Sprint 3 databases, where
`rag_chunk` held the vector, are migrated in place by `002_rag.sql` without
recomputing vectors.

## Import and persistence

`backend/app/bootstrap.py` checks the bundled CSV and model artifact digests,
creates the schema, and imports the baseline in one PostgreSQL transaction.
On restart it validates the retained source metadata, split/label totals,
registry, profiles, evaluations, prediction coverage, and recomputed test
confusion counts. Repeated startup preserves existing records. An incomplete
or incompatible baseline causes a clear startup error; it is not silently
deleted or overwritten.

PostgreSQL stores these tables in the Compose `postgres_data` named volume.
Private pasted messages, profile preferences, exact-message corrections, and
reversible quarantine stay in browser storage and have no database tables or
write API endpoints in this prototype.

## Demonstration queries

`database/demo_queries.sql` mirrors the four allowlisted queries in
`backend/app/queries.py`: split distribution, test metrics by profile,
public false-positive examples, and model provenance. The API accepts a
query name rather than arbitrary SQL. False-positive examples contain only
the bundled public research corpus.

The profile false-positive targets are selected on validation data. They are
not guarantees about the held-out test set or future customer messages.

