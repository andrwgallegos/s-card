# S-Card interface update

> Historical implementation notes from before the showcase revision. The [current walkthrough](../docs/DEMO_RUNBOOK.md) and [verification results](../evidence/showcase/) describe the revised interface and its behavior.

The interface now uses a message-desk theme: a short heading, a paper-like editor, a result receipt, and a tray for saved messages. The aim is to make the next action easier to find and give the project its own visual identity.

## What changed and why

| Change | Reason |
| --- | --- |
| The editor comes first. The large introduction is smaller. | People can start checking a message without reading a long introduction or choosing settings first. |
| The result sits beside the editor on desktop. On a narrow screen, checking a message brings the result into view. | The input and its result are easier to follow during the demonstration. |
| Three named samples replace the cycling example control. The selected sample is marked. | People can choose the message they want without guessing what appears next. |
| **Mark legitimate**, **Mark spam**, and **Remove this correction** are grouped with the result. | A saved correction can be reversed for one message without clearing other corrections or quarantine records. |
| **View saved messages** goes to the review tray. Restoring a message returns to the editor. | Saving and restoring have a clear destination. |
| **See the model’s test results** opens the SQL workspace and runs the live profile comparison. | The main evidence demonstration takes fewer steps. The other three queries remain available. |
| Model details and executed SQL expand when requested. | The main result stays readable while the explanation remains available. |
| Keyboard focus, result announcements, selected-sample states, and mobile layouts are handled explicitly. | People can follow an action without relying only on a mouse or a large screen. |

## Design references

- [Are.na](https://www.are.na/): its focus on saving and arranging content informed the simple groupings and review-tray idea.
- [Papier](https://www.papier.com/): its stationery focus inspired the paper, envelope, and receipt direction. S-Card uses its own layout and artwork.
- [Nielsen Norman Group’s usability heuristics](https://www.nngroup.com/articles/ten-usability-heuristics/): clear status, visible choices, reversible actions, and simpler screens informed the interaction changes.

These are references, not copied templates. The interface uses system fonts and bundled SVG/CSS artwork. It does not load assets or fonts from those sites.

## What stays the same

The model, thresholds, public dataset, backend API, PostgreSQL schema, and Docker services stay the same. Message scoring remains in the browser. Quarantine and exact-message corrections are saved only when the user chooses; browser storage is still not encrypted by this app. The prototype does not connect to an inbox or block delivery.

This update is based on a heuristic review and design references, not interviews or a user study. No measured usability improvement is claimed. A useful next step is to ask a teammate to check a sample, restore a saved message, remove one correction, and find the profile results without instructions. Record where they hesitate before making further changes.
