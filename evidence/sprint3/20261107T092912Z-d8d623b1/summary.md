# Public SMS Explorer evaluation

Review provenance: assistant-assisted source review. Team confirmation pending.

Run: `20261107T092912Z-d8d623b1`. Questions: 2; repeats: 1; k: 3.
Recorded attempts: 8 of 8; status: complete.

This controlled component run freezes one real retrieved context per question. It does not measure HTTP throughput. Generation timing excludes the frozen retrieval capture.

| Condition | Attempts | Failures | First JSON | Final JSON | Citation IDs | Generation median ms | Generation p95 ms | Prompt tokens | Output tokens | Reviewed quality | Claim support |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| zero_shot_without_retrieval | 2 | 0 | 100.0% | 100.0% | 100.0% | 17138.931 | 27423.499 | 203.500 | 49.000 | 1.000 | 0.0% |
| few_shot_without_retrieval | 2 | 0 | 100.0% | 100.0% | 100.0% | 14656.206 | 15872.714 | 361.500 | 31.000 | 1.000 | 0.0% |
| zero_shot_with_retrieval | 2 | 0 | 100.0% | 100.0% | 100.0% | 39913.131 | 46572.371 | 584.500 | 75.000 | 0.500 | 50.0% |
| few_shot_with_retrieval | 2 | 0 | 100.0% | 100.0% | 100.0% | 36638.440 | 54290.720 | 515.000 | 49.500 | 0.500 | 33.3% |

JSON and citation rates include all recorded attempts, including failed calls. A complete run records every scheduled attempt. Uninvoked model calls have no generation latency. Citation IDs checks membership only; it does not verify facts. Reviewed quality uses scores 0, 1, 2. Review counts and abstentions are in summary.json.

Retrieval capture median: 3272.619 ms; p95: 3320.116 ms.

| Question | Returned unique messages | Reviewed precision at k | Reviewed recall at k | Complete judged corpus |
|---|---:|---:|---:|---|
| Q01 | 3 | 66.7% | Not measured | False |
| Q07 | 3 | 0.0% | Not measured | False |

Recall is withheld unless a reviewer supplies a complete judged corpus and relevant message IDs. Its explicit size must match the number of Boolean message judgments. State that corpus's scope; do not interpret a candidate pool as a complete search corpus. No label-agreement or keyword heuristic is presented as relevance or hallucination. Source-by-source judgments are in reviews.jsonl and relevance.json. One repeat provides no consistency estimate. Use --summarize with completed review files to update reviewed results.
