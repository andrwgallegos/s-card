# A second look at one SMS

**What ran.** The shipped web checker ran against its real bundled API in Chromium 153.0.8010.0. Playwright emulated a Google Pixel 7 touch viewport (412 × 839 CSS pixels). The browser portion used an actual clipboard paste and touch activation. A physical Pixel, Google Messages, the Android keyboard and a first-time participant were unavailable. The native handoff below is a documented route. End-to-end performance on a handset and user comprehension remain open.

## From Google Messages to a decision

Start in an open Google Messages conversation with a synthetic prize text. On a Pixel 7, touch and hold the message and choose **Copy**. Switch to Chrome with the S-CARD checker open, paste into **Message text**, and tap **Check message**. Google documents copying an entire message from its touch-and-hold menu. S-CARD's public checkout has no installed share target or SMS inbox connection. [Google Messages quick actions](https://support.google.com/messages/answer/17499346?hl=en) · [Chrome share-target requirements](https://developer.chrome.com/docs/capabilities/web-apis/web-share-target)

Counting a switch to the already-open checker as one action, the copy route has six actions to the verdict (hold message, Copy, switch app, hold text field, Paste, Check). A correction and its removal each add one tap. Scrolling and keyboard dismissal depend on the phone and are excluded. This is an interaction count from the documented route, not a measured handset time. The feedback experiment uses this same entry point and correction button. Estimated entry actions saved relative to copy and paste: **zero**. There is no native detector comparison.

## What the browser showed

On the default **Protect** setting, the synthetic prize message received **Likely spam**. Checking moved focus to the result. Three phrases were visible with the verdict: “Call now,” “claim your reward,” and “won a FREE cash prize.” No expansion was required to see them.

One tap on **Mark as legitimate** changed the heading to **Looks legitimate** and confirmed **Saved. 1 correction.** The explanation attributed the choice to the user's correction. On reload, checking the same text used the correction again. Adding just an exclamation point produced the original model verdict. Returning to the exact text and tapping **Remove correction** restored **Likely spam**. This exercises a preference about one text. Nothing in the correction checks who sent the SMS.

The baseline stores the exact text and label in this browser profile's IndexedDB only when the user saves the correction. The unchanged word scorer still computed its original score. The stored choice supplied the displayed verdict until removed. [User action](../../frontend/app.mjs) · [Saved data](../../frontend/store.mjs) · [Decision logic](../../frontend/scorer.mjs)

| Browser observation | Standard font | Double-size font |
| --- | ---: | ---: |
| Renderer default font size | 16 px | 32 px |
| Computed SMS editor font size | 17.28 px | 34.56 px |
| Viewport and document width | 412 / 412 px | 412 / 412 px |
| Requests while checking, correcting and removing | 0 | 0 |
| HTTP requests across the entire run, including reload | 30 | 30 |
| Requests containing the synthetic marker | 0 | 0 |

At both sizes, the editor, verdict, explanation, evidence and active controls stayed within the page width. The layout check and touch workflow ran before and after applying the correction. Vertical scrolling was allowed. These checks establish that the controls worked at the tested sizes. No participant was observed reading the evidence or interpreting “Looks legitimate.”

The trace inspected browser request URLs, headers and bodies for a unique synthetic marker and counted WebSocket connections (zero). It covered the private checker, a page reload, an edited message, and exit. It does not measure the messaging app, OS clipboard, keyboards, browser extensions, or a person's real inbox. The public Explorer is a separate service for explicitly public topics.

## Repeat the check

Run the site locally using the [deployment guide](../../DEPLOYMENT.md). With the default site listening on port 8680, run the following in the repository root:

```sh
npm ci --ignore-scripts --no-audit --no-fund
npx playwright install chromium
node evaluation/feedback_phone.mjs
```

Set `APP_URL` if the local server uses another port. Set `CHROMIUM_EXECUTABLE_PATH` to test a specific installed Chromium executable. The command uses fresh browser contexts, prints the observed aggregate results, and exits unsuccessfully if the checks fail. Asset request totals can vary with the serving environment. [Recorded output](phone-results.json)
