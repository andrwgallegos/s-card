# Sprint 3 requirements and evidence

> Historical implementation notes from before the showcase revision. The [current walkthrough](../docs/DEMO_RUNBOOK.md) and [verification results](../evidence/showcase/) describe the revised interface and its behavior.

The consolidated report follows the Generative AI and Applications guide in Sections 1–8 and the Distributed Processing and Data Pipelines template in Sections 9–10. The current report and evidence combine the reviewed `main` and `sprint3` snapshots with the local Explorer fixes and live run records.

| Requirement | Report coverage and evidence |
| --- | --- |
| Prior assets and AI capability | Section 1. Frozen public corpus, classifier, storage, intended users, and public Explorer scope. |
| Architecture and technology | Sections 2 and 7. Nomic 768-dimensional embeddings, PostgreSQL/pgvector, FastAPI, Ollama, JavaScript, and separate private browser inference. [Diagram](architecture.png). |
| Prompting, retrieval, generation, and UI | Section 3. Training-only chunk export, distinct top-three results, JSON schema and repair, short source references mapped back to database IDs, and source cards. |
| Live demonstration | Section 4. [Live index and smoke evidence](../evidence/explorer/live/runtime_verification.json), query and citation screenshots, HTTP responses, and failure history. |
| Evaluation | Section 5. [Eight matched attempts](../evidence/sprint3/20261107T092912Z-d8d623b1/summary.md), relevance and claim-support files, timing and token metrics, and observed failures. The source review is assistant-assisted and awaits team confirmation. |
| Responsible AI and operations | Section 6. Scale considerations, bounded generation, contact masking, index refresh, unsupported claims, and privacy boundary. [Deployment](../DEPLOYMENT.md). |
| Reflection and next work | Section 8. Integration challenges, observed quality limits, and Sprint 4 priorities. |
| Processing requirements, Bronze/Silver/Gold, and ETL | Section 9. Raw archive, cleaned CSV/SQL, and derived AI-ready assets. [Partitioned prototype](../processing/README.md) includes four partitions, two local worker processes, and repeatability evidence. |
| Spark and distributed scope | Section 9. Separate Spark job and configuration. [Spark status](../evidence/processing/spark_status.json) records the execution status. |
| Contributions and submission | Section 10. Record completed work and actual commit links. Confirm peer evaluation, reflection, and interview or walkthrough separately. |

The live Mac run built 3,204 embeddings, with 3,178 public SMS chunks and 26 project document chunks. The final eight-attempt evaluation records one repeat across two questions. It supports a small pilot comparison. Broader relevance, recall, repeat consistency, shared deployment, and multi-host Spark require their own evidence.

The [older branch run](../evidence/sprint3/legacy_branch/README.md), embedded SQL checks, fixed-context Qwen outputs, and fixture browser screenshots have separate scopes. Keep those scopes visible when reporting results.
