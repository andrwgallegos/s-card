# Public SMS Explorer handoff

> Historical implementation notes from before the showcase revision. The [current walkthrough](../../docs/DEMO_RUNBOOK.md) and [verification results](../../evidence/showcase/) describe the revised interface and its behavior.

The Explorer searches masked public training excerpts. Its preparation exports 3,178 chunks from 3,095 training messages and carries source row, split, label, message ID, and hash metadata. The public API returns up to three distinct message cards in the browser. Citation buttons highlight the referenced cards.

Run the application using [the deployment guide](../../DEPLOYMENT.md). The [live evidence](../../evidence/explorer/live/) includes the observed index build, the Q01 query and cited summary, and earlier generation failures. `python3 scripts/capture_explorer_demo.py` saves fresh Q01 and Q06 HTTP captures to `evidence/explorer/live/demo_capture.json` by default. Set `--output` to a separate file for each rehearsal. Review answers against their actual cited excerpts.

[Fixture browser and schema checks](../../evidence/explorer/fixtures/) document component behavior. The [matched evaluation](../../evidence/sprint3/20261107T092912Z-d8d623b1/summary.md) records real model attempts, frozen retrieval contexts, and provisional source judgments. Separate this evidence from the earlier branch’s label-agreement protocol.
