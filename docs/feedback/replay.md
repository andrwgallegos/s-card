# Does a correction help with the next text?

**Keep exact-text corrections.** The experimental rule gave the same verdict as the current browser checker on all 1,256 later Nigerian SMS and all 395 later banking and delivery scam reports. The protocol required at least two fewer unwarned misses per 100 positive messages. The observed reduction was zero.

Both arms ran the shipped word reader with its Protect threshold. Each saw the same earlier corrections. The experimental rule could move an otherwise legitimate verdict to review when a different message from the same simulated user matched the wording of a previous spam correction. Neither arm retrained. [Decision criteria fixed before replay](protocol.md) · [Source labels, dates and exclusions](sources.md) · [Aggregate results](../../evidence/feedback/replay.json)

## Later messages with distinct text

“Distinct” means the recipient had never previously seen that exact source text in an earlier timestamp group. ExAIS has 20 donor histories with author-supplied spam/ordinary labels. IMC has reports of scams with no recipient histories or legitimate controls. It was replayed as one pooled history. Both sources have simulated rather than observed feedback.

| Outcome | ExAIS, both arms | IMC, both arms |
| --- | ---: | ---: |
| Positive SMS shown as legitimate (unwarned miss) | 305 / 514 | 327 / 381 |
| Positive SMS flagged as spam | 207 / 514 | 27 / 381 |
| Positive SMS sent to review | 2 / 514 | 27 / 381 |
| Ordinary SMS flagged as spam | 82 / 526 | No ordinary examples |
| Ordinary SMS sent to review | 16 / 526 | No ordinary examples |
| SMS sent to review, either label | 18 / 1,040 | 27 / 381 |

The paired change was 0 percentage points on each outcome with a denominator. The 95% paired bootstrap intervals by wording family were [0, 0] percentage points because all observed pairs agreed. Every possible resample also agrees. This says nothing about the maximum harm in a new inbox. Clustering by donor as a sensitivity check also gave [0, 0] on ExAIS. The reported-scam pool has only one simulated recipient and cannot supply a recipient interval. Neither arm corrected a strict classification error relative to the other, introduced one, or moved a message into or out of review.

## Where the rule had an opportunity

| Later messages | ExAIS messages | ExAIS unwarned / source-positive | IMC messages | IMC unwarned / reported scam |
| --- | ---: | ---: | ---: | ---: |
| Exact text already seen by this recipient | 216 | 89 / 131 | 14 | 13 / 14 |
| New text, familiar wording family for this recipient | 118 | 31 / 46 | 38 | 32 / 38 |
| First text from a family for this recipient | 922 | 274 / 468 | 343 | 295 / 343 |
| All later messages | 1,256 | 394 / 645 | 395 | 340 / 395 |

The last-period check also reserved wording families that appeared nowhere in the entire earlier window. Of these, both arms missed 332 / 542 ExAIS positives and 327 / 380 IMC reports. This is a second breakdown of the same test messages.

The simulation generated 48 corrections across 16 ExAIS donor histories in the earlier window. Of these, 47 were long and varied enough for a pattern. Five later messages reused an exact correction. No distinct later message from the same donor matched a saved pattern, even before the baseline verdict filter. Three donors first appeared after the cutoff and contributed 500 later texts. All three corrections in the IMC pool qualified for patterns. None matched a later distinct text. The corrections came from source labels. No donor was observed making a choice in S-CARD.

## One consequential remaining miss

One later banking report described a supposed fuel purchase, a restriction on the recipient’s card, and a request to reply. Both arms showed a legitimate verdict. The wording family was absent from the earlier window. The potential harm begins if the recipient replies and starts talking to the impersonator, even without clicking a link. The source establishes that this was reported as a scam. It does not document whether anyone replied or lost money. This case was selected after the run to illustrate a possible consequence. The records cannot rank actual losses.

## Reproduce

With Python 3.12, the packages in `requirements-ml.txt`, Node 22 or newer, and curl, run this from the repository root. It downloads the pinned source files to a private temporary directory, runs the fixture tests, checks the full aggregate against the published JSON, then removes the temporary copies. Add `--with-delivery` to check the four publisher examples and the later impersonation as well.

```sh
bash evaluation/reproduce_feedback.sh
```

To examine intermediate results locally, prepare the two source files outside Git following the [source instructions](sources.md). Use the private folder from that procedure:

```sh
node tests/feedback_replay.mjs
node evaluation/feedback_replay.mjs "$study_dir/events.jsonl" > "$study_dir/replay.json"
cmp "$study_dir/replay.json" evidence/feedback/replay.json
```

The runner imports the production Node-compatible browser scorer. The implementation treats publisher redactions as opaque placeholders and recognizes bare domains as well as explicit web URLs. We rechecked the full comparison after covering these cases. The outcomes were identical. Its CLI emits counts, source cutoffs and uncertainty. By design its output omits message bodies, recipient keys and correction sequences. The focused regression checks use invented SMS, including a qualifying wording match, removing the relevant correction, contradictory exact labels, isolated recipients and timestamps on the test boundary.

## Product decision

The decision is to **keep the shipped checker and its reversible exact-text correction**. Release required at least two fewer false reassurances per 100 positives, with the lower confidence bound above zero. It delivered zero in both cohorts. The observed counts stayed inside the review and false-alarm budgets because the hint changed no verdicts. Neither study observed real people providing feedback. Both source collections had already been used elsewhere in this project, and neither establishes performance in a current consumer inbox. [Original character-model comparison and redacted cases](transfer.md)

**Who would open it?** Someone who has already received a questionable text and wants a second look at the words that led to the warning. The tested browser flow showed three reasons beside the verdict, remembered one correction after reload, and reversed it in one tap. It saved zero estimated actions over copying and pasting from Google Messages. A physical handset and a first-time user were unavailable, so comprehension and willingness to take those steps remain open. Google Messages already provides on-device detection and reporting. There was no paired native performance test. [Phone observations and privacy trace](phone.md) · [Google Messages documentation](https://support.google.com/messages/answer/9327903?hl=en)

**Who might distribute it?** A credit union's member-education team could offer the checker during a fraud-awareness session. That is a distribution hypothesis. The next test is whether a member who sees “Looks legitimate” on an impersonation can explain its limits and chooses to verify the request independently. A partner would also need to see that members choose to use the tool outside a coached session before considering sponsorship. Demand, willingness to pay and a reduction in fraud losses have not been measured.

**Email.** Start with a separately labeled set of genuine and impersonated transactional emails to test whether message wording alone is adequate for that channel. **Cross-device.** First observe whether people need a saved correction on a second device during a real task. That evidence should precede any decision to transfer sensitive text between devices.
