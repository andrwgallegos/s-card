# S-CARD

S-CARD helps someone decide what to do with a suspicious text. Paste an English SMS to see a verdict and the words that influenced it. The checker runs in the browser. A separate public Explorer lets a visitor search historical messages, read the original quotation, and compare the source label with a Spark prediction.

Built by **Andrew Gallegos Garcia, Connor Kelly, Rithvik Gottumukkala, Smriti Bhemireddy, and Dash Doubleday** for UNC Charlotte’s Databases and Cloud for AI course, Group 7.

**Does a correction help with the next text?** A proposed local reminder changed no verdicts in 1,651 later messages. S-CARD still applies a correction to the exact text you marked. [Read the study, release decision and reproduction command](docs/feedback/replay.md)

## Try the demo

From the project folder, start the two web services with Docker Compose. The first build downloads Docker images and Python packages. All models and public data used by the default demo are included.

```sh
docker compose up -d --build --wait
```

Open [Presentation on this computer](http://127.0.0.1:8680/#presentation).

1. Choose **Prize offer**, or paste a message and choose **Check message**. The result highlights the wording that influenced the decision. **Get a second opinion** compares it with a character-based reader.
2. Choose **Run ringtone demo**. The app searches the public SMS collection for a separate, editable topic. Only the public topic goes to the search service.
3. Choose **Open source**, then **Compare with Spark**. The comparison shows what the source message said, how the dataset labeled it, and what Spark predicted for that same record.

To stop the local demo, run `docker compose down`. The [deployment guide](DEPLOYMENT.md) covers Python-only startup, phone access, sample presenter notes, and the optional pgvector, Ollama and Spark services.

[Watch the recorded 25-second walkthrough](evidence/sprint5/ringtone-demo.mp4) · [Desktop preview](evidence/showcase/visitor-desktop.webp) · [Phone preview](evidence/showcase/visitor-phone.webp)

## What the team measured

| Check | Recorded result |
| --- | --- |
| Private checker, public search and recovery | Six automated scenarios passed on the local bundled deployment, including a missing-evidence question and a source lookup that succeeded on retry. [Browser run](evidence/sprint5/browser-run.json) |
| Search through Spark comparison | In 20 repeats on the same local browser session, half the workflows completed within 132.0 ms and 95% within 146.9 ms. [Test conditions](docs/sprint5/SHOWCASE.md) |
| Spark spam classification | On 1,032 historical test messages, the model flagged 111 of 128 spam texts and 1 of 904 legitimate texts. [Spark results](frontend/public/spark-results.json) |

The default public search ranks historical training excerpts and returns direct quotations. The optional neural deployment uses pgvector and Ollama for retrieval and excerpt selection. Spark trains offline and the browser runs its fitted model when you compare a public source. The everyday message checker uses a separate classifier.

## Showcase materials

[Print poster](docs/sprint5/Team7_Poster.pdf) · [Editable poster](docs/sprint5/Team7_Poster.pptx) · [Sprint 5 report](docs/sprint5/Team7_Sprint5_Report.docx) · [Architecture, request flow and evaluation](docs/sprint5/SHOWCASE.md)

The submitted poster’s QR code points to the team’s original GitHub Classroom repository, which may require course access. The public project entry point is this README on the `main` branch of `andrwgallegos/s-card`. The reports and poster retain their original team credits.

## Evidence and reports

| Material | Location |
| --- | --- |
| Revised Sprint 3 report | [Sprint 3 report](docs/SCARD_Sprint3_Report.docx) |
| Revised Sprint 4 report | [Sprint 4 report](project_docs/sprint4/Sprint4_Project_Report_Group7.docx) |
| Optional character-model comparison | [Historical test](evidence/showcase/character-v1.json) · [Combined reading and review counts](frontend/public/agreement-evaluation-v1.json) · [Later phishing sample](frontend/public/character-gateway-v1.json) · [Rebuild the model](ml/train_character.py) |
| Retraining with additional public data | [Training and reproduction](ml/candidates/README.md) · [Held-out Nigerian SMS](evidence/showcase/character-transfer-exais-v2.json) · [Login.gov notification templates](evidence/showcase/login-gov-templates.json) |
| Live LLM and vector search | [Browser capture](evidence/showcase/live_neural_explorer.png) and [run record](evidence/showcase/neural_validation.json) |
| November follow-up checks | [Showcase evidence](evidence/showcase/) |
| Original Sprint 3 experiment | [Eight matched runs](evidence/sprint3/20261107T092912Z-d8d623b1/summary.md) and [live demo captures](evidence/explorer/live/) |
| Original Sprint 4 experiment | [Spark run and SQL outputs](evidence/sprint4/20261115T023204Z/summary.md) |
| Dataset and model release | [Data provenance](DATA_PROVENANCE.md), [public manifest](data/processed/manifest.json), [prepared corpus](data/processed/explorer/) |

The corpus consists of historical SMS messages. A cited excerpt shows what a particular message said. Estimating how often a scam occurs today requires representative current data.

The team trained a new character reader with 12,118 additional examples. On an independent Nigerian university sample, it caught 69 more spam texts and wrongly flagged 132 more ordinary messages than the live second reader. The candidate is available for offline evaluation. Visitors still receive the word-model verdict first and can request the previously evaluated character reader. [Results and data sources](DATA_PROVENANCE.md#training-with-additional-public-messages)
