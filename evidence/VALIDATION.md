# Historical validation record (original package)

For current repair results, see `DEMO_REPAIR_VALIDATION.md`. This older record describes the original package and does not verify later teammate changes. Older screenshots preserve the interface as captured; the current team label is Group 7. They are historical evidence, not current presentation images.

Prepared October 21, 2026. The model results and query outputs are actual execution results, not projected outcomes.

| Check | Result | Evidence |
|---|---|---|
| Training and split reproduction | 5,574 raw SMS, 5,159 normalized unique SMS, 3,095 train / 1,032 validation / 1,032 test | `data/processed/manifest.json` |
| Database import and repeat import | Passed, unchanged row counts | `pytest.txt` |
| Four SQL queries and metric agreement | Passed | `query_results.json`, `database.png` |
| Check and foreign-key rejection | Passed, invalid FPR/orphan/train-set prediction rejected | `pytest.txt` |
| Backend health/readiness and fixed queries | Passed | `pytest.txt` |
| Private-upload route absent | Passed | `pytest.txt` |
| Python/browser inference parity | 1,032 cases, maximum absolute score difference 3.33e-16 | `parity_results.json` |
| Browser flows | Passed, ten checks including persistence, restore, overrides, offline tab and no private-analysis network requests | `browser_results.json` |
| Mobile width and text insertion safety | Passed | `browser_results.json`, `frontend_mobile.png` |
| Browser scoring microbenchmark | P95 approximately 0.1 ms, 250 repeats of one short example | `browser_results.json` |
| Original slide preservation | Only slides 10–12 and their notes changed | `template_preservation.json` |
| Actual Docker build and startup | Not run, Docker Engine unavailable here | Team must run before rehearsal |
| PostgreSQL 17 container behavior | Not run | Team's Docker check required |
| Instructor k3s deployment | Not deployed | Instructor adds final configuration |
| Individual commits and rehearsal | Not performed by this package | Team action required |

Database integration used PostgreSQL 18.6 compiled to WebAssembly, PGlite 0.5.11, via a PostgreSQL protocol socket. This is not the PostgreSQL 17 container specified in Compose. The schema and driver operations exercised here are standard features available in PostgreSQL 17, but the container runtime still requires verification. Browser checks used headless Chromium 133 with the same application modules and a development HTTP proxy. Nginx and Docker network isolation were not run here.

The browser timing excludes model download, startup, rendering, network and database latency. A median rounded to zero reflects browser timer resolution, not zero computational cost. These measurements do not establish phone performance, battery use or a production service-level agreement.

Five automated database/API tests passed. A dependency emitted a TestClient/AnyIO deprecation warning; it did not fail the tests. No browser JavaScript errors were recorded.
