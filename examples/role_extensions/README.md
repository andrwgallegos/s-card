# Connected framework examples

The runnable base framework is the application at the repository root. Keep the service boundary and contracts while teammates review or extend it. These small examples illustrate extension points; they are not additional services and are not loaded automatically.

| Role | Working base | Example | Suggested real follow-up |
|---|---|---|---|
| Preparation and interface | `frontend/app.mjs` | `frontend_result.mjs` | Improve result wording and keyboard behavior; verify profile/quarantine flows |
| Connor | `ml/train.py` and `frontend/scorer.mjs` | `model_contract.py` | Compare a new model on validation only, version/export it, re-run parity |
| Rithvik | `database/001_schema.sql` and `backend/app/queries.py` | `analytics.sql` | Add and explain one meaningful public-data query with actual results |
| Smriti | `backend/app/main.py` and `frontend/store.mjs` | `local_preferences.mjs` | Validate local preference changes and test a storage failure |
| Dash | `docker-compose.yml` and `DEPLOYMENT.md` | `deployment_review.md` | Build on the team's machine, verify restart persistence, review instructor mapping |

## Connection contracts

1. Frontend sends only fixed public-data GET requests under `/api/`. Private text, quarantine, corrections and profile selections never enter a request.
2. Nginx strips `/api/` and forwards to `backend:8000`. Backend's `/health` returns JSON with `status: "OK"`. `/ready` checks the public database.
3. PostgreSQL is reachable inside Docker as `postgres:5432`. The API reads the schema in `database/001_schema.sql` and imports the bundled processed public data.
4. The frontend loads `/public/model.json` with `format_version: 1`, `intercept`, `features` mapping tokens to `[idf, weight]`, and two `profiles` containing IDs/names/thresholds. Keep the tokenizer and TF-IDF normalization identical to Python.
5. Public evaluation API results use `{name, purpose, sql, rows}`. The app renders row values with `textContent`, not raw HTML.
6. Prefer a new named query or a reviewed schema migration to changing these contracts. Rebuild images after source or model changes.

Each teammate should make and test their own extension or review changes, then commit those actual changes. The generated starter is shared assistance rather than proof of five people making commits.
