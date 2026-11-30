# Sprint 2 demo repair validation

Repair date: October 23, 2026. Source: the uploaded `sprint2` ZIP from the assigned repository.

## Reproduced failure

The original `tests/browser.mjs` opens the clear-data confirmation dialog but never confirms it. Its next message-check click times out because the open dialog intercepts pointer events. This was reproduced with the original frontend through native Nginx 1.28.0 and a complete 5,159-message public baseline. The workflow also references `tests/frontend_update.mjs`, which is absent from the uploaded ZIP. The Ubuntu migration annotation is a notice and does not diagnose the failure. Private GitHub run logs were not accessible, so this record does not claim these were the only failures in that remote run.

## Executed checks

| Check | Result |
| --- | --- |
| Canonical database/importer/API suite | 12 passed; no skipped cases |
| Frontend static assets through Nginx 1.28 | HTML, CSS, all three JavaScript modules and model JSON passed MIME/body checks |
| Served model provenance | SHA-256 matches the unchanged bundled release |
| Live public SQL | 6 split/label rows, 2 profile rows, 5 public false positives, 1 model registry row; all counts and metrics match manifest |
| Main browser integration suite | 9 checks passed, zero page errors |
| Frontend interaction/recovery suite | 13 checks passed, zero page errors |
| Python/JavaScript reference parity | 1,032 cases; maximum absolute score difference 3.3306690738754696e-16; both profile decisions agree |
| Database-process persistence | Unique probe survived closing/reopening the file-backed test database; a missing/deleted probe correctly failed verification |
| Public baseline after process restart | Complete cached import validated successfully |
| Reproducible Node install | `npm ci --ignore-scripts` succeeded with committed Playwright 1.62.1 lockfile |
| Workflow structure, shell and branch guards | YAML parsed; every shell step passed bash syntax checking; push/manual/PR sprint2 guards checked |
| Repair installer | Dry-run, branch/dirty-tree/conflict refusal, exact-file staging and preservation of nested teammate copies checked in a disposable local Git repository |

The browser checks cover quarantine and correction persistence, completed restoration, confirmed clearing, atomic rollback if a clear fails, an honest warning if profile deletion fails separately, threshold behavior, local checks while the loaded tab is offline, private-text network leakage checks, text insertion safety, keyboard controls, all four live SQL queries, SQL error recovery, duplicate query prevention, model download retry, unavailable browser storage, and message/SQL layouts at 320, 390, 768 and 1440 pixels. HTML/CSS appearance, schema and model/data artifacts were preserved.

## Environment and limits

The local run used Python 3.12 with the pinned application dependencies, Playwright 1.62.1, headless Chromium 133, native Nginx 1.28.0, and PostgreSQL 18.6 compiled to WebAssembly (PGlite) over a PostgreSQL protocol socket. The Nginx config differed only in local file paths, loopback ports/upstream, and process logging/user configuration needed by this isolated test environment; application security headers and locations were retained.

PGlite's socket implementation rejected native `COPY FROM STDIN` framing. A **test-harness-only** adapter used parameterized inserts for those three bulk-copy calls so the SQL, constraints, cached-data validation, API and browser flows could be exercised. The adapter is not included in the application or repair files. The production importer continues to use PostgreSQL COPY. Local results therefore do **not** verify the native bulk-copy protocol.

Docker Engine is unavailable here. The actual PostgreSQL 17 and Alpine/Python Docker images, Compose network isolation, native COPY and named-volume recreation remain for the included GitHub Actions workflow on `sprint2`. The file-backed database-process persistence result is not a claim that Docker volume persistence was tested here. A green Actions run on the final commit is the required Docker verification result. The instructor's k3s deployment remains a placeholder.

An attempt to download Playwright-managed Chromium 151 in this environment failed with a truncated archive; the executed browser checks used the available Chromium 133 instead. The workflow must still install and test its own browser.

The database tests emitted one AnyIO/Starlette deprecation warning; it did not fail the suite. Browser timing is a short-example microbenchmark, not a phone, battery or production latency measurement. No human rehearsal, personal contribution, instructor access or submission is certified by automated checks.

Historical evidence remains in this folder with its original contents; `VALIDATION.md` labels it as the original package record. Current test runs write ignored diagnostics under `test-results/`, and CI uploads them as `scard-demo-diagnostics`.
