# Telegram Worker setup (phone-only)

1. Open the Cloudflare dashboard in your phone browser and create a Worker named `just-a-stranger-telegram`.
2. Paste the contents of `telegram-worker.js` into the Worker editor and deploy.
3. In Worker Settings → Variables and Secrets, add secrets `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, and `GITHUB_ACTIONS_TOKEN` (fine-grained GitHub token scoped only to this repository with Actions: Read and write). Add variables `GITHUB_REPO=shayanroyxyz/gaming-short-yt`, `DEFAULT_BRANCH=main`, `WORKFLOW_FILE=fix4-render-dry-run.yml`, and optional `ALLOWED_CHAT_ID`. Never put tokens in source code or GitHub files.
4. Copy the Worker HTTPS URL. Generate a long random webhook secret and keep the exact same value in the Worker secret and the following Telegram API request.
5. From a browser, open this URL after replacing the placeholders (never paste your bot token into a public chat):
   `https://api.telegram.org/bot<BOT_TOKEN>/setWebhook?url=<WORKER_URL>&secret_token=<WEBHOOK_SECRET>`
6. Confirm Telegram reports `"ok":true`. Open the bot and send `/menu`.
7. Use `/menu`, then **Render dry-run (NO UPLOAD)** or `/run`. The Worker dispatches the Fix 4 workflow with `dry_run=true`; it does not upload. `/status` reads the latest Actions run. This dispatch button only works after the workflow exists on the repository default branch and the GitHub token has Actions write permission.

The Worker is a webhook responder, not an always-on GitHub runner. Cloudflare free limits apply and may change. No Worker was deployed by this PR.
