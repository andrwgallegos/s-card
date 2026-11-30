QUERIES = {
    "distribution": {
        "purpose": "See how public messages are divided between training, validation and testing.",
        "sql": """SELECT d.name AS source, v.split, v.label, v.messages
FROM public_split_counts v
CROSS JOIN dataset_source d
ORDER BY v.split, v.label""",
    },
    "metrics": {
        "purpose": "Compare spam recall and legitimate messages flagged at the two frozen thresholds.",
        "sql": """SELECT p.name AS profile, e.tp, e.fp, e.tn, e.fn,
       e.recall,
       e.false_positive_rate
FROM evaluation_result e
JOIN filter_profile p ON p.profile_id = e.profile_id AND p.model_id = e.model_id
WHERE e.split = 'test'
ORDER BY p.threshold DESC""",
    },
    "false_positives": {
        "purpose": "Inspect public legitimate messages incorrectly flagged by the cautious profile.",
        "sql": """SELECT substr(m.message_id, 1, 12) AS message_id, m.body,
       t.spam_score
FROM public_message m
JOIN split_assignment s USING (message_id)
JOIN test_prediction t USING (message_id)
JOIN filter_profile p ON p.profile_id = 'protect' AND p.model_id = t.model_id
WHERE s.split = 'test'
  AND m.label = 'ham'
  AND t.spam_score >= p.threshold
ORDER BY t.spam_score DESC""",
    },
    "model_registry": {
        "purpose": "Trace the model version, training source and exported artifact.",
        "sql": """SELECT m.model_id, m.algorithm, m.feature_count, m.model_sha256,
       d.name AS training_source
FROM model_registry m
CROSS JOIN dataset_source d
ORDER BY m.model_id""",
    },
}
