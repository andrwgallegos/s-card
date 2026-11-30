# Review of evaluation queries Q07 and Q09

The saved Sprint 3 run (2026-11-06, `llama3.2`, k = 5) is the comparison below. The system prompt no longer names the algorithm, the dataset, or IndexedDB. That change makes the old no-retrieval score for Q07 stale. Re-run `scripts/eval_rag.py` before quoting those percentages again.

The live check in `api_examples.json` used Ollama `qwen3:4b-instruct-2507-q8_0`. Retrieval was a single public passage supplied to the endpoint, not a pgvector search. The point of that check is the prompt, the JSON citation check, and the log. It is not a retrieval-ranking result.

## Q07 — Which machine learning algorithm does S-Card use to score messages?

Expected fact: logistic regression.

In the 2026-11-06 run the retrieved passages did not contain that fact (`context_has_answer: false` for every config). The model-card section is the passage that says "TF-IDF and logistic regression". The search returned other manifest sections and the README instead. The system prompt at that time also said "TF-IDF and logistic-regression" and "UCI SMS Spam Collection", so the model could answer with no passages:

| Config | Answer | Cited | Grounded | Context has the fact |
| --- | --- | --- | --- | --- |
| zero-shot, no retrieval | TF-IDF and logistic-regression | none | n/a | n/a |
| zero-shot + retrieval | TF-IDF and logistic-regression | none | no | no |
| few-shot + retrieval | TF-IDF and logistic-regression model | manifest chunks that do not state the algorithm | yes, ids only | no |

Few-shot looked grounded only because the cited ids had been retrieved. Those chunks do not state the algorithm. Q07 in that run measures the prompt, not retrieval.

The prompt no longer contains the algorithm or the dataset name. With the model-card passage actually provided, both zero-shot and few-shot answered "TF-IDF and logistic regression", cited only `doc:manifest#2`, and were grounded. Q07 is a fair question once that passage is what retrieval returns. It is a poor question while the prompt states the answer, and a misleading one if grounding is only an id check.

## Q09 — Where are a user's corrections and quarantined messages stored?

Expected fact: browser or IndexedDB.

This question matches the privacy rule. Corrections and quarantine stay in browser storage. They are not a table in PostgreSQL, and the explorer does not read them. The README passage does state the fact, and the 2026-11-06 search retrieved it (`context_has_answer: true`).

| Config | Answer | Cited | Grounded |
| --- | --- | --- | --- |
| zero-shot, no retrieval | abstained | none | n/a |
| zero-shot + retrieval | IndexedDB | none | no |
| few-shot + retrieval | IndexedDB | `doc:README.md#2` | yes |
| chain-of-thought + retrieval | IndexedDB | none in `cited_sources`; the id was only in `reasoning_steps` | no |

No-retrieval abstained, which is what we want: the prompt does not know this. The question is a real retrieval test. Zero-shot knew the fact and failed to cite it, so it was scored ungrounded. Chain-of-thought named `doc:README.md#2` in the reasoning and left `cited_sources` empty. Citation scanning now includes `reasoning_steps`, so an id there is kept only when that passage was retrieved.

With the README passage provided, zero-shot and few-shot both answered IndexedDB and cited only `doc:README.md#2`.

## What to change in the next full evaluation

Keep Q09. It separates "the model can read a retrieved privacy passage" from "the model already knows." Keep Q07 only with the updated prompt, and treat a correct uncited answer, or a citation of a chunk that does not contain "logistic regression", as a miss. The id check alone is not enough for Q07.
