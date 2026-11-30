# Public data provenance

Source: Almeida and Gomez Hidalgo, UCI SMS Spam Collection. Dataset page: https://archive.ics.uci.edu/dataset/228/sms+spam+collection. Direct archive: https://archive.ics.uci.edu/static/public/228/sms+spam+collection.zip. Retrieved October 21, 2026.

Citation: Almeida, T. A., Gomez Hidalgo, J. M., and Yamakami, A. (2011). Contributions to the study of SMS spam filtering: New collection and results. Proceedings of the ACM Symposium on Document Engineering. Dataset DOI: https://doi.org/10.24432/C5CC84.

The original `data/raw/readme` is retained unchanged, including its attribution and terms. UCI currently identifies the dataset as CC BY 4.0. Preserve the citation and original readme when sharing this classroom package. No corpus contributors or researchers have been contacted by this application.

The downloaded text contains 5,574 labeled rows. Lowercasing and whitespace normalization identify 415 duplicate rows, leaving 5,159 unique messages, including 4,517 ham and 642 spam. The raw artifact and exported model have SHA-256 digests in `data/processed/manifest.json`.

Split: 3,095 train, 1,032 validation, 1,032 test, stratified by class with seed 42 after normalized deduplication. The training split alone determines vocabulary, IDF and model coefficients. Validation alone determines the two thresholds. No evaluation feedback enters the training set.

Sprint 1 described an 8,361-message combined SMS/email preparation. Those actual cleaned exports were not attached. This implementation uses a fresh SMS-only reproduction, so counts and results cannot be presented as verification of the earlier combined dataset. SpamAssassin email import and separate email evaluation remain future work.

Historical SMS differs from modern messages, financial alerts, email and multilingual conversations. Exact normalized duplicates are separated correctly, but semantically similar campaigns may remain across partitions. The model predicts the corpus label spam/ham; it does not establish phishing, malware, fraud or sender authenticity. Scores are not calibrated probabilities of harm.

## External phishing check

Nahapetyan et al. released public gateway messages for *On SMS Phishing Tactics and Infrastructure* (IEEE Symposium on Security and Privacy, 2024). We used the message text field and observation time from the pinned release. Source messages and destination numbers are excluded from this project. [Study](https://robocall.science/publication/sp24/) · [Source repository](https://github.com/wspr-ncsu/sms-phishing/tree/a4f18cedc9909cbf8234eea3c2028080a1e95cd4).

The release has 68,029 observations dated 2022–23. Lowercasing and collapsing whitespace produced 28,749 eligible distinct texts. None exactly matched normalized text in the UCI registry. We sorted the SHA-256 identifiers and scored the first 1,024 before making any use of those results. The sample includes all source languages. Similar wording from one campaign can still appear multiple times. Because the source contains known phishing only, the comparison measures the share flagged on this sample. It cannot estimate a false-alarm rate, precision, or the prevalence of phishing in ordinary inboxes. The classifier is trained for the broader spam label. [Aggregate results](evidence/showcase/gateway_holdout.json).

To reproduce, download the authors’ pinned CSV into a working directory outside the checkout. The script checks its SHA-256 before loading it. Node runs the same classifier as the browser. The optional Spark argument loads a fitted PipelineModel from an existing Sprint 4 run.

```sh
python3 evaluation/gateway_holdout.py /path/to/phishing_messages.csv --output /tmp/browser-holdout.json
# On Sprint 4, replace RUN_ID with the saved training run.
spark-submit --master 'local[2]' evaluation/gateway_holdout.py /path/to/phishing_messages.csv \
  --spark-model data/lake/RUN_ID/model/spark_lr_v2 --output /tmp/full-holdout.json
```

## Optional character-pattern comparison

The second reader uses 5,000 short character sequences from the same UCI training split. For example, “prize” and “prizes” share the sequence “rize”. A visitor can compare this reading with the main word-based verdict. Both readers run on the visitor’s device. A correction can change the main checker's decision for that exact message. Visitor input never updates the comparison weights. [Character n-grams in scikit-learn](https://scikit-learn.org/stable/modules/feature_extraction.html#common-vectorizer-usage)

A logistic regression model learned the character weights from 3,095 public training messages. Two regularization settings were compared on 1,032 validation messages. Each profile had the same validation false-alarm allowance as its word-based counterpart. Both selected the same character cutoff. We then froze it and checked the remaining 1,032 messages. The browser asks for human review on number-only input, input with insufficient recognizable patterns and input beyond the supported length.

| Result on the historical test split | Word reader, protect profile | Character reader |
| --- | ---: | ---: |
| Spam flagged out of 128 | 111 | 116 |
| Legitimate messages flagged out of 904 | 5 | 9 |

The character reader sent one other legitimate message to review. On the 128 spam messages, both readers flagged 109, the character reader alone flagged seven, and the word reader alone flagged two. Ten passed through both. On six legitimate messages, only the character reader raised a flag. The test did not measure sender identity, current campaign coverage or performance on a representative modern inbox. [Aggregate counts, training settings and artifact checksum](evidence/showcase/character-v1.json)

To reproduce with the project's ML dependencies and Node installed, run the following from the checkout. The training script checks the pinned public split and verifies Python and JavaScript decisions for all 5,159 messages.

```sh
python ml/train_character.py --validate-only
python ml/train_character.py
node tests/character_inference.mjs
```

For the separate external comparison, use the authors' original CSV outside the checkout. The command checks its checksum and reproduces the historical word-reader counts on precisely the same 1,024 research examples. Its output reports how often each reader flags known phishing in that sample. Measuring a modern false-alarm rate also requires a labeled set of legitimate messages.

```sh
python evaluation/character_gateway.py /path/to/phishing_messages.csv --output /tmp/character-gateway-v1.json
```

On the 1,024 known phishing messages collected in 2022–23, the character reader flagged 948. The word reader flagged 531 with the protective setting and 945 with the more sensitive setting. The benchmark verified the source checksum, the sample identifiers and the original word-model counts before recording the new comparison. This sample has no legitimate messages, so it cannot measure how many ordinary texts each reader would flag today. [Recorded counts](frontend/public/character-gateway-v1.json) · [GitHub Actions run](https://github.com/UNCC-ITCS-AI-DB-Cloud-Fall2026/itai-databases-and-cloud-for-ai-team-project-spring-3-group-6/actions/runs/46344556376)

## When the readers disagree

The optional comparison accepts a spam or legitimate label only when both fitted readers give it. A disagreement, or a reader that lacks enough context, sends the comparison to human review. A saved personal correction still belongs to the user. It does not count as a model vote. No additional threshold or weight was fitted for this rule.

We measured both **coverage** (messages that received a label divided by all messages) and **error among resolved messages** (wrong labels divided by messages given a label). This lets someone see the extra work passed to a person. Research on selective prediction uses a risk–coverage trade-off to evaluate abstention. [Geifman and El-Yaniv, ICML 2019](https://proceedings.mlr.press/v97/geifman19a.html)

| Historical test, Protect setting | Assigned a label | Referred for review | Wrong among assigned labels |
| --- | ---: | ---: | ---: |
| Word reader | 1,030/1,032 | 2 | 22/1,030 (2.14%) |
| Character reader | 1,031/1,032 | 1 | 21/1,031 (2.04%) |
| Agreement check | 1,013/1,032 | 19 | 13/1,013 (1.28%) |

The agreement check flagged 109 of 128 spam messages and sent nine others to review. Both readers treated the remaining ten as legitimate. Of 904 legitimate messages, three were flagged, ten went to review and 891 received a legitimate label. On the validation split, the check referred 21 of 1,032 messages and made five errors among the remaining 1,011. The models share a training corpus. The test split has been examined in previous releases, so these comparisons need replication on new data. [Validation, test and scenario results](frontend/public/agreement-evaluation-v1.json)

Both readers treated the project's short, hypothetical redelivery fee, unpaid toll and task-job messages as legitimate, even though the assumed senders were impersonators. A casual dinner invitation raised the same issue: its wording did not reveal the sender. These eight authored probes illustrate failure modes. The later gateway sample measures outcomes on actual known phishing texts. Neither dataset supplies a representative modern legitimate inbox. The FTC recommends using an independently known company number or website when checking an unexpected request. [FTC consumer guidance](https://consumer.ftc.gov/articles/how-recognize-and-report-spam-text-messages) · [FTC text scam categories](https://www.ftc.gov/news-events/data-visualizations/data-spotlight/2025/04/top-text-scams-2024)

Run `node evaluation/agreement.mjs --verify` to compare the published outcomes with both live browser scorers. To measure the same agreement rule on the pinned external sample, add `--agreement-output /tmp/agreement-gateway-v1.json` to the external comparison command above. Both evaluations output counts and omit raw message text.

On the pinned later sample of 1,024 known phishing texts, the agreement check with Protect flagged 525, sent 430 to review and treated 69 as legitimate. With Catch more it flagged 918, sent 58 to review and treated 48 as legitimate. These are counts for phishing cases. A representative inbox with legitimate messages is needed to measure the review workload users would actually face. [Recorded external agreement results](frontend/public/agreement-gateway-v1.json)

## Training with additional public messages

The transfer candidate fitted new logistic-regression weights and inverse document frequencies for the same 5,000 character features used by the live second reader. It trained on **15,213 examples**, including the original 3,095 UCI training messages. No visitor texts or corrections entered the experiment. The public Explorer still retrieves from the historical UCI training corpus.

| Additional source | Used for training | What the label means |
| --- | ---: | --- |
| Agarwal, Papasavva, Suarez-Tangil and Vasek, IMC 2025 | 8,689 | English-language public reports of SMS phishing. The authors released the material under CC BY 4.0. [Paper and data](https://github.com/reportsmishing/Smishing-Dataset-IMC25/tree/a6175560b57387199871e51fbef6bc523d2516b4) |
| Mishra and Soni, 2022 | 429 | 166 spam or smishing and 263 legitimate examples. Many original records match UCI. This count includes only retained training families. © Sandhya Mishra and Devpriya Soni, CC BY 4.0. [Dataset](https://doi.org/10.17632/f45bkkt8pr.1) |
| Chen and Kan, NUS SMS Corpus | 3,000 | People contributed their own sent texts. These were a lower-weight signal for ordinary conversation. The corpus has no individual spam labels. [Paper](https://doi.org/10.1007/s10579-012-9197-9) · [March 2015 English release](https://github.com/kite1988/nus-sms-corpus/tree/bf0a365170d324e61e4025edf363d400f1edd1a6) |

The preparation code masked common contact and link formats, grouped similar text templates across sources, and excluded families shared with UCI or the reserved gateway sample before assigning the additional labeled data to training, validation and test. Proxy examples entered training only. The original UCI splits remain as published. The model comparison used the same messages and the same profile name for both readers, with each reader's own validation-selected cutoff. [CC BY 4.0 terms](https://creativecommons.org/licenses/by/4.0/) · [Preparation and training instructions](ml/candidates/README.md)

| Protect setting, held-out or external examples | Current character reader | Transfer candidate |
| --- | ---: | ---: |
| IMC reported phishing flagged | 860 / 1,782 | 1,604 / 1,782 |
| Nigerian university SMS, spam flagged | 731 / 1,260 | 800 / 1,260 |
| Nigerian university SMS, legitimate texts flagged | 442 / 2,050 | 574 / 2,050 |
| Financial scam messages flagged | 136 / 244 | 237 / 244 |
| Financial messages labeled legitimate but flagged | 99 / 165 | 136 / 165 |
| Official Login.gov notifications wrongly flagged | 0 / 12 | 12 / 12 |

The candidate remains offline. Catching more reported phishing came at a cost for people receiving genuine account and financial messages. The ExAIS evaluation uses labeled texts from 20 contributors in one Nigerian university community during 2010–16. Ahmed and Islam's 2025 source mixes SMS, email and chat without a channel label. The financial check used Latin-script examples and excluded overlapping families. The Login.gov check counted each distinct English template once with its placeholders intact. None measures the false-alarm rate of a present-day US inbox. The model and aggregate evaluations are available in the repository. The external message bodies, sender metadata and template-exclusion files stay outside the release.

[ExAIS source and consent statement](https://github.com/AbayomiAlli/SMS-Spam-Dataset/tree/228408132fe5ab4edd884e8111c693bc1eabe385) · [ExAIS outcomes](evidence/showcase/character-transfer-exais-v2.json) · [Ahmed and Islam, 2025, CC BY 4.0](https://doi.org/10.17632/znsk27yk3h.2) · [Financial outcomes](evidence/showcase/financial-transfer-v2.json) · [GSA source and methods](evidence/showcase/login-gov-templates.json) · [Independent gateway outcomes](evidence/showcase/character-transfer-gateway-v2.json)
