# Sprint 3 generative AI implementation and evidence

> Historical implementation notes from before the showcase revision. The [current walkthrough](../docs/DEMO_RUNBOOK.md) and [verification results](../evidence/showcase/) describe the revised interface and its behavior.

S-Card adds a Public SMS Example Explorer alongside its private browser classifier. A public research topic goes to FastAPI, which retrieves related public training examples and requests a cited description from an Ollama language model. The preparation and interface work links each chunk to its public source. The other team components supply storage/retrieval, embeddings/generation, deployment and evaluation.

This map separates implemented code, mocked integration checks, fixed-context model responses and live retrieval experiments. They establish different parts of the system.

## Architecture and technology

![S-Card architecture](architecture.png)

Private checks use the bundled TF-IDF/logistic-regression classifier; text, quarantine and corrections stay browser-local. Public Explorer requests go through Nginx 8680 to internal FastAPI 8000, PostgreSQL/pgvector and Ollama. Query embedding, retrieval, prompt augmentation, generation and source display are connected in code. The live team Mac run verified the app path and the 3,204-embedding index. See the [runtime record](../evidence/explorer/live/runtime_verification.json).

| Component | Technology in the repository | Role |
| --- | --- | --- |
| LLM | `OLLAMA_MODEL`, default `llama3.2:3b` | JSON answer; temperature 0, seed 42, 120 output tokens for public zero-shot and few-shot summaries. Record host/model digest. |
| Serving API | Ollama HTTP `/api/chat` | Internal service called by FastAPI. |
| Embeddings | `nomic-embed-text`, 768 dimensions | `/api/embed`; query/document task prefixes. |
| Vector store | PostgreSQL 17 with pgvector; configured image `0.8.7-pg17-bookworm` | `rag_embedding.embedding vector(768)` and cosine HNSW index. |
| Text and lineage | `rag_chunk`, `rag_source`, `rag_embedding_model`, `rag_index_run`, `rag_query_log` | Source keys, release/hash checks, freshness, load counts and audit metadata. |
| Orchestration | Direct Python and parameterized Psycopg SQL | Filters, source assembly, prompts, JSON validation and timings. |
| Interface | JavaScript and `frontend/explorer.mjs` | Public topic, label filter, three distinct cards, summary and citations. |
| Other | Docker Compose; separate Spark master/two workers | Spark has no verified cluster/job result here and is not in interactive RAG. |

The report draft's MiniLM/384-vector design, `message_chunk`/`message_embedding` tables and `/explorer/query` example are superseded by the actual Nomic/768-vector `rag_*` implementation and `/explorer/search` plus `/explorer/ask`. Retrieval uses HNSW candidates and deduplication, not the proposed exact scan.

## Requirement map

| Requirement | Implementation | Report evidence |
| --- | --- | --- |
| Previous assets | Frozen CSV and manifest; baseline PostgreSQL schema | 1.1: 5,159 cleaned messages, frozen 60/20/20 split, unchanged classifier. |
| Selected capability | Public example search and source-linked description | 1.2: users, scope, outputs and limitations. |
| AI architecture | `docs/architecture.*`, Compose | 2 and 7: offline corpus and online query paths, private-browser boundary. |
| Text preparation | `scripts/prepare_explorer_corpus.py`, `backend/app/explorer_text.py` | 3.1: training-only selection, masking, chunk spans, IDs and manifest. |
| Embeddings/vector storage | `ollama.py`, `build_index.py`, `002_rag.sql` | 3.2: Nomic model, 768 finite nonzero values, source/hash filters and observed index counts. |
| Top-k retriever | `store.search()`, `pipeline.retrieve()` | Training/label filters before ranking; public UI requests three distinct messages. Inspect live ranked results and relevance. |
| RAG and sources | `pipeline.run()`, `prompts.py` | Embed, retrieve, augment, generate, validate and attach trusted metadata. |
| Two prompt strategies | Zero-shot and few-shot, selectable in UI | Same questions, corpus, settings and model in comparisons. Legacy `cot` exists but is not required by this UI. |
| Query interface | `explorer.mjs`, `/explorer/search`, `/explorer/ask` | 3.5 and 4: cards, citations, empty/error and unavailable-model behavior. |
| Output/errors | Required-field/type and citation checks, one bounded repair, generation admission limit; controlled 422/429/503/504 | First-pass versus final validity, invalid input/output and recovery tests; cards survive generation failure. |
| Evaluation | `scripts/eval_explorer.py`, `evaluation/explorer_questions.json`, component tests, capture tool | 5: controlled zero-shot/few-shot and retrieval on/off, human relevance and support review, validity, latency and tokens. Older `eval_rag.py` remains a separate legacy experiment. |
| Operations/responsible AI | `DEPLOYMENT.md`, manifest, privacy separation | 6: refreshes, stale vectors, versions, hallucination and sensitive public text. |
| Contributions/reflection | Actual changes, run logs, captures and commit URLs | Each member records reviewed work; ownership is not inferred from an inherited package. |

## Prepared corpus checked offline

`data/processed/explorer/corpus_manifest.json` records 3,095 eligible training messages: 2,710 ham and 385 spam. All 2,064 validation/test records are excluded. The build produces 3,178 chunks; 67 messages need multiple chunks, and no training messages are excluded. It records 293 messages with contact masking: six email, 73 URL and 287 phone replacements. Replacement totals count matches, not distinct people or identifiers.

Preparation version `explorer-prep-v1` and corpus version `explorer-c71ff0b7de49c3d8` identify this build. The maximum is 200 conservative UTF-8-byte-based units, with a target overlap of 25 and special-token reserve. These are not measured Nomic tokenizer counts; the embedding stage must enforce its encoder's actual limit. Regenerate figures after settings change and record the manifest hash with the live index.

Original CSV and labels remain unchanged. Each prepared record has a masked text span, full message ID, original row, label, training split, source URL, ordinal, hashes and versions. IDs use `msg:<full message id>#<ordinal>`. The loader validates these fields against frozen sources before embedding/loading. The migration allows multiple chunks while upgrading legacy one-message IDs.

## Request and output contracts

The browser adds `/api`; FastAPI routes are `/explorer/*`. `/rag/*` aliases support older clients and evaluation.

Search:

```json
{"query":"Show public messages that offer prizes.","source":"public_message","label":"all","k":3}
```

Generation:

```json
{"question":"Show public messages that offer prizes.","mode":"ask","strategy":"few_shot","source":"public_message","label":"all","k":3,"use_retrieval":true}
```

`all` aliases no label filter; `ham`/`spam` restrict labeled messages. API defaults also support document questions. The UI explicitly selects public messages and limits topics to 500 characters; the shared API permits 1,000. It does not send checker text or read private browser stores.

An answer includes `response.answer`, `response.cited_sources`, `response.insufficient_context`, `sources`, `cited_ids`, `json_valid`, `response_valid`, `generation_status`, `grounded`, `unsupported_citations`, `latency_ms` and `tokens`. First-pass/final validity and `repair_attempted` expose the effect of the single bounded repair. Source metadata comes from retrieved records, including ID, row, label, split, similarity and URL. Search appears before generation. Generation retrieves again, so the UI uses its actual context for citations. Invalid JSON or unsupported/unmatched citations suppress the summary; model failure preserves earlier cards. Source content is plain text and SMS links are inert.

`grounded` is an automated citation-membership or abstention check. It does not establish whether a cited passage supports a statement. Human source-level review remains necessary.

## Evidence scope

| Evidence | Establishes | Does not establish |
| --- | --- | --- |
| Preparation manifest and rebuild checks | Training selection, reproducible masked spans, declared budgets, lineage and counts | Real embeddings, ranking, answers or deployment. |
| Schema/contract tests | Tested constraints, joins, upgrades and API shapes/errors | Production pgvector performance or running Docker images. |
| Mocked UI test/screenshots | Fixture behavior, citations, label requests, error states and private-input separation | Nomic search or real generated answers. |
| `evidence/explorer/api_examples.json` | Four recorded Qwen responses to Q07/Q09 using supplied passages, plus controlled failures | pgvector retrieval, a Llama comparison or full RAG evaluation. |
| `evidence/explorer/q07_q09_review.md` | Earlier prompt leakage and limits of citation-only checks | Current scores after changed prompts/corpus/schema. |
| `scripts/capture_explorer_demo.py` | Tool to record current API status and responses | Source-level quality review is separate from the capture. |
| `evidence/processing/local_run.json` | Local four-partition process-pool output equivalence | Spark, multi-machine processing, cluster fault tolerance or speedup. |

The fixed-passage live check used `qwen3:4b-instruct-2507-q8_0`; Compose defaults to `llama3.2:3b`. Retrieval was replaced with a supplied passage. Its four answers are model/prompt component evidence, not retrieval-relevance or Llama results. Earlier evaluation prose includes stale prompt-leakage results; do not quote its percentages as current scores.

## Live integration and evaluation

The team host built 3,178 public SMS chunks and 26 project document chunks in 328.4 seconds. The Q01 browser capture shows three ranked training records and two source links. The displayed summary has partial factual support. The fixture browser trace verifies private-input separation.

`scripts/eval_explorer.py` defines ten public-topic questions and four conditions. One repeat schedules 40 attempts; three repeats schedule 120, excluding warmup and possible repair calls. It retrieves one real context per question, freezes its ordered hash across applicable conditions, calls the shared pipeline internally, and saves metadata, attempts, relevance/review templates and summaries. This is a controlled component comparison, not an HTTP load test. `DEPLOYMENT.md` contains live-run and offline summarization commands.

The [eight-attempt pilot](../evidence/sprint3/20261107T092912Z-d8d623b1/summary.md) used Q01 and Q07 with one repeat per condition. It records source reviews, valid output rates, timing, tokens, unsupported prevalence estimates and partial prize summaries. The source judgments are assistant-assisted and provisional. A larger repeated study and a full-context comparison are future work.

`processing/partitioned_prepare.py` implements the separate local process-pool preparation check. Spark services and `processing/spark_prepare.py` need actual Spark execution and worker/task evidence. Neither is part of interactive RAG. Record final report, code, screenshots and commit links after review.
