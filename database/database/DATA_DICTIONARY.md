# Logical and physical data dictionary

The executable physical definition is `001_schema.sql`. Server tables hold public research data only.

| Table | Columns and types | Keys and rules |
|---|---|---|
| dataset_source | source_id TEXT, name TEXT, source_url TEXT, raw_sha256 CHAR(64), raw_rows INTEGER, cleaned_rows INTEGER | PK source_id; positive counts; cleaned count cannot exceed raw count |
| public_message | message_id CHAR(64), source_id TEXT, source_row INTEGER, label TEXT, body TEXT, char_count INTEGER generated | PK normalized hash; FK source_id; unique source/row; label ham or spam; nonempty text |
| split_assignment | message_id CHAR(64), split TEXT, seed INTEGER | PK/FK message_id; one split per normalized message; allowed split values; unique message/split for composite FK |
| model_release | model_id TEXT, source_id TEXT, algorithm TEXT, artifact_sha256 CHAR(64), artifact_path TEXT, feature_count INTEGER, training_rows INTEGER, created_at TIMESTAMPTZ | PK model_id; FK source_id; positive feature/training counts; importer guards immutable artifact digest |
| evaluation_profile | profile_id TEXT, name TEXT, validation_fpr_limit DOUBLE PRECISION | PK profile_id; unique name; FPR limit in [0,1]; public evaluation templates, not user accounts |
| evaluation_run | run_id TEXT, model_id TEXT, profile_id TEXT, threshold DOUBLE PRECISION, evaluated_split TEXT, created_at TIMESTAMPTZ | PK run_id; FKs model/profile; unique model/profile; threshold in [0,1]; test split only |
| public_prediction | run_id TEXT, message_id CHAR(64), split TEXT, spam_score DOUBLE PRECISION, predicted_label TEXT | Composite PK run/message; FK run; composite FK message/split; split must be test; score [0,1]; ham/spam label |

`evaluation_summary` is a view, not a stored duplicate. It joins predictions, messages, runs and profiles and computes confusion counts, accuracy, recall and false-positive rate.

Indexes: PostgreSQL supplies PK/unique indexes; explicit indexes cover message source/label, split, and prediction message joins. At this scale a sequential scan may be appropriate. Index existence alone does not establish a performance improvement; use EXPLAIN ANALYZE before adding more indexes.

Normalization: sources, public text, split metadata, model versions, profiles and evaluation runs have separate relations. A public message body is stored once across two profile evaluations. `char_count` is generated from body; profile-specific predicted labels are frozen evaluation facts. Aggregate metrics are derived through the view. This is a normalized transactional schema with an analytical view rather than a separate materialized star schema.

Future analytical star design: fact_prediction at grain one public message/model/profile evaluation, with dimensions dim_message, dim_source, dim_model, dim_profile and dim_evaluation_date. The current public_prediction fact and evaluation_run links provide that grain without an extra data warehouse. Add a star/mart only if reporting volume warrants it.

Browser data is a separate local domain: quarantine `{id,text,score,profile,created}`, corrections `{text,label}`, and a selected profile ID. It has no server-side user FK or private-content table. A private text hash would still expose a derived identifier, so this prototype sends neither private text nor its hash to the server.
