# Human check of S-CARD

## Open the application

From this branch's repository folder, start Docker Desktop and run the following in Terminal.

```sh
docker compose up -d --build --wait
python3 scripts/check_running_app.py
open http://localhost:8680
```

The last command opens the app on a Mac. On other systems, open [the message checker](http://localhost:8680/) in a browser. The default configuration runs the checker, public search and SQL without a model download. The [deployment guide](../DEPLOYMENT.md) also has a Python-only launch and the steps for enabling live Ollama and pgvector. If the app is already open, begin below.

## Walk through the professor’s examples

Use a fresh private window or browser profile for the correction test. It keeps the sample separate from your own saved messages.

| What to try | What to look for |
| --- | --- |
| In **Message checker**, choose **Prize offer** and click **Check message**. | **Likely spam** appears with highlighted words from the sample. Can you tell why it was flagged before opening **Technical details**? |
| Enter `Your order is ready.` exactly, choose **Protect important messages**, and check it. Then select **Catch more spam**. | The verdict changes from **Looks legitimate** to **Likely spam** as soon as you switch. The model score is the same under both preferences. |
| Return to **Prize offer**, check it, and click **Mark as legitimate**. Click **Set aside**, refresh, open **Set-aside messages** and use **Restore**. Set it aside once more, choose **Delete**, then **Undo delete**. | The app confirms the correction. Refresh preserves the saved item, Restore puts its text back in the editor, and Undo delete returns the saved row. The correction applies to this exact text until you select **Remove correction**. |
| Open **Public examples**, select **Ringtone offers**, leave **Direct quotations** selected, and click **Search public examples**. Follow the source link next to a quotation. | Three public training records are available. The focused source card contains the quoted wording. Read the displayed retrieval method. |
| Enter `What percentage of all modern SMS scams use prizes?` and search. | The app displays **Insufficient evidence** and explains why historical examples cannot establish the percentage. |
| With the neural services enabled, choose **Prize offers**. Open **Search settings**, choose **Ask the language model (RAG)** and select **Few-shot**. Search again. | **Model-selected quotations** identifies an actual model response. Follow its source link. A warning about a scam must retain its meaning. If the page says it is showing direct quotations after a model timeout, record that as a fallback. |
| Open [the public database questions](http://localhost:8680/#database), choose the profile comparison, and run the query. | **Inspect result rows** shows both profiles. **View executed SQL** shows the query, and the page identifies the database used. |
| In [Spark test results](http://localhost:8680/#spark), choose **Digits only** and click **Run Spark model**. Repeat with **Service notice**. | Both show **Review**. Open **Raw Spark prediction** to see **spam (0.929)** for `645` and **legitimate (0.064)** for the PREMIER notice. The page explains why each result needs a person. |

Open **Help** and search for `citation`. Press Escape to return to the control you were using.

At 100% zoom, read the reasons without opening the details. Use Tab and Enter to follow a citation, then narrow the window and try it again. If something is unclear or missing, record the page, exact input, filtering preference or evidence-selection setting, the displayed result, and what you expected. Use public examples when sharing a screenshot.
