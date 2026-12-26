# JUST A STRANGER Telegram Worker — phone setup

## Existing deployed Worker

The Worker is already deployed in the Primary Cloudflare account as `just-a-stranger-telegram`, with KV namespace `just-a-stranger-bot-state` bound as `BOT_STATE`. Do not create or redeploy another Worker for this setup. Cloudflare Workers are event-driven: Telegram calls the webhook for each update; no always-running long-polling process is needed.

**Important safety gate:** the current default-branch `auto_upload.yml` is the legacy workflow and can publish without the new approval gate. Therefore `ENABLE_GITHUB_DISPATCH` must remain `false` or unset while PRs #13 → #14 → #15 → #16 remain unmerged. The Worker can be deployed and its webhook acknowledgement tested now; GitHub render/repair/delete dispatch and approval upload stay paused until the PR stack is merged in that exact order. Do not enable the switch early.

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
- `GITHUB_ACTIONS_TOKEN` — do not create/add this until the PR stack is merged and you explicitly enable dispatch. It is not required for webhook/menu/lane controls while dispatch is OFF.

Add these as ordinary **Variables**:

- `GITHUB_REPO` = `shayanroyxyz/gaming-short-yt`
- `DEFAULT_BRANCH` = `main`
- `ALLOWED_USER_ID` = the existing owner Telegram user ID already recorded in this setup
- `ALLOWED_CHAT_ID` = the same existing private-chat ID
- `ENABLE_GITHUB_DISPATCH` = `false` (keep false until PRs #13 → #14 → #15 → #16 are merged in order)

Optional secret for live Today Report views:

- `YOUTUBE_API_KEY` — YouTube Data API v3 key. Without it, the Worker still reports recorded uploads and lanes, but live views show unavailable.

Save the two Telegram secrets. Do not redeploy the already-live Worker just to add secrets; use the dashboard's save/apply action for the existing Worker.

## 4. Point Telegram at the Worker webhook

1. Copy the Worker URL, for example `https://just-a-stranger-telegram.<your-subdomain>.workers.dev`.
2. In Chrome's address bar, open the Telegram Bot API `setWebhook` endpoint, replacing the placeholders locally:
   `https://api.telegram.org/bot<YOUR_BOT_TOKEN>/setWebhook?url=<YOUR_WORKER_URL>&secret_token=<YOUR_WEBHOOK_SECRET>`
3. Do not send that URL or either secret to anyone. The token appears in the browser address bar, so avoid screenshots and clear the tab after setup.
4. Telegram should return `"ok":true`.
5. Open `@YT SHORT MANAGER` and send `/menu`.

The old GitHub long-polling listener must remain disabled while the webhook is active; otherwise Telegram rejects getUpdates with a 409 conflict.

## 5. Menu behaviour

- **Make Short Now** — immediately acknowledges the tap. GitHub dispatch is deliberately blocked until the approval-gated workflow is present on the default branch. After the ordered PR merges and the switch is enabled, it requests a render-only run; a valid MP4 is sent with **Approve & Upload** and **Reject**.
- **Lane: AUTO** — opens AUTO, Roblox, Fortnite, Minecraft, Facts and Random choices. The selected lane is saved in KV.
- **Queue Status** — shows idea count and next planned slot. Queue ideas are not rendered MP4s.
- **Today Report** — reports today's (India time) recorded uploads and lanes. Live view totals require `YOUTUBE_API_KEY`.
- **Cloud & YT Status** — reports the latest GitHub workflow status and link.
- **Dry Run** — uses the same render-only, approval-gated pipeline after the safety gate is enabled.
- **Self-Repair Now** — dispatches the self-repair workflow.
- **Delete Last** — asks “Pakka delete karna hai?” and requires a second explicit confirmation before dispatching deletion. Dispatch is blocked while the safety gate is off.
- **Reject** — asks for a reply reason and saves it to `rejection_feedback.json`; future script prompts read the latest feedback.
- **Add Video Link** is intentionally not shown in the main menu.

## 6. Five-second acknowledgement test

Before merging anything, you can test the webhook itself:

1. Send `/menu`.
2. Tap **Queue Status**.
3. The Worker should immediately show **“Mil gaya, kaam shuru.”**, then send the queue result separately.
4. This proves Telegram → Cloudflare webhook response only. Make Short Now will acknowledge but then report that GitHub dispatch is paused by the safety gate.
5. After the ordered PR merges, add `GITHUB_ACTIONS_TOKEN`, then set `ENABLE_GITHUB_DISPATCH=true` only after verifying the default branch has the approval-gated workflow. Do not turn it on earlier.
6. If the acknowledgement does not arrive, check **Worker → Logs → Tail** and confirm Telegram's `setWebhook` response was successful.

A fast acknowledgement proves the webhook is responding; it does not prove that a later GitHub render succeeded. Render success/failure is sent as a separate Telegram message.

## Safety

- Never put the BotFather token, GitHub token, YouTube credentials or webhook secret in chat or source code.
- The Worker checks both owner user ID and private chat ID.
- Delete Last requires a second explicit confirmation.
- A generated video is uploaded only after the owner taps **Approve & Upload**.
- No PR is merged and no upload is triggered during setup.
