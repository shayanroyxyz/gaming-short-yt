# Telegram Worker setup (phone-only)

1. Open the Cloudflare dashboard in your phone browser and create a Worker named `just-a-stranger-telegram`.
2. Paste the contents of `telegram-worker.js` into the Worker editor and deploy.
3. In Worker Settings → Variables and Secrets, add secrets `TELEGRAM_BOT_TOKEN` and `TELEGRAM_WEBHOOK_SECRET`. Add optional plain-text variable `ALLOWED_CHAT_ID` for your Telegram chat ID. Do not put tokens in source code or GitHub files.
4. Copy the Worker HTTPS URL. Generate a long random webhook secret and keep the exact same value in the Worker secret and the following Telegram API request.
5. From a browser, open this URL after replacing the placeholders (never paste your bot token into a public chat):
   `https://api.telegram.org/bot<BOT_TOKEN>/setWebhook?url=<WORKER_URL>&secret_token=<WEBHOOK_SECRET>`
6. Confirm Telegram reports `"ok":true`. Open the bot and send `/menu`.
7. The menu currently provides safe status/stats/focus display actions. It does not start uploads or alter GitHub state; connect a separately authorized GitHub Actions dispatch endpoint before enabling operational buttons.

The Worker is a webhook responder, not an always-on GitHub runner. Cloudflare free limits apply and may change. No Worker was deployed by this PR.
