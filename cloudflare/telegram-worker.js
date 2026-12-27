/**
 * JUST A STRANGER Telegram webhook control plane.
 * Fast path: answerCallbackQuery + "Mil gaya, kaam shuru" before ctx.waitUntil().
 * Required Worker secrets: TELEGRAM_BOT_TOKEN, TELEGRAM_WEBHOOK_SECRET.
 * GITHUB_ACTIONS_TOKEN is required only when ENABLE_GITHUB_DISPATCH=true.
 * Required vars: GITHUB_REPO, DEFAULT_BRANCH, ALLOWED_CHAT_ID, ALLOWED_USER_ID.
 * Required KV binding: BOT_STATE.
 */
const TG = (env, method) => `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`;
const REPO_DEFAULT = "shayanroyxyz/gaming-short-yt";

async function tg(env, method, payload) {
  const r = await fetch(TG(env, method), {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify(payload)
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok || data.ok === false) throw new Error(`Telegram ${method} failed: HTTP ${r.status}`);
  return data.result;
}
async function say(env, chatId, text, reply_markup) {
  return tg(env, "sendMessage", { chat_id: chatId, text: String(text).slice(0, 3900),
    ...(reply_markup ? { reply_markup } : {}) });
}
async function mainMenu(env) {
  const selected = await env.BOT_STATE?.get("selected_lane") || "auto";
  return { inline_keyboard: [
    [{ text: "🚀 Make Short Now", callback_data: "make" }],
    [{ text: `🎯 Lane: ${selected.toUpperCase()}`, callback_data: "lane_menu" }],
    [{ text: "📥 Queue Status", callback_data: "queue" }, { text: "🎬 Latest Video", callback_data: "latest" }],
    [{ text: "📊 Today Report", callback_data: "report" }],
    [{ text: "☁️ Cloud & YT Status", callback_data: "status" }],
    [{ text: "🧪 Dry Run", callback_data: "dry" }, { text: "🩺 Self-Repair Now", callback_data: "repair" }],
    [{ text: "🗑️ Delete Last", callback_data: "delete" }]
  ] };
}
function laneMenu() {
  return { inline_keyboard: [
    [{ text: "AUTO", callback_data: "lane:auto" }],
    [{ text: "Roblox", callback_data: "lane:roblox" }, { text: "Fortnite", callback_data: "lane:fortnite" }],
    [{ text: "Minecraft", callback_data: "lane:minecraft" }, { text: "Facts", callback_data: "lane:facts" }],
    
    [{ text: "⬅️ Back", callback_data: "menu" }]
  ] };
}
async function gh(env, method, path, body) {
  if (String(env.ENABLE_GITHUB_DISPATCH || "").toLowerCase() !== "true") {
    throw new Error("Dispatch OFF hai, merge ke baad chalega.");
  }
  const token = env.GITHUB_ACTIONS_TOKEN;
  if (!token) throw new Error("GITHUB_ACTIONS_TOKEN is required only after dispatch is enabled.");
  const r = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO || REPO_DEFAULT}${path}`, {
    method, headers: { accept: "application/vnd.github+json", authorization: `Bearer ${token}`,
      "x-github-api-version": "2022-11-28", ...(body ? { "content-type": "application/json" } : {}) },
    ...(body ? { body: JSON.stringify(body) } : {})
  });
  if (!r.ok) throw new Error(`GitHub API ${method} ${path}: HTTP ${r.status}`);
  return r.status === 204 ? {} : r.json();
}
async function dispatch(env, workflow, inputs = {}) {
  // The current default branch still has the legacy auto_upload workflow, which
  // can publish directly. Never dispatch until the approval-gated PR stack is
  // merged in the user's required order and this switch is explicitly enabled.
  if (String(env.ENABLE_GITHUB_DISPATCH || "").toLowerCase() !== "true") {
    throw new Error("Dispatch OFF hai, merge ke baad chalega.");
  }
  const branch = env.DEFAULT_BRANCH || "main";
  await gh(env, "POST", `/actions/workflows/${workflow}/dispatches`, { ref: branch, inputs });
  return `GitHub accepted ${workflow} on ${branch}. Completion/failure notice will arrive separately.`;
}
async function readRepoFile(env, path) {
  const item = await gh(env, "GET", `/contents/${encodeURIComponent(path).replace(/%2F/g, "/")}?ref=${encodeURIComponent(env.DEFAULT_BRANCH || "main")}`);
  const binary = atob((item.content || "").replace(/\n/g, ""));
  return new TextDecoder().decode(Uint8Array.from(binary, c => c.charCodeAt(0)));
}
async function saveRejectionFeedback(env, runId, reason) {
  if (!env.GITHUB_ACTIONS_TOKEN) {
    const key = "rejection_feedback";
    let rows = [];
    try { rows = JSON.parse(await env.BOT_STATE.get(key) || "[]"); } catch {}
    if (!Array.isArray(rows)) rows = [];
    rows.push({ run_id: String(runId), reason: String(reason).slice(0, 500),
      recorded_at: new Date().toISOString() });
    await env.BOT_STATE.put(key, JSON.stringify(rows.slice(-30)));
    return;
  }
  const path = "/contents/rejection_feedback.json";
  let rows = [], sha;
  try {
    const existing = await gh(env, "GET", path + "?ref=" + encodeURIComponent(env.DEFAULT_BRANCH || "main"));
    sha = existing.sha;
    rows = JSON.parse(new TextDecoder().decode(Uint8Array.from(
      atob((existing.content || "").replace(/\n/g, "")), c => c.charCodeAt(0))));
    if (!Array.isArray(rows)) rows = [];
  } catch { rows = []; }
  rows.push({ run_id: String(runId), reason: String(reason).slice(0, 500),
    recorded_at: new Date().toISOString() });
  rows = rows.slice(-30);
  const encoded = btoa(unescape(encodeURIComponent(JSON.stringify(rows, null, 2) + "\n")));
  await gh(env, "PUT", path, { message: "Save owner video rejection feedback", content: encoded,
    branch: env.DEFAULT_BRANCH || "main", ...(sha ? { sha } : {}) });
}
async function latestRun(env) {
  if (String(env.ENABLE_GITHUB_DISPATCH || "").toLowerCase() !== "true" || !env.GITHUB_ACTIONS_TOKEN)
    return "Dispatch OFF hai, merge ke baad chalega. GitHub run status abhi read nahi kiya gaya.";
  const data = await gh(env, "GET", "/actions/runs?per_page=1");
  const run = data.workflow_runs?.[0];
  if (!run) return "No GitHub Actions run found.";
  return `Latest: ${run.name}\nStatus: ${run.status} / ${run.conclusion || "running"}\n${run.html_url}`;
}
async function queueStatus(env) {
  if (!env.GITHUB_ACTIONS_TOKEN) {
    return "Queue Status: GitHub queue abhi read nahi ho sakti; GITHUB_ACTIONS_TOKEN dispatch enable hone ke baad hi chahiye. Dispatch OFF hai, koi job start nahi hui.";
  }
  let items = [], next = null;
  try {
    const q = JSON.parse(await readRepoFile(env, "render_queue.json"));
    items = Array.isArray(q) ? q : (q.items || []);
    next = items.find(x => x && (x.scheduled_at_utc || x.publish_at) && x.status !== "published");
  } catch {}
  let readyMp4 = 0, latest = "not checked";
  try {
    const runs = await gh(env, "GET", "/actions/workflows/auto_upload.yml/runs?per_page=10");
    const run = (runs.workflow_runs || []).find(x => x.conclusion === "success");
    if (run) {
      latest = run.html_url;
      const artifacts = await gh(env, "GET", `/actions/runs/${run.id}/artifacts`);
      readyMp4 = (artifacts.artifacts || []).filter(x => x.name === "approved-short-video" && !x.expired).length;
    } else latest = "no successful render run";
  } catch { latest = "GitHub artifact status unavailable"; }
  return `Queue ideas: ${items.length}\\nReady MP4 artifact(s): ${readyMp4}\\nNext planned slot: ${next?.scheduled_at_utc || next?.publish_at || "not planned"}\\nLatest successful render: ${latest}\\nUpload remains blocked until you tap Approve.`;
}

async function todayReport(env) {
  if (!env.GITHUB_ACTIONS_TOKEN) {
    return "Today Report: GitHub history read unavailable while dispatch is OFF. Koi upload ya publish start nahi hua.";
  }
  const history = JSON.parse(await readRepoFile(env, "history.json").catch(() => "{}"));
  const rows = Array.isArray(history.recent_creative_entries) ? history.recent_creative_entries : [];
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  const todays = rows.filter(x => {
    const stamp = x.published_at || x.created_at || x.date || "";
    const date = new Date(stamp);
    return !Number.isNaN(date.getTime()) &&
      new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(date) === today;
  });
  const lanes = {};
  for (const x of todays) { const lane = x.lane || "unknown"; lanes[lane] = (lanes[lane] || 0) + 1; }
  const ids = todays.map(x => x.video_id).filter(Boolean);
  if (!env.YOUTUBE_API_KEY) return `Today's recorded uploads: ${todays.length}\nLanes: ${JSON.stringify(lanes)}\nViews: unavailable — add YOUTUBE_API_KEY as a Worker secret for live view counts.`;
  if (!ids.length) return `Today's recorded uploads: ${todays.length}\nLanes: ${JSON.stringify(lanes)}\nViews: 0 recorded video IDs for today.`;
  const stats = await fetch(`https://www.googleapis.com/youtube/v3/videos?part=statistics&id=${ids.join(",")}&key=${env.YOUTUBE_API_KEY}`).then(r => r.json());
  const views = (stats.items || []).reduce((n, v) => n + Number(v.statistics?.viewCount || 0), 0);
  return `Today's recorded uploads: ${todays.length}\nLanes: ${JSON.stringify(lanes)}\nCurrent views across today's videos: ${views.toLocaleString("en-US")}`;
}
async function handleAction(env, chatId, action, fromId) {
  if (action === "menu") return say(env, chatId, "JUST A STRANGER — owner controls", await mainMenu(env));
  if (action === "lane_menu") return say(env, chatId, "Choose a lane:", laneMenu());
  if (action.startsWith("lane:")) {
    const lane = action.slice(5);
    const allowed = ["auto", "roblox", "fortnite", "minecraft", "facts", "random_viral"];
    if (!allowed.includes(lane)) throw new Error("Unknown lane.");
    await env.BOT_STATE?.put("selected_lane", lane);
    return say(env, chatId, `Lane saved: ${lane.toUpperCase()}`, await mainMenu(env));
  }
  if (action === "make" || action === "dry") {
    if (String(env.ENABLE_GITHUB_DISPATCH || "").toLowerCase() !== "true")
      return say(env, chatId, "Dispatch OFF hai, merge ke baad chalega.", await mainMenu(env));
    const lane = await env.BOT_STATE.get("selected_lane") || "auto";
    // The existing main-branch workflow always runs with DRY_RUN=true and sends
    // an approval-gated preview. No direct upload can occur here.
    const detail = await dispatch(env, "auto_upload.yml", { dry_run: "true", lane });
    const label = action === "dry" ? "Dry Run" : "Render";
    return say(env, chatId, `${label} accepted for ${lane.toUpperCase()}. Upload needs your approval.\\n${detail}`);
  }
  if (action === "repair") {
    if (String(env.ENABLE_GITHUB_DISPATCH || "").toLowerCase() !== "true")
      return say(env, chatId, "Dispatch OFF hai, merge ke baad chalega.", await mainMenu(env));
    return say(env, chatId, await dispatch(env, "self_repair.yml"));
  }
  if (action === "status") return say(env, chatId, await latestRun(env), await mainMenu(env));
  if (action === "latest") return say(env, chatId,
    String(env.ENABLE_GITHUB_DISPATCH || "").toLowerCase() !== "true"
      ? "Dispatch OFF hai, merge ke baad chalega. Latest Video abhi read nahi kiya gaya."
      : await latestRun(env), await mainMenu(env));
  if (action === "queue") return say(env, chatId, await queueStatus(env), await mainMenu(env));
  if (action === "report") return say(env, chatId, await todayReport(env), await mainMenu(env));
  if (action === "delete") return say(env, chatId,
    "Pakka delete karna hai? Isse YouTube par last recorded Short permanently delete ho sakta hai.", {
    inline_keyboard: [[{ text: "⚠️ Haan, Delete Last", callback_data: "delete_confirm" }],
      [{ text: "Nahi, Cancel", callback_data: "menu" }]]
  });
  if (action === "delete_confirm") {
    if (String(env.ENABLE_GITHUB_DISPATCH || "").toLowerCase() !== "true")
      return say(env, chatId, "Dispatch OFF hai, merge ke baad chalega. Delete nahi hua.", await mainMenu(env));
    return say(env, chatId, await dispatch(env, "delete_last.yml"), await mainMenu(env));
  }
  if (action.startsWith("approve:")) {
    const runId = action.split(":")[1];
    if (!/^\d+$/.test(runId)) throw new Error("Invalid approved run reference.");
    const key = `approval_started:${runId}`;
    if (env.BOT_STATE && await env.BOT_STATE.get(key))
      return say(env, chatId, "Is preview ke liye upload pehle hi start/approve ho chuka hai.");
    await env.BOT_STATE?.put(key, "started", { expirationTtl: 60 * 60 * 24 * 30 });
    try {
      return say(env, chatId, await dispatch(env, "approved_upload.yml", { run_id: runId }));
    } catch (error) {
      await env.BOT_STATE?.delete(key);
      throw error;
    }
  }
  if (action.startsWith("reject:")) {
    const runId = action.split(":")[1];
    await env.BOT_STATE?.put(`reject_pending:${chatId}`, runId, { expirationTtl: 900 });
    return say(env, chatId, "Reject karne ki wajah isi message ka reply karke bhejo. Feedback agle scripts mein use hoga.",
      { force_reply: true, input_field_placeholder: "Why was this video rejected?" });
  }
  return say(env, chatId, "Unknown action. Use /menu.", await mainMenu(env));
}
async function processUpdate(env, update) {
  const msg = update.message;
  if (msg?.text && msg.reply_to_message) {
    const pending = await env.BOT_STATE?.get(`reject_pending:${msg.chat.id}`);
    if (pending) {
      await saveRejectionFeedback(env, pending, msg.text);
      await env.BOT_STATE?.delete(`reject_pending:${msg.chat.id}`);
      await say(env, msg.chat.id, "Feedback repository mein save ho gaya. Agle script prompts mein is rejection ko avoid kiya jayega.", await mainMenu(env));
      return;
    }
  }
  if (update.callback_query) {
    const c = update.callback_query;
    await handleAction(env, c.message.chat.id, String(c.data || ""), String(c.from.id));
    return;
  }
  if (msg?.text) {
    const text = msg.text.trim();
    if (text === "/start" || text === "/menu") {
      await tg(env, "sendMessage", { chat_id: msg.chat.id, text: "Webhook controls active.",
        reply_markup: { remove_keyboard: true } });
      return say(env, msg.chat.id, "JUST A STRANGER — owner controls", await mainMenu(env));
    }
    if (text === "/status") return say(env, msg.chat.id, await latestRun(env), await mainMenu(env));
    if (text === "/addlink") return say(env, msg.chat.id, "Add Video Link is kept off the main menu. Send a link only when specifically requested.");
    return say(env, msg.chat.id, "Use /menu to open the control panel.", await mainMenu(env));
  }
}
export default {
  async fetch(request, env, ctx) {
    if (request.method === "GET") return Response.json({
      ok: true, service: "JUST A STRANGER Telegram webhook",
      configured: Boolean(env.TELEGRAM_BOT_TOKEN && env.TELEGRAM_WEBHOOK_SECRET && env.BOT_STATE),
      dispatch_enabled: String(env.ENABLE_GITHUB_DISPATCH || "").toLowerCase() === "true",
      github_token_required: String(env.ENABLE_GITHUB_DISPATCH || "").toLowerCase() === "true"
    });
    if (request.method !== "POST") return new Response("Method not allowed", { status: 405 });
    const dispatchEnabled = String(env.ENABLE_GITHUB_DISPATCH || "").toLowerCase() === "true";
    if (!env.TELEGRAM_BOT_TOKEN || !env.TELEGRAM_WEBHOOK_SECRET || !env.BOT_STATE ||
        (dispatchEnabled && !env.GITHUB_ACTIONS_TOKEN))
      return new Response("Worker configuration incomplete.", { status: 503 });
    if (request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.TELEGRAM_WEBHOOK_SECRET)
      return new Response("Forbidden", { status: 403 });
    let update;
    try { update = await request.json(); } catch { return new Response("Bad JSON", { status: 400 }); }
    const actor = update.callback_query?.from?.id ?? update.message?.from?.id;
    const chat = update.callback_query?.message?.chat?.id ?? update.message?.chat?.id;
    const owner = String(env.ALLOWED_USER_ID || "");
    const ownerChat = String(env.ALLOWED_CHAT_ID || "");
    if (!owner || !ownerChat) return new Response("Owner allowlist is not configured.", { status: 503 });
    if (String(actor || "") !== owner || String(chat || "") !== ownerChat) {
      // Silent drop: unauthorized users receive no callback acknowledgement or message.
      return new Response("Ignored", { status: 200 });
    }
    const updateKey = `update:${update.update_id}`;
    if (env.BOT_STATE && await env.BOT_STATE.get(updateKey)) {
      if (update.callback_query) {
        await tg(env, "answerCallbackQuery", { callback_query_id: update.callback_query.id,
          text: "Already received" }).catch(() => {});
      }
      return new Response("Duplicate ignored", { status: 200 });
    }
    if (env.BOT_STATE) await env.BOT_STATE.put(updateKey, "1", { expirationTtl: 604800 });
    if (update.callback_query) {
      // Run both Telegram acknowledgements concurrently; dispatch stays in waitUntil.
      const acknowledgement = tg(env, "answerCallbackQuery", { callback_query_id: update.callback_query.id,
        text: "Mil gaya, kaam shuru" });
      const backgroundTask = acknowledgement.then(() => say(env, chat, "Kaam shuru ho gaya..."))
        .then(() => processUpdate(env, update)).catch(async e => {
        await say(env, chat, `Kaam start nahi hua: ${String(e.message || e).slice(0, 250)}`).catch(() => {});
      });
      ctx.waitUntil(backgroundTask);
      await Promise.race([acknowledgement, new Promise(resolve => setTimeout(resolve, 1800))]);
      return new Response("ok", { status: 200 });
    }
    ctx.waitUntil(processUpdate(env, update).catch(async e => {
      await say(env, chat, `Task failed: ${String(e.message || e).slice(0, 250)}`).catch(() => {});
    }));
    return new Response("ok", { status: 200 });
  }
};
