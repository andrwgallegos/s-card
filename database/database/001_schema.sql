-- Public research data only. Never store private inbox messages in these tables.
CREATE TABLE IF NOT EXISTS dataset_source (
  source_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  source_url TEXT NOT NULL,
  raw_sha256 CHAR(64) NOT NULL,
  raw_rows INTEGER NOT NULL CHECK (raw_rows > 0),
  cleaned_rows INTEGER NOT NULL CHECK (cleaned_rows > 0 AND cleaned_rows <= raw_rows)
);

CREATE TABLE IF NOT EXISTS public_message (
  message_id CHAR(64) PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES dataset_source(source_id),
  source_row INTEGER NOT NULL CHECK (source_row > 0),
  label TEXT NOT NULL CHECK (label IN ('ham', 'spam')),
  body TEXT NOT NULL CHECK (length(trim(body)) > 0),
  char_count INTEGER GENERATED ALWAYS AS (length(body)) STORED,
  UNIQUE (source_id, source_row)
);

CREATE TABLE IF NOT EXISTS split_assignment (
  message_id CHAR(64) PRIMARY KEY REFERENCES public_message(message_id),
  split TEXT NOT NULL CHECK (split IN ('train', 'validation', 'test')),
  seed INTEGER NOT NULL,
  UNIQUE (message_id, split)
);

CREATE TABLE IF NOT EXISTS model_release (
  model_id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES dataset_source(source_id),
  algorithm TEXT NOT NULL,
  artifact_sha256 CHAR(64) NOT NULL,
  artifact_path TEXT NOT NULL,
  feature_count INTEGER NOT NULL CHECK (feature_count > 0),
  training_rows INTEGER NOT NULL CHECK (training_rows > 0),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS evaluation_profile (
  profile_id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  validation_fpr_limit DOUBLE PRECISION NOT NULL CHECK (validation_fpr_limit BETWEEN 0 AND 1)
);

CREATE TABLE IF NOT EXISTS evaluation_run (
  run_id TEXT PRIMARY KEY,
  model_id TEXT NOT NULL REFERENCES model_release(model_id),
  profile_id TEXT NOT NULL REFERENCES evaluation_profile(profile_id),
  threshold DOUBLE PRECISION NOT NULL CHECK (threshold BETWEEN 0 AND 1),
  evaluated_split TEXT NOT NULL DEFAULT 'test' CHECK (evaluated_split = 'test'),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (model_id, profile_id)
);

CREATE TABLE IF NOT EXISTS public_prediction (
  run_id TEXT NOT NULL REFERENCES evaluation_run(run_id),
  message_id CHAR(64) NOT NULL,
  split TEXT NOT NULL DEFAULT 'test' CHECK (split = 'test'),
  spam_score DOUBLE PRECISION NOT NULL CHECK (spam_score BETWEEN 0 AND 1),
  predicted_label TEXT NOT NULL CHECK (predicted_label IN ('ham', 'spam')),
  PRIMARY KEY (run_id, message_id),
  FOREIGN KEY (message_id, split) REFERENCES split_assignment(message_id, split)
);

CREATE INDEX IF NOT EXISTS public_message_source_label_idx ON public_message(source_id, label);
CREATE INDEX IF NOT EXISTS split_assignment_split_idx ON split_assignment(split);
CREATE INDEX IF NOT EXISTS public_prediction_message_idx ON public_prediction(message_id);

-- An analytical view over normalized facts and dimensions, not a second copy.
CREATE OR REPLACE VIEW evaluation_summary AS
SELECT r.run_id, r.model_id, p.name AS profile, r.threshold,
 count(*)::integer AS n,
 count(*) FILTER (WHERE m.label='ham' AND x.predicted_label='ham')::integer AS tn,
 count(*) FILTER (WHERE m.label='ham' AND x.predicted_label='spam')::integer AS fp,
 count(*) FILTER (WHERE m.label='spam' AND x.predicted_label='ham')::integer AS fn,
 count(*) FILTER (WHERE m.label='spam' AND x.predicted_label='spam')::integer AS tp,
 round(avg((x.predicted_label=m.label)::integer)::numeric, 6) AS accuracy,
 round((count(*) FILTER (WHERE m.label='spam' AND x.predicted_label='spam'))::numeric
   / NULLIF(count(*) FILTER (WHERE m.label='spam'), 0), 6) AS recall,
 round((count(*) FILTER (WHERE m.label='ham' AND x.predicted_label='spam'))::numeric
   / NULLIF(count(*) FILTER (WHERE m.label='ham'), 0), 6) AS false_positive_rate
FROM evaluation_run r JOIN evaluation_profile p USING(profile_id)
JOIN public_prediction x USING(run_id) JOIN public_message m USING(message_id)
GROUP BY r.run_id, r.model_id, p.name, r.threshold;
