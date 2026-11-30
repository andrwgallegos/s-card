-- Public research schema. Private messages, quarantine, and corrections are not stored here.

CREATE TABLE IF NOT EXISTS dataset_source (
    name text PRIMARY KEY,
    source_url text NOT NULL,
    raw_rows integer NOT NULL CHECK (raw_rows >= 0),
    cleaned_rows integer NOT NULL CHECK (cleaned_rows >= 0),
    dataset_sha256 text NOT NULL
);

CREATE TABLE IF NOT EXISTS public_message (
    message_id text PRIMARY KEY,
    source_row integer NOT NULL UNIQUE CHECK (source_row > 0),
    label text NOT NULL CHECK (label IN ('ham', 'spam')),
    body text NOT NULL
);

CREATE TABLE IF NOT EXISTS split_assignment (
    message_id text PRIMARY KEY REFERENCES public_message (message_id),
    split text NOT NULL CHECK (split IN ('train', 'validation', 'test'))
);

CREATE TABLE IF NOT EXISTS model_registry (
    model_id text PRIMARY KEY,
    algorithm text NOT NULL,
    format_version integer NOT NULL CHECK (format_version > 0),
    intercept double precision NOT NULL,
    model_sha256 text NOT NULL,
    feature_count integer NOT NULL CHECK (feature_count > 0),
    seed integer NOT NULL
);

CREATE TABLE IF NOT EXISTS filter_profile (
    profile_id text PRIMARY KEY,
    model_id text NOT NULL REFERENCES model_registry (model_id),
    name text NOT NULL,
    fpr_limit double precision NOT NULL CHECK (fpr_limit >= 0 AND fpr_limit <= 1),
    threshold double precision NOT NULL CHECK (threshold >= 0 AND threshold <= 1)
);

CREATE TABLE IF NOT EXISTS evaluation_result (
    model_id text NOT NULL REFERENCES model_registry (model_id),
    profile_id text NOT NULL REFERENCES filter_profile (profile_id),
    split text NOT NULL CHECK (split IN ('validation', 'test')),
    tn integer NOT NULL CHECK (tn >= 0),
    fp integer NOT NULL CHECK (fp >= 0),
    fn integer NOT NULL CHECK (fn >= 0),
    tp integer NOT NULL CHECK (tp >= 0),
    accuracy double precision NOT NULL CHECK (accuracy >= 0 AND accuracy <= 1),
    precision double precision NOT NULL CHECK (precision >= 0 AND precision <= 1),
    recall double precision NOT NULL CHECK (recall >= 0 AND recall <= 1),
    false_positive_rate double precision NOT NULL CHECK (false_positive_rate >= 0 AND false_positive_rate <= 1),
    PRIMARY KEY (model_id, profile_id, split)
);

CREATE TABLE IF NOT EXISTS test_prediction (
    model_id text NOT NULL REFERENCES model_registry (model_id),
    message_id text NOT NULL REFERENCES public_message (message_id),
    spam_score double precision NOT NULL CHECK (spam_score >= 0 AND spam_score <= 1),
    PRIMARY KEY (model_id, message_id)
);

CREATE INDEX IF NOT EXISTS public_message_label_idx ON public_message (label);
CREATE INDEX IF NOT EXISTS split_assignment_split_idx ON split_assignment (split);

CREATE OR REPLACE FUNCTION reject_nontest_prediction()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM split_assignment
        WHERE message_id = NEW.message_id
          AND split = 'test'
    ) THEN
        RAISE EXCEPTION 'Predictions are allowed only for the test split';
    END IF;
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS test_prediction_split ON test_prediction;
CREATE TRIGGER test_prediction_split
    BEFORE INSERT OR UPDATE ON test_prediction
    FOR EACH ROW
    EXECUTE FUNCTION reject_nontest_prediction();

CREATE OR REPLACE VIEW public_split_counts AS
SELECT s.split, m.label, count(*)::integer AS messages
FROM public_message m
JOIN split_assignment s USING (message_id)
GROUP BY s.split, m.label;
