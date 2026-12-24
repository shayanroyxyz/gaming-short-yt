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
    [{ text: "▶️ Run status", callback_data: "status" }, { text: "📊 Stats", callback_data: "stats" }],
    [{ text: "🎮 Focus: Roblox", callback_data: "focus:roblox" }, { text: "🎮 Focus: Fortnite", callback_data: "focus:fortnite" }],
    [{ text: "🎮 Focus: Minecraft", callback_data: "focus:minecraft" }, { text: "⏸ Cancel", callback_data: "cancel" }]
  ]};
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
        const text = data === "status" ? "Status: check the latest GitHub Actions run."
          : data === "stats" ? "Stats: see the latest analytics artifact in GitHub Actions."
          : data.startsWith("focus:") ? `Focus request: ${data.slice(6)}. This queues a config request; it does not publish.`
          : data === "cancel" ? "No pending action was started."
          : "Unknown action.";
        await telegram(env, "sendMessage", { chat_id: chatId, text, reply_markup: menu() });
      } else {
        const command = String(message.text || "").trim().split(/\s+/)[0].toLowerCase();
        const text = command === "/menu" || command === "/start" ? "JUST A STRANGER controls:"
          : command === "/status" ? "Status: check the latest GitHub Actions run."
          : command === "/stats" ? "Stats: see the latest analytics artifact in GitHub Actions."
          : command === "/cancel" ? "No pending action to cancel."
          : "Use /menu, /status, /stats, or /cancel.";
        await telegram(env, "sendMessage", { chat_id: chatId, text, reply_markup: menu() });
      }
      return new Response("ok");
    } catch (error) {
      return new Response(`Telegram request failed: ${String(error).slice(0, 200)}`, { status: 502 });
    }
  }
};
