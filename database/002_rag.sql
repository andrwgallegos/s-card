-- Sprint 3 generative AI layer: vector store for retrieval-augmented generation (RAG).
-- Requires the pgvector extension (docker image pgvector/pgvector:pg17) and 001_schema.sql.
-- Applied by the backend at startup and by `python -m app.rag.build_index`. Safe to re-run.
--
--   rag_embedding_model  one row per embedding model (name and tag), with its vector size
--   rag_chunk            retrievable text plus its source keys; no vectors
--   rag_embedding        one vector per (chunk, embedding model); stale when the chunk text changes
--   rag_source           view joining each chunk to its message, label and split
--   rag_index_run        one row per loader run, so repeated loads can be compared
--   rag_query_log        audit of Explorer requests (no question text)

CREATE EXTENSION IF NOT EXISTS vector;

-- The vector column is fixed at 768 dimensions (nomic-embed-text). A model with
-- another size needs a new embedding table, so the CHECK rejects it here.
CREATE TABLE IF NOT EXISTS rag_embedding_model (
    embedding_model text PRIMARY KEY,
    dimensions integer NOT NULL CHECK (dimensions = 768),
    registered_at timestamptz NOT NULL DEFAULT now()
);

-- One row per retrievable chunk. Two kinds of source:
--   public_message: a labeled public SMS; new preparation selects training records only.
--                   Legacy IDs msg:<first 12> are retained; prepared IDs are msg:<full id>#<chunk_index>
--   project_doc:    a section of a project document (id doc:<name>#<chunk_index>; model-card
--                   sections generated from the manifest use doc:manifest#<n>)
-- release_id is the model release (manifest model_id) whose data split the chunk was loaded under.
CREATE TABLE IF NOT EXISTS rag_chunk (
    chunk_id text PRIMARY KEY,
    source_type text NOT NULL CHECK (source_type IN ('public_message', 'project_doc')),
    message_id text REFERENCES public_message (message_id),
    doc_path text,
    chunk_index integer NOT NULL DEFAULT 0 CHECK (chunk_index >= 0),
    title text NOT NULL,
    content text NOT NULL CHECK (content <> ''),
    content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    release_id text NOT NULL REFERENCES model_registry (model_id),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((source_type = 'public_message') = (message_id IS NOT NULL)),
    CHECK ((source_type = 'project_doc') = (doc_path IS NOT NULL)),
    CONSTRAINT rag_chunk_message_identity_v2 CHECK (source_type <> 'public_message' OR
        (chunk_id = 'msg:' || left(message_id, 12) AND chunk_index = 0) OR
        chunk_id = 'msg:' || message_id || '#' || chunk_index),
    CHECK (source_type <> 'project_doc' OR chunk_id LIKE ('doc:%#' || chunk_index)),
    CONSTRAINT rag_chunk_message_ordinal_key UNIQUE (message_id, chunk_index),
    UNIQUE (doc_path, chunk_index)
);

-- content_sha256 records which chunk text the vector was computed from. A vector
-- whose hash differs from rag_chunk.content_sha256 is stale and is never retrieved.
CREATE TABLE IF NOT EXISTS rag_embedding (
    chunk_id text NOT NULL REFERENCES rag_chunk (chunk_id) ON DELETE CASCADE,
    embedding_model text NOT NULL REFERENCES rag_embedding_model (embedding_model),
    content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    embedding vector(768) NOT NULL,
    embedded_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (chunk_id, embedding_model)
);

-- Upgrade a Sprint 3 draft database, where rag_chunk held the vector itself.
-- Existing vectors are moved, not recomputed. The legacy draft had a single model release.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'rag_chunk' AND column_name = 'embedding'
    ) THEN
        INSERT INTO rag_embedding_model (embedding_model, dimensions)
        SELECT DISTINCT embedding_model, 768 FROM rag_chunk
        ON CONFLICT DO NOTHING;
        INSERT INTO rag_embedding (chunk_id, embedding_model, content_sha256, embedding, embedded_at)
        SELECT chunk_id, embedding_model, content_sha256, embedding, indexed_at FROM rag_chunk
        ON CONFLICT DO NOTHING;
        DROP INDEX IF EXISTS rag_chunk_embedding_hnsw;
        DROP INDEX IF EXISTS rag_chunk_source_idx;
        ALTER TABLE rag_chunk DROP COLUMN embedding, DROP COLUMN embedding_model;
        ALTER TABLE rag_chunk RENAME COLUMN indexed_at TO updated_at;
        ALTER TABLE rag_chunk
            ADD COLUMN chunk_index integer NOT NULL DEFAULT 0 CHECK (chunk_index >= 0),
            ADD COLUMN release_id text REFERENCES model_registry (model_id);
        UPDATE rag_chunk SET chunk_index = split_part(chunk_id, '#', 2)::integer
        WHERE source_type = 'project_doc';
        UPDATE rag_chunk SET release_id = (SELECT min(model_id) FROM model_registry);
        ALTER TABLE rag_chunk
            ALTER COLUMN release_id SET NOT NULL,
            ADD CHECK (content <> ''),
            ADD CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
            ADD CONSTRAINT rag_chunk_message_identity_v2 CHECK (source_type <> 'public_message' OR
        (chunk_id = 'msg:' || left(message_id, 12) AND chunk_index = 0) OR
        chunk_id = 'msg:' || message_id || '#' || chunk_index),
            ADD CHECK (source_type <> 'project_doc' OR chunk_id LIKE ('doc:%#' || chunk_index)),
            ADD CONSTRAINT rag_chunk_message_ordinal_key UNIQUE (message_id, chunk_index),
            ADD UNIQUE (doc_path, chunk_index);
    END IF;
END
$$;

-- Upgrade the teammate's one-message-one-chunk schema without discarding rows,
-- embeddings, release metadata or run history. Inspect column keys rather than
-- guessing names assigned by PostgreSQL to the old anonymous constraints.
DO $$
DECLARE
    old_constraint record;
    message_att smallint;
    chunk_att smallint;
BEGIN
    SELECT attnum INTO message_att FROM pg_attribute
    WHERE attrelid = 'rag_chunk'::regclass AND attname = 'message_id';
    SELECT attnum INTO chunk_att FROM pg_attribute
    WHERE attrelid = 'rag_chunk'::regclass AND attname = 'chunk_id';
    FOR old_constraint IN
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'rag_chunk'::regclass
          AND ((contype = 'u' AND conkey = ARRAY[message_att]::smallint[])
            OR (contype = 'c' AND conname <> 'rag_chunk_message_identity_v2'
                AND conkey @> ARRAY[message_att, chunk_att]::smallint[]))
    LOOP
        EXECUTE format('ALTER TABLE rag_chunk DROP CONSTRAINT %I', old_constraint.conname);
    END LOOP;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'rag_chunk'::regclass
                   AND conname = 'rag_chunk_message_identity_v2') THEN
        ALTER TABLE rag_chunk ADD CONSTRAINT rag_chunk_message_identity_v2
            CHECK (source_type <> 'public_message' OR
                (chunk_id = 'msg:' || left(message_id, 12) AND chunk_index = 0) OR
                chunk_id = 'msg:' || message_id || '#' || chunk_index);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'rag_chunk'::regclass
                   AND conname = 'rag_chunk_message_ordinal_key') THEN
        ALTER TABLE rag_chunk ADD CONSTRAINT rag_chunk_message_ordinal_key
            UNIQUE (message_id, chunk_index);
    END IF;
END
$$;

-- Approximate nearest-neighbour index for cosine distance (operator <=>).
CREATE INDEX IF NOT EXISTS rag_embedding_hnsw
    ON rag_embedding USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
CREATE INDEX IF NOT EXISTS rag_embedding_model_idx ON rag_embedding (embedding_model);
CREATE INDEX IF NOT EXISTS rag_chunk_filter_idx ON rag_chunk (release_id, source_type);

-- The test split is held out for evaluation, so it must never be retrievable.
-- Same pattern as reject_nontest_prediction in 001_schema.sql.
CREATE OR REPLACE FUNCTION reject_test_message_chunk()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.message_id IS NOT NULL AND EXISTS (
        SELECT 1
        FROM split_assignment
        WHERE message_id = NEW.message_id
          AND split = 'test'
    ) THEN
        RAISE EXCEPTION 'Test-split messages are held out and cannot be indexed for retrieval';
    END IF;
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS rag_chunk_no_test_split ON rag_chunk;
CREATE TRIGGER rag_chunk_no_test_split
    BEFORE INSERT OR UPDATE ON rag_chunk
    FOR EACH ROW
    EXECUTE FUNCTION reject_test_message_chunk();

-- Source metadata for every chunk. Message chunks gain label, split and source row;
-- document chunks keep their path and section index. Retrieval reads through this view.
CREATE OR REPLACE VIEW rag_source AS
SELECT c.chunk_id, c.source_type, c.title, c.content, c.content_sha256, c.release_id, c.updated_at,
       c.doc_path, c.chunk_index,
       c.message_id, m.source_row, m.label, s.split
FROM rag_chunk c
LEFT JOIN public_message m ON m.message_id = c.message_id
LEFT JOIN split_assignment s ON s.message_id = c.message_id;

-- One row per loader run. A repeat run over unchanged inputs writes 0 chunks and 0 vectors.
CREATE TABLE IF NOT EXISTS rag_index_run (
    run_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    embedding_model text NOT NULL REFERENCES rag_embedding_model (embedding_model),
    release_id text NOT NULL REFERENCES model_registry (model_id),
    message_limit integer CHECK (message_limit > 0),
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    status text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'complete', 'failed')),
    chunks_seen integer CHECK (chunks_seen >= 0),
    chunks_written integer CHECK (chunks_written >= 0),
    chunks_deleted integer CHECK (chunks_deleted >= 0),
    embeddings_written integer CHECK (embeddings_written >= 0),
    CHECK ((status = 'running') = (finished_at IS NULL))
);

-- Audit log of RAG requests: settings, sources and timing only.
-- The question text is NOT stored, matching the project's privacy rule for pasted messages.
CREATE TABLE IF NOT EXISTS rag_query_log (
    query_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    asked_at timestamptz NOT NULL DEFAULT now(),
    mode text NOT NULL,
    strategy text NOT NULL,
    use_retrieval boolean NOT NULL,
    k integer NOT NULL,
    llm_model text NOT NULL,
    source_ids text[] NOT NULL,
    cited_ids text[] NOT NULL,
    json_valid boolean NOT NULL,
    grounded boolean,
    retrieval_ms integer NOT NULL,
    llm_ms integer NOT NULL
);
