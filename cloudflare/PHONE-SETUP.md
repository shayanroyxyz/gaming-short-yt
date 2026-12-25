# JUST A STRANGER Telegram Worker — phone setup

## Before deploying

The Worker code and workflow changes are in PR #16. GitHub Actions can dispatch a workflow only when that workflow exists on the repository's default branch. Keep PR #16 unmerged as requested; the Worker can be deployed and its webhook can be tested for the immediate acknowledgement, but the new lane, approval and upload workflows become operational only after the PR stack is merged in order: #13 → #14 → #15 → #16.

The previously tested private Telegram account/chat ID is **1666866384**. The Worker checks both `from.id` and `chat.id`; another account/chat is ignored. This value is a non-secret Worker variable, not a bot token.

## 1. Create the Worker

1. Open https://dash.cloudflare.com/ in Chrome on your phone.
2. Select the Cloudflare account you want to use.
3. Open **Workers & Pages**.
4. Tap **Create** → **Create Worker**.
5. Name it exactly `just-a-stranger-telegram`.
6. Tap **Deploy** once to create it.
7. Open the Worker → **Edit code**. Select all starter code and replace it with the complete contents of `cloudflare/telegram-worker.js` from PR #16.
8. Tap **Deploy**.

## 2. Create and bind KV state

1. In Cloudflare Dashboard, open **Workers & Pages → KV**.
2. Tap **Create namespace**; name it `just-a-stranger-bot-state`.
3. Open **Workers & Pages → just-a-stranger-telegram → Settings → Bindings**.
4. Tap **Add binding → KV namespace**.
5. Variable name: `BOT_STATE`.
6. Select `just-a-stranger-bot-state`, save, and deploy the Worker again.

KV stores the selected lane and short-lived rejection prompts. It does not store bot or GitHub tokens.

## 3. Add Worker variables and secrets

Open **Worker → Settings → Variables and Secrets**.

Add these as **Secrets** (never paste them into GitHub source files or Telegram chat):

- `TELEGRAM_BOT_TOKEN` — your existing BotFather token.
- `TELEGRAM_WEBHOOK_SECRET` — create a long random string (at least 32 characters).
- `GITHUB_ACTIONS_TOKEN` — a GitHub fine-grained token restricted to `shayanroyxyz/gaming-short-yt`, with **Actions: Read and write** and **Contents: Read and write**.

Add these as ordinary **Variables**:

- `GITHUB_REPO` = `shayanroyxyz/gaming-short-yt`
- `DEFAULT_BRANCH` = `main`
- `ALLOWED_USER_ID` = `1666866384`
- `ALLOWED_CHAT_ID` = `1666866384`

Optional secret for live Today Report views:

- `YOUTUBE_API_KEY` — YouTube Data API v3 key. Without it, the Worker still reports recorded uploads and lanes, but live views show unavailable.

Save changes and deploy.

## 4. Point Telegram at the Worker webhook

1. Copy the Worker URL, for example `https://just-a-stranger-telegram.<your-subdomain>.workers.dev`.
2. In Chrome's address bar, open the Telegram Bot API `setWebhook` endpoint, replacing the placeholders locally:
   `https://api.telegram.org/bot<YOUR_BOT_TOKEN>/setWebhook?url=<YOUR_WORKER_URL>&secret_token=<YOUR_WEBHOOK_SECRET>`
3. Do not send that URL or either secret to anyone. The token appears in the browser address bar, so avoid screenshots and clear the tab after setup.
4. Telegram should return `"ok":true`.
5. Open `@YT SHORT MANAGER` and send `/menu`.

The old GitHub long-polling listener must remain disabled while the webhook is active; otherwise Telegram rejects getUpdates with a 409 conflict.

## 5. Menu behaviour

- **Make Short Now** — requests a render-only run. When a valid MP4 is produced, the bot sends it with **Approve & Upload** and **Reject**. No upload happens before approval.
- **Lane: AUTO** — opens AUTO, Roblox, Fortnite, Minecraft, Facts and Random choices. The selected lane is saved in KV.
- **Queue Status** — shows idea count and next planned slot. Queue ideas are not rendered MP4s.
- **Today Report** — reports today's (India time) recorded uploads and lanes. Live view totals require `YOUTUBE_API_KEY`.
- **Cloud & YT Status** — reports the latest GitHub workflow status and link.
- **Dry Run** — renders and sends a preview without upload.
- **Self-Repair Now** — dispatches the self-repair workflow.
- **Delete Last** — asks for a second confirmation before dispatching deletion.
- **Reject** — asks for a reply reason and saves it to `rejection_feedback.json`; future script prompts read the latest feedback.
- **Add Video Link** is intentionally not shown in the main menu.

## 6. Five-second acknowledgement test

After the PR stack is merged in order and the Worker/webhook are configured:

1. Send `/menu`.
2. Tap **Queue Status**.
3. The Worker should immediately show **“Mil gaya, kaam shuru.”**, then send the queue result separately.
4. If it does not, check **Worker → Logs → Tail** and confirm Telegram's `setWebhook` response was successful.

A fast acknowledgement proves the webhook is responding; it does not prove that a later GitHub render succeeded. Render success/failure is sent as a separate Telegram message.

## Safety

- Never put the BotFather token, GitHub token, YouTube credentials or webhook secret in chat or source code.
- The Worker checks both owner user ID and private chat ID.
- Delete Last requires a second explicit confirmation.
- A generated video is uploaded only after the owner taps **Approve & Upload**.
- No PR is merged and no upload is triggered during setup.
