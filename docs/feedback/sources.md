# SMS sources and the postal delivery check

## What was measured

| Source | Records used | Meaning of the reference label and date |
| --- | ---: | --- |
| ExAIS, Federal University of Agriculture, Abeokuta, Nigeria | 4,184 incoming SMS from 20 numbered donor files. 2,163 labeled spam, 2,021 labeled ham. June 2010 to February 2016. | The published files supply the classifications and local receipt minute. The authors obtained consent for SMS spam-detection research from students, faculty and staff aged 20–50. They do not document a verified sending party or a personal correction for each row. |
| Agarwal, Papasavva, Suarez-Tangil and Vasek, IMC 2025 | 1,308 English reports with a usable date, including 1,115 labeled banking and 193 labeled delivery. February 2016 to February 2024. | The authors categorized public smishing reports and extracted message text and timestamps, including from screenshots. These are reported suspected scams. Some extracted dates precede the authors' stated forum collection period. Use calendar-day ordering only. The public data do not identify the real recipients. |
| USPS Text Tracking FAQs | Four different notification examples published by USPS | The publisher establishes that the wording is used as an example of its service. No actual receipt time or subscriber identity accompanies these examples. They are independent controls outside both chronological replays. |

ExAIS preserves real message order within recipient exports. The study supplies the corrections. One donor's spam/ham label, a confirmed impersonation, and a person's decision to hide a message answer different questions. IMC reports are combined into one hypothetical inbox to test whether patterns could recur under favorable conditions. It has no denominator for ordinary messages. Neither series represents a current US consumer inbox. The older offline character-model study used both data sources. The shipped word model and experimental feedback rule have no trained weights from either one. [ExAIS source and consent](https://github.com/AbayomiAlli/SMS-Spam-Dataset/tree/228408132fe5ab4edd884e8111c693bc1eabe385) · [IMC source, label definitions and CC BY 4.0 license](https://github.com/reportsmishing/Smishing-Dataset-IMC25/tree/a6175560b57387199871e51fbef6bc523d2516b4) · [IMC paper and timestamp collection method](https://doi.org/10.1145/3730567.3764431) · [USPS examples](https://www.usps.com/sms-tracking/)

### Selection and chronology

- **ExAIS.** Of 5,240 archive rows, 1,045 were outgoing, one incoming row lacked a valid date, two contained no usable wording or exceeded the UI limit, and eight belonged to wording families also present in UCI. The two export files with dates such as month/day use that format throughout. In each of the other 18 files, dates with the first number above 12 establish day/month order. CSV bodies sometimes span several comma-separated cells. The reader rejoins the body cells and excludes an extra annotation column in export 2. Sender details, contacts and device fields never enter the classifier.
- **IMC.** Start with 33,869 archive rows. Exclude 21,698 outside English banking or delivery reports and 10,862 without a usable absolute date. Accept an ISO calendar date or a spelled-out English month with a four-digit year. Discard relative times such as “yesterday,” ambiguous numeric dates and time-only strings. One more row had no usable wording or exceeded the UI length. Use the original released English field, including any publisher redactions.
- **Same input in both arms.** The local scorer reads the released message body. No extra contact masking is applied before inference because it could change how the deployed model scores the text or make genuinely different messages identical. The script writes the event file outside the checkout with owner-only permissions. Source archive checksums are pinned. Only aggregate evidence and paraphrases are included here.
- **Wording families.** Reuse the project's word-trigram Jaccard threshold of 0.75, with connected components after normalizing contacts, numbers, letter case and punctuation. Remove families linked to any UCI split. This is a proxy for campaign identity. Family labels are used for overlap screening and analysis only. The rule that makes a prediction never reads this grouping. The final periods start on July 29, 2014 at 11:57 local time (ExAIS) and March 19, 2022 (IMC). All records tied at the cutoff enter the final period.
- **Repeated records.** ExAIS contains 51 additional records with the same body, recipient file and minute. Another 74 body/minute combinations each occur in two different recipient files. IMC includes 82 extra reports with the same body and date. These counts may include duplicated exports or reports. The replay retains recorded arrivals; its paired counts and intervals should not be interpreted as independent people, campaigns or attacks.

## A delivery notice and its look-alikes

Give both configurations one simulated correction on an earlier report impersonating USPS. The earlier example describes an urgent package notice. Select the first explicitly USPS-branded IMC delivery report in the earlier period and the first distinct one in the final period, ordered by date and content hash before running either scorer. Then run the later report and four independent official controls through the same two configurations at the Protect cutoff.

| Reference case (paraphrased) | Baseline with exact correction | Experimental feedback rule |
| --- | --- | --- |
| April 14, 2022 reported impersonation. It says a scheduled delivery changed and asks the recipient to confirm. | Looks legitimate | Looks legitimate |
| Official pickup notification | Likely spam | Likely spam |
| Official expected-delivery notification | Likely spam | Likely spam |
| Official alert-preference update | Looks legitimate | Looks legitimate |
| Official delivery-exception subscription confirmation | Looks legitimate | Looks legitimate |

The false reassurance on the later report survived the October 1, 2020 correction: the two reports used different word sequences. Both configurations also flagged two of four official examples. Those four counts are a test of these specific published wordings, not an inbox false-alarm estimate. Even an exact wording match cannot establish who sent a text to a particular recipient. [USPS service documentation](https://www.usps.com/sms-tracking/)

## Reproduce the inputs

Use Python 3.12 with the repository's `requirements-ml.txt` and Node 22 or later. From the repository root, download the two pinned research archives into a fresh private temporary folder. Only the independent postal control needs the current USPS FAQ. That parser checks hashes of the four message examples; a changed example fails explicitly. The public source data are held outside Git and the outputs include full message bodies. Remove the temporary folder when finished.

```sh
study_dir=$(mktemp -d)
curl -fLsS 'https://raw.githubusercontent.com/AbayomiAlli/SMS-Spam-Dataset/228408132fe5ab4edd884e8111c693bc1eabe385/ExAIS_SMS%20Spam%20Dataset.zip' -o "$study_dir/exais.zip"
curl -fLsS 'https://raw.githubusercontent.com/reportsmishing/Smishing-Dataset-IMC25/a6175560b57387199871e51fbef6bc523d2516b4/dataset/final_dataset_output.csv' -o "$study_dir/imc25.csv"
curl -fLsS 'https://www.usps.com/sms-tracking/' -o "$study_dir/usps.html"
python evaluation/feedback_data.py --sources "$study_dir" --usps "$study_dir/usps.html" --output-dir "$study_dir"
node evaluation/feedback_delivery.mjs "$study_dir/delivery-controls.jsonl"
```

The chronological replay consumes `$study_dir/events.jsonl`. The delivery check uses the separate controls file and never contributes examples to the replay.
