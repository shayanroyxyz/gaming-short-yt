import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const source = fs.readFileSync(new URL("../cloudflare/telegram-worker.js", import.meta.url), "utf8");
const executable = source.replace("export default {", "globalThis.__worker = {");
const sandbox = { Response, Request, Headers, URL, TextEncoder, TextDecoder, Uint8Array,
  atob, btoa, fetch: undefined, setTimeout, clearTimeout, console, Intl, Date, JSON, String,
  Boolean, Promise, Error, RegExp, Math, Number, Array, Object };
vm.runInNewContext(executable, sandbox, { filename: "telegram-worker.js" });
const worker = sandbox.__worker;

function makeKV() {
  const values = new Map();
  return { get: async key => values.get(key) ?? null,
    put: async (key, value) => values.set(key, String(value)),
    delete: async key => values.delete(key), values };
}
async function send(update, overrides = {}) {
  const kv = makeKV(), telegramCalls = [], githubCalls = [], pending = [];
  sandbox.fetch = async (url, init = {}) => {
    const payload = init.body ? JSON.parse(init.body) : {};
    if (String(url).includes("api.telegram.org")) {
      telegramCalls.push({ url: String(url), payload });
      return Response.json({ ok: true, result: { message_id: telegramCalls.length } });
    }
    if (String(url).includes("api.github.com")) githubCalls.push(String(url));
    return Response.json({ ok: true, workflow_runs: [] });
  };
  const env = { TELEGRAM_BOT_TOKEN: "test-bot-token", TELEGRAM_WEBHOOK_SECRET: "test-webhook-secret",
    ALLOWED_USER_ID: "owner-1", ALLOWED_CHAT_ID: "chat-1", ENABLE_GITHUB_DISPATCH: "false",
    BOT_STATE: kv, ...overrides };
  const request = new Request("https://worker.test/", { method: "POST",
    headers: { "content-type": "application/json", "X-Telegram-Bot-Api-Secret-Token": "test-webhook-secret" },
    body: JSON.stringify(update) });
  const response = await worker.fetch(request, env, { waitUntil: promise => pending.push(promise) });
  await Promise.all(pending);
  return { response, telegramCalls, githubCalls, kv };
}
test("dispatch OFF + no GitHub token: /menu responds successfully", async () => {
  const result = await send({ update_id: 1, message: { from: { id: "owner-1" },
    chat: { id: "chat-1" }, text: "/menu" } });
  assert.equal(result.response.status, 200);
  assert.ok(result.telegramCalls.some(x => x.payload.text === "JUST A STRANGER — owner controls"));
  assert.equal(result.githubCalls.length, 0);
});
test("dispatch OFF + no GitHub token: queue and report return honest status", async () => {
  const queue = await send({ update_id: 2, callback_query: { id: "cb-q", from: { id: "owner-1" },
    message: { chat: { id: "chat-1" } }, data: "queue" } });
  assert.ok(queue.telegramCalls.some(x => /Queue Status: GitHub queue abhi read nahi ho sakti/.test(x.payload.text)));
  const report = await send({ update_id: 3, callback_query: { id: "cb-r", from: { id: "owner-1" },
    message: { chat: { id: "chat-1" } }, data: "report" } });
  assert.ok(report.telegramCalls.some(x => /Today Report: GitHub history read unavailable/.test(x.payload.text)));
  assert.equal(queue.githubCalls.length + report.githubCalls.length, 0);
});
test("dispatch OFF + no GitHub token: video action gives exact pause message, not 503", async () => {
  const result = await send({ update_id: 4, callback_query: { id: "cb-m", from: { id: "owner-1" },
    message: { chat: { id: "chat-1" } }, data: "make" } });
  assert.equal(result.response.status, 200);
  assert.ok(result.telegramCalls.some(x => x.payload.text === "Dispatch OFF hai, merge ke baad chalega."));
  assert.equal(result.githubCalls.length, 0);
});
test("callback is acknowledged before the immediate start message", async () => {
  const result = await send({ update_id: 7, callback_query: { id: "cb-fast", from: { id: "owner-1" },
    message: { chat: { id: "chat-1" } }, data: "dry" } });
  assert.equal(result.response.status, 200);
  assert.equal(result.telegramCalls[0].url.endsWith("/answerCallbackQuery"), true);
  assert.equal(result.telegramCalls[1].payload.text, "Kaam shuru ho gaya...");
  assert.ok(result.telegramCalls.some(x => x.payload.text === "Dispatch OFF hai, merge ke baad chalega."));
});
test("queue status uses real newline characters and not literal slash-n", async () => {
  const result = await send({ update_id: 8, callback_query: { id: "cb-newline", from: { id: "owner-1" },
    message: { chat: { id: "chat-1" } }, data: "queue" } });
  const message = result.telegramCalls.find(x => /Queue Status:/.test(x.payload.text));
  assert.ok(message);
  assert.ok(!message.payload.text.includes("\\\\n"));
});
test("unauthorized chat is silently ignored", async () => {
  const result = await send({ update_id: 5, message: { from: { id: "intruder" },
    chat: { id: "other-chat" }, text: "/menu" } });
  assert.equal(result.response.status, 200);
  assert.equal(result.telegramCalls.length, 0);
  assert.equal(result.githubCalls.length, 0);
});
test("dispatch enabled requires GitHub token; disabled does not", async () => {
  const result = await send({ update_id: 6, message: { from: { id: "owner-1" },
    chat: { id: "chat-1" }, text: "/menu" } }, { ENABLE_GITHUB_DISPATCH: "true" });
  assert.equal(result.response.status, 503);
});

test("main menu exposes Latest Video and legacy Random lane stays absent", async () => {
  const source = fs.readFileSync(new URL("../cloudflare/telegram-worker.js", import.meta.url), "utf8");
  assert.match(source, /callback_data: "latest"/);
  assert.doesNotMatch(source, /callback_data: "lane:random_viral"/);
});
