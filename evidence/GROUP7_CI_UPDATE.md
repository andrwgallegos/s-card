# Group 7 labels and browser setup

## Reported failure

The user supplied a GitHub annotation for run `39890705950`: **Install the locked browser test tools** exceeded its five-minute step limit. The step combines `npm ci` with Playwright's Linux dependency and browser installation. This identifies a setup timeout before the browser test step; it does not identify which of those installs stalled. The private run's full logs were unavailable here.

## Team label correction

The app header/footer, README, startup guide, and release metadata now identify Group 7. Report templates and the included architecture text contain no incorrect team label. Historical screenshots remain original evidence and are marked as historical; they were not retouched. The assigned GitHub repository URL still ends in `group-6`, and the graded branch remains `sprint2`.

## Workflow change

Package installation, Linux dependencies, and Chromium download run in separate named steps with separate limits. The download uses only Chromium's headless shell, a 120-second connection timeout, and one bounded retry. All three browser suites already use `chromium.launch({headless:true})` without a browser channel. The tests themselves, frozen model, public data, database implementation, Docker services, restart/persistence checks, and branch guards are unchanged.

The overall job budget allows those setup steps to finish and leaves time for testing and diagnostics. Install failures still fail the job. A passing setup does not bypass browser testing, and a download failure is not treated as a test pass.

References: [Playwright browser installation](https://playwright.dev/docs/browsers), [Playwright CI guidance](https://playwright.dev/docs/ci), and [GitHub Actions timeout syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax).

## Verification scope

The team labels, unchanged application structure, release hashes, installer preflight/staging, workflow YAML, shell syntax, and locked Playwright command options were checked locally. The browser, model, and database suites passed for the preceding interface update; they were not rerun for this label/workflow-only correction.

This environment cannot launch Docker or execute a private GitHub Actions run. A new green run on `sprint2` after this patch is pushed is still required. If setup fails again, the separate failing step and its saved install log will identify the next area to investigate. The additional warning's text was not supplied, so this update does not claim to diagnose it.
