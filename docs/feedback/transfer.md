# What the larger training set changed

We rebuilt the offline transfer model from the pinned inputs at S-CARD commit `24d6070`. Its weights and training report matched the shipped artifacts byte for byte. We also reproduced the ExAIS, gateway, financial and Login.gov reports byte for byte. The table compares the two character readers at their own frozen **Protect** cutoffs. The everyday checker uses a separate word model.

| Source and original label | Messages | Flagged by shipped character reader | Flagged by offline transfer reader |
| --- | ---: | ---: | ---: |
| IMC smishing reports, held-out families | 1,782 | 860 | 1,604 |
| Public gateway phishing, 2022–23 | 1,024 | 948 | 981 |
| Nigerian university SMS, labeled spam | 1,260 | 731 | 800 |
| Nigerian university SMS, labeled ordinary | 2,050 | 442 | 574 |
| Financial messages, labeled scam | 244 | 136 | 237 |
| Financial messages, labeled ordinary | 165 | 99 | 136 |
| Official Login.gov SMS templates | 12 | 0 | 12 |

The Nigerian counts reveal errors in both directions. On spam, the transfer reader caught 95 the shipped reader missed and missed 26 it had caught. On ordinary messages, it introduced 168 false alarms and cleared 36. Both readers sent the same four spam and three ordinary messages to review. The gateway has only phishing examples. The financial source mixes SMS, email and chat. The Login.gov templates are genuine by publisher provenance and contain unfilled variables. These samples cannot establish the frequency of mistakes in a present-day inbox. [Source definitions and labels](../../DATA_PROVENANCE.md) · [ExAIS paired counts](../../evidence/showcase/character-transfer-exais-v2.json)

## Three disagreements

These paraphrases were selected after scoring to explain the trade-off. They motivate the personalization experiment. Gateway numbers are one-based positions in the existing deterministic sample. Its researchers labeled the messages as phishing. We did not independently verify a sender or transaction.

| Source and paraphrased case | Shipped word reader | Shipped character reader | Transfer reader |
| --- | --- | --- | --- |
| Gateway #812. A delivery notice demands a small shipping payment to prevent return of a parcel. | Legitimate | Legitimate | Spam |
| Gateway #472. A Spanish message tells a seller to confirm a sale to receive payment. This illustrates a limit outside S-CARD's English target. | Legitimate | Spam | Legitimate |
| Login.gov `account_recovery_notice`. An official notification acknowledges an account recovery request and directs the recipient to check their email. | Legitimate | Legitimate | Spam |

The parcel case gives a reason to test whether a previous correction could help someone recognize a repeated request. The recovery case gives a reason to limit its reach. A prior complaint about one suspicious message cannot establish that a different account or delivery notification came from an impersonator.

## Reproduce

Follow the [source downloads, environment and byte-comparison commands](../../ml/candidates/README.md). For the three cases, use the same `gateway.csv`, install the repository's Node dependencies and fetch the pinned public GSA locale. Run from the project root. The command checks both source files and prints only model decisions.

```sh
curl -fLsS 'https://raw.githubusercontent.com/GSA-TTS/identity-idp/811bf0510b7d3da9006c9f8ecb76294557d35622/config/locales/telephony/en.yml' -o "$study_dir/login-gov-en.yml"
python evaluation/feedback-prior.py "$study_dir/gateway.csv" "$study_dir/login-gov-en.yml"
```
