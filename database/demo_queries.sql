-- Run against the root database/001_schema.sql baseline.
-- Only public corpus content is queried. These match backend/app/queries.py.

-- 1. Public dataset distribution and training/validation/test split sizes.
SELECT d.name AS source, v.split, v.label, v.messages
FROM public_split_counts v
CROSS JOIN dataset_source d
ORDER BY v.split, v.label;

-- 2. Frozen held-out recall and false positives by profile.
SELECT p.name AS profile, e.tp, e.fp, e.tn, e.fn,
       e.recall::float8 AS recall,
       e.false_positive_rate::float8 AS false_positive_rate
FROM evaluation_result e
JOIN filter_profile p ON p.profile_id = e.profile_id AND p.model_id = e.model_id
WHERE e.split = 'test'
ORDER BY p.threshold DESC;

-- 3. The legitimate public test messages incorrectly flagged by protect.
SELECT left(m.message_id, 12) AS message_id, m.body,
       t.spam_score::float8 AS spam_score
FROM public_message m
JOIN split_assignment s USING (message_id)
JOIN test_prediction t USING (message_id)
JOIN filter_profile p ON p.profile_id = 'protect' AND p.model_id = t.model_id
WHERE s.split = 'test'
  AND m.label = 'ham'
  AND t.spam_score >= p.threshold
ORDER BY t.spam_score DESC;

-- 4. Trace the database's model to the bundled browser artifact and source.
SELECT m.model_id, m.algorithm, m.feature_count, m.model_sha256,
       d.name AS training_source
FROM model_registry m
CROSS JOIN dataset_source d
ORDER BY m.model_id;
