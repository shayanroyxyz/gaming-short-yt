/**
 * Cloudflare Worker: Telegram webhook + inline menu.
 * Configure Worker secrets: TELEGRAM_BOT_TOKEN, TELEGRAM_WEBHOOK_SECRET.
 * Configure vars: ALLOWED_CHAT_ID (optional numeric Telegram chat ID).
 */
const api = (token, method) => `https://api.telegram.org/bot${token}/${method}`;

async function telegram(env, method, payload) {
  const response = await fetch(api(env.TELEGRAM_BOT_TOKEN, method), {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify(payload)
  });
  if (!response.ok) throw new Error(`Telegram API ${method}: HTTP ${response.status} ${(await response.text()).slice(0, 240)}`);
  return response.json();
}

function menu() {
  return { inline_keyboard: [
    [{ text: "🎬 Render dry-run (NO UPLOAD)", callback_data: "run_dry" }],
    [{ text: "▶️ Run status", callback_data: "status" }, { text: "📊 Reports", callback_data: "stats" }],
    [{ text: "⏸ Cancel", callback_data: "cancel" }]
  ]};
}

async function github(env, method, path, body) {
  if (!env.GITHUB_ACTIONS_TOKEN || !env.GITHUB_REPO) throw new Error("GitHub Worker secret/vars are not configured");
  const response = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}${path}`, {
    method, headers: { "accept": "application/vnd.github+json", "authorization": `Bearer ${env.GITHUB_ACTIONS_TOKEN}`,
      "x-github-api-version": "2022-11-28", ...(body ? {"content-type":"application/json"} : {}) },
    body: body ? JSON.stringify(body) : undefined
  });
  if (!response.ok) throw new Error(`GitHub API HTTP ${response.status}: ${(await response.text()).slice(0, 220)}`);
  return response.status === 204 ? {} : response.json();
}

async function runDryRender(env) {
  const workflow = env.WORKFLOW_FILE || "fix4-render-dry-run.yml";
  await github(env, "POST", `/actions/workflows/${workflow}/dispatches`, {
    ref: env.DEFAULT_BRANCH || "main", inputs: { dry_run: "true" }
  });
  return "GitHub Actions dry-render dispatched. Upload/publishing is disabled.";
}

async function latestRun(env) {
  const data = await github(env, "GET", "/actions/runs?per_page=1");
  const run = data.workflow_runs?.[0];
  if (!run) return "No GitHub Actions run found yet.";
  return `Latest run: ${run.name} — ${run.status}/${run.conclusion || "running"}\n${run.html_url}`;
}

export default {
  async fetch(request, env) {
    if (request.method !== "POST") return new Response("JUST A STRANGER bot worker is alive", { status: 200 });
    if (!env.TELEGRAM_BOT_TOKEN || !env.TELEGRAM_WEBHOOK_SECRET) return new Response("Worker secrets missing", { status: 503 });
    if (request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.TELEGRAM_WEBHOOK_SECRET) return new Response("Forbidden", { status: 403 });
    let update;
    try { update = await request.json(); } catch { return new Response("Bad JSON", { status: 400 }); }

    const message = update.message;
    const callback = update.callback_query;
    const chatId = message?.chat?.id ?? callback?.message?.chat?.id;
    if (!chatId || (env.ALLOWED_CHAT_ID && String(chatId) !== String(env.ALLOWED_CHAT_ID))) return new Response("Ignored", { status: 200 });

    try {
      if (callback) {
        await telegram(env, "answerCallbackQuery", { callback_query_id: callback.id });
        const data = String(callback.data || "");
        const text = data === "status" ? await latestRun(env)
          : data === "stats" ? "Reports: open the latest GitHub Actions run and its fix4-real-video-dry-run / analytics artifacts."
          : data === "run_dry" ? await runDryRender(env)
          : data === "cancel" ? "No pending action was started."
          : "Unknown action.";
        await telegram(env, "sendMessage", { chat_id: chatId, text, reply_markup: menu() });
      } else {
        const command = String(message.text || "").trim().split(/\s+/)[0].toLowerCase();
        const text = command === "/menu" || command === "/start" ? "JUST A STRANGER controls:"
          : command === "/status" ? await latestRun(env)
          : command === "/stats" ? "Reports: open the latest GitHub Actions run and its fix4-real-video-dry-run / analytics artifacts."
          : command === "/run" ? await runDryRender(env)
          : command === "/cancel" ? "No pending action to cancel."
          : "Use /menu, /run, /status, /stats, or /cancel.";
        await telegram(env, "sendMessage", { chat_id: chatId, text, reply_markup: menu() });
      }
      return new Response("ok");
    } catch (error) {
      return new Response(`Telegram request failed: ${String(error).slice(0, 200)}`, { status: 502 });
    }
  }
};
