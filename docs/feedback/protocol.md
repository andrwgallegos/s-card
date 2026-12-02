# Decision protocol for feedback on the next SMS

Baseline: public commit `24d6070e58ed1e73b6fbabaf7911c91720d5947a`. This protocol was fixed before running the new replay. The team had already examined the older character-model benchmarks. This is a prospective analysis rule on historical data, not a new prospective inbox collection.

## The decision

Test one local rule for adults who already received an unexpected SMS. Should a previous correction change a later “Looks legitimate” verdict to “Needs a closer look”? A user marking something unwanted does not establish who sent it. The candidate never flags a new message as spam, marks it safe, or moves it to the tray. The word model, Protect cutoff (0.41679885768952957), built-in review guards and exact-text overrides stay fixed. No training or threshold selection is part of this comparison.

A distinct message qualifies only when its normalized, ordered tokens exactly match a previous spam correction from the same simulated user. Normalize case and Unicode (NFKC), replace URLs, email addresses and numbers with typed placeholders, and ignore punctuation when tokenizing. Require six real word tokens including four different words; placeholders do not count. The exact text override always wins. Removing a correction removes its influence, unless another active correction supports the same pattern. Matching never uses sender, source label or other users' corrections.

## Time, feedback and evidence

Process each source separately. Sort by source observation time. The timestamp of row `floor(0.70 * N)` (zero-based) starts the final period; put every row at that boundary in the final period. Score a whole timestamp group before exposing any of its feedback. In the earlier period only, take up to three distinct source-positive texts per recipient that the baseline called legitimate. Give both arms exactly those corrections in the same order. Freeze the correction history for the entire final period. This favorable, simulated feedback policy measures what the rule could do with accurate input. It cannot establish who would actually notice, correct or undo a miss.

Report exact repeats, different texts in a previously observed recipient/template family, and previously unseen recipient families separately. Also reserve and report later families absent from the **entire** earlier period. Families are wording proxies for campaigns. Report donor and family counts and cold starts. Preserve input text distinctions before checking exact equality. Do not infer scam status from the presence of a link, keywords, an institution's name or a user's preference.

The primary two-class comparison uses dated, received ExAIS messages with donor identifiers and their original ham/spam labels. Here “spam” includes unwanted messages without verified fraud. Use a separate dated source of reported phishing for scam outcomes. A research feed without owner histories is a pooled stress test. Genuine issuer templates are independent wording controls when actual delivery dates or recipients are unknown. Do not combine these denominators or manufacture timestamps. No raw bodies, senders, person-level histories or contact strings belong in Git.

## What would earn release

Compute paired changes among later, non-exact messages. Report numerator and denominator in both arms. An *unwarned miss* is a source-positive SMS given a legitimate verdict. A spam verdict counts as detection; human review is a third outcome. Count source-negative SMS flagged, source-negative SMS sent to review, and reviews among all messages. Report strict errors fixed or introduced separately from moves into review.

All the following must hold:

1. At least two fewer unwarned misses per 100 positives, with a 95% paired interval excluding zero improvement. Require supporting evidence on reported scams as well as the primary two-class spam proxy.
2. No new false spam flags. At most one additional review per 100 legitimate texts and at most two per 100 messages overall. The upper paired 95% bounds must fit those review budgets.
3. Direction of benefit must survive exclusion of exact repeats. Report the result for globally unseen families even if the rule cannot help there. A claim of personal benefit also needs real observed user feedback on subsequent messages; a simulated replay alone cannot authorize rollout.

These are product trade-offs selected for this experiment. Someone using a second-look tool should see a meaningful decrease in false reassurance without repeatedly having to clear ordinary notifications. The limits have not been validated with consumers. Use 2,000 fixed-seed paired bootstrap draws clustered by template family, show small denominators, and flag zero-event intervals and dependence within donors. A zero-width resampling interval is not a population safety bound. Insufficient evidence or a failed gate means keep the current product. Changing these rules requires a new evaluation.
