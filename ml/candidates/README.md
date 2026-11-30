# Character-reader transfer study

The candidate stays offline. It detected more reported scam texts, but also flagged many ordinary financial and authentication messages. The private checker and its optional second opinion still use the original released models. The model in this folder can be evaluated without running the website.

## What changed

The study held the classifier architecture fixed. Both character readers use 5,000 three- to five-character features, binary TF–IDF and logistic regression. The candidate keeps the original vocabulary, learns new document frequencies and coefficients, and masks contact patterns and publisher placeholders before scoring. No new feature names or source messages enter the export. The checked-in candidate is 156,022 bytes. The JavaScript evaluator and Python reference agreed on all 11,522 profile decisions across the validation and test messages.

| Source | Training records used | Meaning |
| --- | ---: | --- |
| UCI SMS Spam Collection | 3,095 | The original frozen training split. The original validation and test assignments were preserved. |
| IMC 2025 smishing reports | 8,689 | One reported English scam/spam example per retained training family. This source has no ordinary controls. |
| Mishra and Soni | 429 | 166 spam or smishing and 263 ordinary training examples after overlap and family screening. |
| NUS English SMS | 3,000 | Consented device-uploaded or exported sent SMS. Ordinary is a weak training assumption. These messages have no per-message spam annotations and supply no test labels. |

We grouped texts from all three supplemental files, the complete UCI release and the 1,024-message gateway benchmark. Grouping first normalized contacts, digits, case and punctuation. It then linked templates with word-trigram Jaccard similarity of at least 0.75 and grouped all connected matches. The pipeline excluded supplemental families connected to any UCI or gateway text. Families containing conflicting supervised labels were excluded. Each remaining family contributes one representative. A hash assigned supervised families to training, validation or test in approximate 70/15/15 proportions. The NUS-only representatives were sampled for training. Paraphrases and differences between collection methods can still affect the comparisons.

For each binary class, the total supplemental training weight was capped at the original UCI training count for that class. Each represented supplemental source received an equal share of that budget, with a maximum weight of one per example. The inverse document frequencies used all retained training examples. The solver and regularization were fixed in advance. Validation set the two cutoffs under the recorded false-alarm budgets. The final test messages, external outcome counts, and the official authentication templates played no part in fitting or selecting those cutoffs.

## Why the candidate stayed offline

The promotion check required the protective setting to catch at least the incumbent's historical validation total minus two, with at most one additional historical false alarm. On independent labeled ordinary traffic with at least 100 examples, either profile exceeding the incumbent’s false-alarm rate by more than two percentage points also blocks release. The candidate caught 123 of 129 historical validation spam messages against 126 for the incumbent, with four false alarms each. On independent labeled data both ordinary-message checks also exceeded the limit.

| Protective setting | Original character reader | Candidate |
| --- | ---: | ---: |
| Held-out IMC reports flagged | 860 / 1,782 | 1,604 / 1,782 |
| Historical UCI spam caught | 116 / 128 | 119 / 128 |
| Historical UCI ordinary messages flagged | 9 / 904 | 10 / 904 |
| Held-out Mishra spam caught | 31 / 31 | 30 / 31 |
| Held-out Mishra ordinary messages flagged | 2 / 50 | 2 / 50 |
| Independent ExAIS ordinary messages flagged | 442 / 2,050 | 574 / 2,050 |
| Independent financial ordinary messages flagged | 99 / 165 | 136 / 165 |
| Authentic Login.gov templates flagged | 0 / 12 | 12 / 12 |

The two character readers scored the same texts under each comparison. These counts describe the individual readers, before combining with the word model. Review is a separate outcome. For example, the candidate marked 1,604 IMC texts as spam, sent one for review and read 177 as ordinary. The financial source contains SMS, email and chat without a channel per row. Login.gov supplies template formats from one service, with their original placeholders. Neither study establishes an inbox-wide error rate.

[Training, validation and held-out counts](../../evidence/showcase/character-transfer-v2.json) · [Independent ExAIS](../../evidence/showcase/character-transfer-exais-v2.json) · [Independent financial sample](../../evidence/showcase/financial-transfer-v2.json) · [Authentication templates](../../evidence/showcase/login-gov-templates.json) · [Known phishing gateway](../../evidence/showcase/character-transfer-gateway-v2.json)

## Rebuild from the pinned sources

Run from the repository root using Python 3.12, Node 22 or later, curl and unzip. Place the inputs in a temporary directory outside the checkout. Use the repository's pinned Python dependencies for a byte comparison. The trainer verifies the source checksums. No raw research messages need to be committed or distributed to a browser.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-ml.txt
study_dir=$(mktemp -d)
export OPENBLAS_NUM_THREADS=1
curl -fLsS 'https://data.mendeley.com/public-files/datasets/f45bkkt8pr/files/edb361de-918d-469f-9106-e84823830665/file_downloaded' -o "$study_dir/mishra.zip"
unzip -p "$study_dir/mishra.zip" Dataset_5971.csv > "$study_dir/Mishra-Soni_5971.csv"
curl -fLsS 'https://raw.githubusercontent.com/reportsmishing/Smishing-Dataset-IMC25/a6175560b57387199871e51fbef6bc523d2516b4/dataset/final_dataset_output.csv' -o "$study_dir/imc25.csv"
curl -fLsS 'https://raw.githubusercontent.com/kite1988/nus-sms-corpus/bf0a365170d324e61e4025edf363d400f1edd1a6/smsCorpus_en_xml_2015.03.09_all.zip' -o "$study_dir/nus-sms-en-2015.xml.zip"
curl -fLsS 'https://raw.githubusercontent.com/wspr-ncsu/sms-phishing/a4f18cedc9909cbf8234eea3c2028080a1e95cd4/phishing_messages.csv' -o "$study_dir/gateway.csv"
python ml/train_transfer.py --sources "$study_dir" --output "$study_dir/run" --write-exclusion-keys "$study_dir/excluded.txt"
cmp "$study_dir/run/character-transfer-v2.json" ml/candidates/character-transfer-v2.json
cmp "$study_dir/run/comparison.json" evidence/showcase/character-transfer-v2.json
```

Running with `--validation-only` produces the same candidate while omitting test outcomes. The exclusion-key file contains normalized texts for independent overlap screening and should stay local. The two `cmp` commands exit successfully when the model and complete aggregate report each match byte for byte.

## Repeat the independent checks

```bash
curl -fLsS 'https://data.mendeley.com/public-files/datasets/znsk27yk3h/files/d8cdbed5-0c31-4010-82e7-ed432c4bc313/file_downloaded' -o "$study_dir/financial.csv"
curl -fLsS 'https://raw.githubusercontent.com/AbayomiAlli/SMS-Spam-Dataset/228408132fe5ab4edd884e8111c693bc1eabe385/ExAIS_SMS%20Spam%20Dataset.zip' -o "$study_dir/exais.zip"
python evaluation/financial_messages.py "$study_dir/financial.csv" "$study_dir/excluded.txt" --output "$study_dir/financial-result.json"
python evaluation/prepare_exais.py --sources "$study_dir" --output "$study_dir/exais-holdout.csv"
python evaluation/character_exais.py "$study_dir/exais-holdout.csv" --output "$study_dir/exais-result.json"
python evaluation/character_gateway.py "$study_dir/gateway.csv" --output "$study_dir/gateway-baseline.json" --candidate-output "$study_dir/gateway-result.json"
cmp "$study_dir/financial-result.json" evidence/showcase/financial-transfer-v2.json
cmp "$study_dir/exais-result.json" evidence/showcase/character-transfer-exais-v2.json
cmp "$study_dir/gateway-result.json" evidence/showcase/character-transfer-gateway-v2.json
npm ci --ignore-scripts --no-audit --no-fund
node evaluation/login_gov_templates.mjs > "$study_dir/login-gov-result.json"
cmp "$study_dir/login-gov-result.json" evidence/showcase/login-gov-templates.json
```

The original UCI release is already checked in. This project uses only the original English text and the source labels for the IMC and Mishra training inputs. The NUS parser uses collection metadata to choose authored English sent messages and discards it before fitting. No sender identifiers are features. See the project’s source and licensing record for attribution. [Data provenance](../../DATA_PROVENANCE.md)
