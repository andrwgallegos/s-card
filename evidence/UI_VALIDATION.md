# S-Card interface validation

This record covers the message-desk interface update, applied to the working Sprint 2 demo repair. It does not replace earlier evidence or certify a team rehearsal.

## Executed checks

| Check | Result |
| --- | --- |
| Existing browser integration suite | 9 checks passed |
| Existing frontend recovery/interaction suite | 13 checks passed |
| New interface regression suite | 7 checks passed |
| Database/importer/API suite | 12 tests passed; no skipped tests |
| Served assets and live SQL smoke check | Passed; 5,159 public messages, 6 distribution rows, 2 profile rows, 5 false-positive rows, 1 model registry row |
| JavaScript/Python reference comparison | 1,032 cases; both profile decisions agree; maximum absolute score difference 3.3306690738754696e-16 |
| Browser errors | Zero in the passing browser suites |
| Update installer | Dry-run, sprint2 and dirty-tree guards, conflict refusal before writing, exact-file staging, unchanged backend, digest checks, and repeat application after commit passed in a disposable local Git repository |

The new checks cover Mac Command+Enter, actual verdict announcements, selected-sample states, stale-result removal, removing only one correction, preservation of unrelated corrections and quarantine, saved-message and restore focus, modal keyboard containment and Escape, the direct live SQL shortcut, and layouts at 1280×800, 768×1000, 390×844, and 320×800. The initial desktop flow also runs at 1440×1000. See `ui_results.json` for the seven check descriptions.

Visual review covered the desktop checker, live metrics view, and mobile checker. The clear-data dialog and shortcuts received focus fixes after keyboard regression checks. A clipped skip link remains keyboard accessible without appearing in full-page captures. This is an engineering and heuristic review, not a study with representative users or an accessibility certification.

## Scope and environment

The backend, database schema, public corpus, model JSON, scorer, dependency lockfile, and Compose file are byte-for-byte unchanged from the demo repair. The interface retains the same browser database name, stores, and saved-profile key. No analytics, remote fonts, new dependencies, or message-upload endpoint were added.

Checks used native Nginx 1.28.0, Python 3.12, Playwright 1.62.1, headless Chromium 133, and PostgreSQL 18.6 compiled to WebAssembly through PGlite's protocol socket. The integration fixture was reseeded from the previously validated complete public baseline between runs: the substitute's file-backed state did not reliably retain the test transactions across repeated runs. A test-only adapter substituted parameterized inserts for unsupported COPY framing. Neither fixture nor adapter is included in the application update. These results do not verify a fresh native COPY import or database-volume persistence.

Docker Engine is unavailable in this build environment. The actual Docker stack and Playwright-managed browser must still pass the existing `sprint2` Actions workflow after this update is pushed. `npm run test:browser` now includes `tests/ux.mjs`, so that workflow exercises the new checks. The earlier green run belongs to the earlier commit. The database suite emitted one non-failing AnyIO/Starlette deprecation warning.

For the local rehearsal, rebuild the user's working Docker project, retain its database, and run the smoke check:

```bash
docker compose -p scard-sprint2-demo up --build --wait --wait-timeout 240
python3 scripts/check_running_app.py
```

Open http://localhost:8680 and hard-refresh once after the update. Interface asset versioning and Nginx revalidation address stale files on subsequent loads. Browser records are scoped to the same browser and origin; changing ports or using a private window uses separate storage.
