"""Fixed queries only. No client-supplied SQL and no private-message endpoint."""
QUERIES = {
 "distribution": {"purpose": "Join public messages to sources and splits, then count each label.",
 "sql": """SELECT d.name AS source, s.split, m.label, count(*)::integer AS messages
FROM public_message m
JOIN dataset_source d USING(source_id)
JOIN split_assignment s USING(message_id)
GROUP BY d.name, s.split, m.label
ORDER BY s.split, m.label;"""},
 "metrics": {"purpose": "Compare test recall and false positives at the two frozen profile thresholds.",
 "sql": """SELECT profile, n, tp, fp, tn, fn, accuracy, recall, false_positive_rate
FROM evaluation_summary
ORDER BY threshold DESC;"""},
 "false_positives": {"purpose": "Inspect public test ham messages flagged as spam by the conservative profile.",
 "sql": """SELECT left(m.message_id,12) AS message_id, m.label,
round(x.spam_score::numeric,4) AS spam_score, left(m.body,100) AS public_excerpt
FROM public_prediction x
JOIN public_message m USING(message_id)
JOIN evaluation_run r USING(run_id)
WHERE r.profile_id='protect' AND m.label='ham' AND x.predicted_label='spam'
ORDER BY x.spam_score DESC, m.message_id
LIMIT 5;"""},
 "model_registry": {"purpose": "Retrieve the deployed model version and its public dataset provenance.",
 "sql": """SELECT m.model_id, m.algorithm, m.feature_count, m.training_rows,
 d.name AS training_source, left(m.artifact_sha256,16) AS digest_prefix
FROM model_release m JOIN dataset_source d USING(source_id)
ORDER BY m.model_id;"""}
}
