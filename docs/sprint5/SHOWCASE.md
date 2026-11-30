# S-CARD | Sprint 5 showcase

Group 7 · UNC Charlotte · Databases and Cloud for AI · November 2026

[Editable poster](Team7_Poster.pptx) · [Print PDF](Team7_Poster.pdf) · [Sprint 5 report](Team7_Sprint5_Report.docx) · [25-second screen recording](../../evidence/sprint5/ringtone-demo.mp4) · [Full-size source comparison](../../evidence/sprint5/source-comparison.png)

## User scenario

A student wants to know why a message about a free offer might be flagged. They can check their own wording privately. To see what the model does with a real offer, they can switch to the separate public Explorer. It accepts a topic and retrieves historical examples. In Sprint 5, the reader can move directly from an exact quotation to a Spark prediction on the same public record.

The same application runs with Docker Compose or Python 3.12. The default website serves the public Explorer at `/#explorer` and reports backend readiness at `/api/ready`. [Startup commands](../../README.md) · [Deployment and recovery](../../DEPLOYMENT.md)

## Architecture and service contracts

The 2011 UCI file contains 5,574 labeled SMS rows. Normalization removes 415 duplicates before the fixed split. Of the 5,159 unique messages, 3,095 go to training and 1,032 each to validation and test. The public index contains 3,178 training excerpts because a message can have multiple chunks. Full records and excerpts have distinct identifiers. The release includes file digests and the original attribution. [Data manifest](../../data/processed/manifest.json) · [Data sources and external sample](../../DATA_PROVENANCE.md)

### How the public data moves

![Data-flow architecture showing the public release stores and the computations that transform the data](architecture.svg)

The default deployment keeps three kinds of state. The frozen release files persist across restarts. FastAPI imports the public message CSV into read-only SQLite tables in memory. It also builds a separate in-memory BM25 index from the prepared training excerpts in JSONL. The Spark model ships as a static JSON file containing fitted weights and a threshold. The browser caches the export after its first successful load. [SQLite importer](../../backend/app/bundled_sql.py) · [Search index](../../backend/app/rag/public_explorer.py) · [Browser scorer](../../frontend/spark-scorer.mjs)

### One public source from search to prediction

![Sequence of labeled requests and responses for the public ringtone example](sequence.svg)

In the recorded run, the user chose **Ringtone offers** and searched. An HTTP POST sent the public topic and `k=3` in JSON. BM25 ranked the masked excerpts, and the API returned three source records plus their linked quotations. Opening the first citation matched its chunk ID in the browser and focused row 2549.

**Compare with Spark** sent the parent message ID in an HTTP GET. On first use the browser also requested the Spark export in parallel. FastAPI joined the message and split tables by ID, selected the training row and masked contact details in its full message body. The JSON response carried the masked text, corpus label and source identity. The browser checked those fields against the citation, scored the text and displayed the corpus label **Spam** alongside the Spark decision **Spam** (raw score 0.859 at a 0.5 cutoff). [Request handler](../../backend/app/main.py) · [Browser actions](../../frontend/explorer.mjs) · [Recorded example](../../evidence/sprint5/browser-run.json)

Spark trains offline on word and character-trigram TF-IDF plus eight structural features. Training and tuning are outside the request path. The release carries the fitted export to the browser. The basic deployment uses FastAPI, an in-memory keyword index and a read-only SQLite release. Nginx serves the containerized UI. A separate overlay enables PostgreSQL/pgvector, nomic-embed-text query embeddings and Llama 3.2 3B excerpt selection. The server reconstructs quoted text from stored sources. The UI identifies the retrieval and summary method in use. [Spark run](../../evidence/sprint4/showcase-local-v2/summary.md) · [Earlier neural run](../../evidence/showcase/neural_validation.json)

| Interface | What crosses it | Result or failure behavior |
| --- | --- | --- |
| `POST /api/explorer/ask` | Public topic, label filter, summary mode and requested source count | Up to three eligible sources and their linked quotations. An unsupported prevalence question yields insufficient evidence. |
| `GET /api/explorer/messages/{message_id}` | A 64-character lowercase hex ID from a public search result | Returns ID, historical row number, corpus label, split, masked full text and SQL engine. Malformed ID gives 422. Unknown, validation and test IDs give 404. |
| `GET /public/spark-model.json` | The fitted model export | The browser loads it once, checks its format and scores the full masked row. A failed load or lookup leaves the source available and enables retry. |
| `GET /api/ready` | Health request | Identifies the active SQL engine, public message count and index readiness. |

## What ran on November 21

The local deployment used the real frontend, FastAPI routes, SQLite release, bundled keyword index and fitted Spark export. Headless Chromium 153.0.8010.0 ran on Linux x86-64, AMD EPYC 9V74, with Node 24.22.3 and Python 3.12.14. One browser used the site at a time. The recorded session checked the ordinary UI controls and saw zero uncaught browser errors. [Raw browser results and timings](../../evidence/sprint5/browser-run.json)

| Browser case | Observed outcome |
| --- | --- |
| Private sample promising a free cash prize | The checker displayed **Likely spam** with three visible reasons. The sample string did not appear in the monitored requests. |
| Ringtone offer, citation and Spark comparison | Three public sources appeared. The first quotation exactly matched its excerpt. Its citation opened row 2549, and SQL returned the same ID. Corpus label and Spark decision both read **Spam**. The full masked row scored 0.859 at cutoff 0.5. |
| “What percentage of all modern SMS scams use prizes?” | The Explorer returned **Insufficient evidence** with zero citations. |
| Digits only, “645” | The Spark interface showed **Review**. The underlying classifier had scored it spam at 0.929. |
| PREMIER customer service notice | The Spark interface showed **Review**. Its underlying classifier had scored it legitimate at 0.064. |
| Temporary failure during the source lookup | The test injected HTTP 503 for that route. The quote stayed visible, the user saw a retry message and the second attempt completed after the route recovered. |

The first browser search-to-comparison took 142.2 ms. Twenty further completed workflows in the same session had a **132.0 ms median and 146.9 ms p95**. Timing starts with the search action and ends when the comparison details become available. It includes the search, following the citation, SQL lookup, browser inference, rendering and automation waits. The median from search action to first visible citation was 45.6 ms. These are loopback results for a warm single-user session. Human reading time, a remote network, concurrent visitors and optional LLM generation were outside this measurement.

A second test repeated three topics ten times per condition with the real bundled ranker in one Python process. At 10× volume it used repeated release content with distinct test identifiers. This exercises index size and scoring work. The repeated messages add no new evidence about relevance or accuracy. [Benchmark and all three topics](../../evidence/sprint5/retrieval-scale.json)

| In-memory retrieval condition | Indexed excerpts | Index build | Warm search median | Warm search p95 |
| --- | ---: | ---: | ---: | ---: |
| Frozen release | 3,178 | 36.07 ms | 0.041 ms | 0.066 ms |
| Tenfold fixture | 31,780 | 447.92 ms | 0.530 ms | 2.496 ms |

Index construction and ranking both slowed at the larger volume. The bundled ranker was a small part of the local browser workflow. In the optional neural path a previously recorded CPU model call exceeded its eight-second budget. Direct quotations let visitors finish the demonstration without waiting for a model download or generation. [Neural timing and fallback record](../../evidence/showcase/neural_validation.json)

### Model quality and usability

On the historical held-out Spark test at cutoff 0.5, the fitted model flagged 111 of 128 spam messages and falsely flagged 1 of 904 legitimate texts. That is 86.7% spam recall, 99.1% precision and 98.3% overall accuracy. A local parity check in Sprint 5 reproduced all 1,032 native decisions from the browser export. In a separate positive-only sample of 1,024 public gateway phishing texts observed in 2022–23, Spark flagged 353 (34.5%). Spam and phishing are different labels, and this sample has no legitimate texts from which to estimate false alarms. The row-2549 walkthrough uses a masked training example to show integration. Neither the example nor the short-message review rules increase the reported held-out recall. [Frozen metrics](../../frontend/public/spark-results.json) · [Fresh parity run](../../evidence/sprint5/spark-parity.json) · [Gateway sample and aggregate outcomes](../../evidence/showcase/gateway_holdout.json)

The browser checks exercised feedback, visible reasons, source navigation and recovery. A reader can move from a verdict to its evidence without copying an identifier. The comparison states the corpus label and prediction separately and keeps model scores under an expandable control. This was a functional usability walkthrough. We have no participant measures of comprehension or task completion time.

### Reproduce the checks

The browser suite targets the running application. These commands use the Python virtual environment described in the deployment README and macOS/Linux shell syntax.

```sh
.venv/bin/python -m pip install -r requirements-test.txt
npm ci
npx playwright install chromium
APP_URL=http://localhost:8680 SCARD_TIMING_RUNS=20 SCARD_EVIDENCE_DIR=test-results/sprint5 node tests/sprint5_workflow.mjs
.venv/bin/python scripts/benchmark_sprint5_retrieval.py
node tests/spark_parity.mjs
.venv/bin/python -m pytest -q tests
```

The local Python suite finished with 131 passed and 25 skipped. Optional runtime and database tests have separate environment requirements. The branch workflow also defines container, PostgreSQL and native Spark checks. Local browser timings and the 10× fixture are preliminary. [CI definition](../../.github/workflows/demo-check.yml)

## Showcase pitch | approximately 60 seconds

A text arrives saying you have won something. Most filters answer one question: “Is this spam?” The person holding the phone still has to decide what to do. We built S-CARD for that decision. Paste a message and the browser shows the wording that influenced its verdict. You can correct the result or set it aside. Your pasted text stays on your device.

You can also ask what a real offer looks like. In our public Explorer, a ringtone search opens an original training example and shows how our Spark model scored it. That gives a reader something they can check. The model caught 111 of 128 spam texts in its historical test, but it flagged only 353 of 1,024 later phishing examples. That gap is why we show the source, keep the user in control and want newer labeled data before extending the system.

## Live demonstration | 2 minutes 30 seconds

| Time | Interaction | Result |
| --- | --- | --- |
| 0:00–0:25 | Private prize-message check | The checker highlights the phrases behind the verdict. The reader can change the filter or reverse a correction. |
| 0:25–0:55 | Public search for ringtone offers | The backend receives the public topic and returns three linked quotations. |
| 0:55–1:30 | Source comparison on row 2549 | “Get more ringtones, logos and games” appears in the masked message. Both the corpus label and the Spark prediction read **Spam**. |
| 1:30–2:00 | Question about the percentage of all modern SMS scams that use prizes | The Explorer returns **Insufficient evidence**. |
| 2:00–2:30 | Spark comparison for “645” | The interface shows **Review** and exposes the underlying score in the details. |

[Recorded ringtone search and source comparison](../../evidence/sprint5/ringtone-demo.mp4)

## Discussion and next semester

| Likely question | Answer |
| --- | --- |
| Why two classifiers? | The private checker supports reader-selected thresholds and phrase explanations. The separate Spark export lets visitors inspect the distributed training result. Each screen identifies which system produced a decision. |
| What was hard to integrate? | Search returns a short chunk. Spark expects the full text. Following the parent message ID through SQL prevents scoring a fragment or the wrong row. Contact masking can change a score, so the interface shows the exact model input. |
| Why these storage and deployment choices? | The frozen release makes the display reproducible on a laptop. SQL preserves the public row identity. PostgreSQL with pgvector supports the optional embedding path, while the bundled index can start without a model pull. |
| What could fail? | A missing or mismatched source prevents comparison. A timed-out neural model can fall back to direct quotations. The app shows the method. Masking covers common contact formats and cannot guarantee anonymization. |
| What would you do first with another semester? | Obtain permission to evaluate recent spam **and** legitimate SMS, and reserve a time-separated test set. Then measure concurrent users on the showcase host and observe readers using **Review**, the source citations and corrections. |
