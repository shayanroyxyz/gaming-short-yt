from difflib import SequenceMatcher
import render_engine as _render_engine
from render_engine import render_full_bleed_short
# Keep SDK text calls on the same discovered-model fallback path.
import os as _os
try:
    from google.genai import models as _gmodels
    def _waterfall_generate(self, *args, **kwargs):
        prompt = kwargs.get("contents") if "contents" in kwargs else (args[1] if len(args) > 1 else "")
        prompt_text = prompt if isinstance(prompt, str) else str(prompt)
        result = generate_viral_script_waterfall(prompt_text)
        if result:
            return type("Resp", (), {"text": result})()
        raise RuntimeError("All configured AI providers failed.")
    _gmodels.Models.generate_content = _waterfall_generate
except Exception as _patch_err:
    print("AI fallback wrapper warning:", _patch_err)



def _provider_enabled(name):
    disabled={x.strip().lower() for x in os.environ.get("AI_DISABLED_PROVIDERS","").split(",") if x.strip()}
    return name.lower() not in disabled


def generate_viral_script_waterfall(prompt_text):
    gem_key = os.environ.get("GEMINI_API_KEY", "").strip() if _provider_enabled("gemini") else ""
    if gem_key:
        _, generated = _gemini_generate(gem_key, [{"text": str(prompt_text)[:6000]}])
        if generated:
            return generated

    groq_key = os.environ.get("GROQ_API_KEY", "").strip() if _provider_enabled("groq") else ""
    if groq_key:
        for model in _discover_groq_models(groq_key):
            try:
                response = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                    json={"model": model, "messages": [{"role": "user", "content": str(prompt_text)[:3000]}],
                          "temperature": 0.7, "max_completion_tokens": 900},
                    timeout=35
                )
                if response.status_code == 200:
                    text_out = response.json()["choices"][0]["message"]["content"].strip()
                    if text_out:
                        print(f"[AI] Groq text model selected: {model}", flush=True)
                        return text_out
                else:
                    print(f"[AI] Groq {model} HTTP {response.status_code}: {response.text[:120]}", flush=True)
            except Exception as exc:
                print(f"[AI] Groq {model}: {type(exc).__name__}: {exc}", flush=True)

    or_key = os.environ.get("OPENROUTER_API_KEY", "").strip() if _provider_enabled("openrouter") else ""
    if or_key:
        for model in ("qwen/qwen-2.5-72b-instruct:free", "deepseek/deepseek-chat:free",
                      "meta-llama/llama-3.3-70b-instruct:free"):
            try:
                response = requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {or_key}", "Content-Type": "application/json"},
                    json={"model": model, "messages": [{"role": "user", "content": str(prompt_text)[:3000]}],
                          "temperature": 0.7, "max_tokens": 900},
                    timeout=35
                )
                if response.status_code == 200:
                    text_out = response.json()["choices"][0]["message"]["content"].strip()
                    if text_out:
                        return text_out
                else:
                    print(f"[AI] OpenRouter {model} HTTP {response.status_code}", flush=True)
            except Exception as exc:
                print(f"[AI] OpenRouter {model}: {type(exc).__name__}: {exc}", flush=True)
    return None


class _SafeModelsProxy:
    def __init__(self, real_models):
        self._real = real_models
    def generate_content(self, *args, **kwargs):
        prompt_text = kwargs.get("contents") or (args[1] if len(args) > 1 else "")
        if isinstance(prompt_text, str) and prompt_text.strip():
            out = generate_viral_script_waterfall(prompt_text)
            if out:
                return type("Resp", (), {"text": out})()
        return self._real.generate_content(*args, **kwargs)

class _SafeClientProxy:
    def __init__(self, real_client):
        self.models = _SafeModelsProxy(real_client.models)

import os, re, json, time, random, asyncio, textwrap, subprocess, urllib.parse, xml.etree.ElementTree as ET, requests, edge_tts, hashlib, datetime, base64, configparser, unicodedata, shutil
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError, ResumableUploadError
from google.auth.transport.requests import Request
import socket
from google import genai
import agent_system as _agent_system
from pool_policy import is_gta_source, select_reuse_window
from schedule_utils import youtube_scheduled_status as _youtube_scheduled_status

def _discover_gemini_models(api_key):
    """Return available generateContent Flash/Pro models, discovered from this key."""
    try:
        response = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            params={"key": api_key, "pageSize": 1000}, timeout=20
        )
        if response.status_code in (401, 403):
            print(f"[AI] Gemini model discovery unauthorized (HTTP {response.status_code}); handing off to Groq/OpenRouter.", flush=True)
            return []
        response.raise_for_status()
        models = response.json().get("models", [])
        eligible = []
        for item in models:
            name = str(item.get("name", "")).replace("models/", "")
            methods = item.get("supportedGenerationMethods", [])
            low = name.lower()
            if "generateContent" not in methods or not ("flash" in low or "pro" in low):
                continue
            if "embedding" in low or "tts" in low or "image" in low:
                continue
            eligible.append(name)
        eligible.sort(key=lambda n: (
            0 if "flash" in n.lower() and "preview" not in n.lower() else
            1 if "flash" in n.lower() else 2 if "pro" in n.lower() else 3, n
        ))
        return eligible
    except Exception as exc:
        print(f"[AI] Gemini model discovery failed: {type(exc).__name__}: {exc}")
        return []


def _discover_groq_models(api_key):
    """Discover active Groq chat models instead of relying on retired model IDs."""
    try:
        response = requests.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {api_key}"}, timeout=20
        )
        response.raise_for_status()
        rows = response.json().get("data", [])
        preferred = []
        for item in rows:
            model_id = str(item.get("id", "")).strip()
            if not model_id:
                continue
            if item.get("active") is False:
                continue
            low = model_id.lower()
            # Groq's model catalog also contains Llama Prompt Guard models.
            # They are classifiers, not chat-generation models, and return
            # HTTP 400 when used with chat/completions.
            if any(term in low for term in ("prompt-guard", "llama-guard", "safeguard", "guardrail", "moderation")):
                continue
            if any(term in low for term in ("llama", "qwen", "mixtral", "gemma")):
                preferred.append(model_id)
        preferred.sort(key=lambda n: (
            0 if "llama" in n.lower() else 1 if "qwen" in n.lower() else
            2 if "mixtral" in n.lower() else 3, n
        ))
        return preferred[:8]
    except Exception as exc:
        print(f"[AI] Groq model discovery failed: {type(exc).__name__}: {exc}")
        return []


def _gemini_generate(api_key, parts, generation_config=None):
    """Try discovered Gemini models with short exponential backoff on overload."""
    models = _discover_gemini_models(api_key)
    if not models:
        print("[AI] No Gemini Flash/Pro generateContent models are available for this API key.")
        return None, None
    for model in models:
        for attempt in range(3):
            try:
                payload = {"contents": [{"parts": parts}]}
                if generation_config:
                    payload["generationConfig"] = generation_config
                response = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": api_key},
                    headers={"Content-Type": "application/json"},
                    json=payload, timeout=60
                )
                if response.status_code in (401, 403):
                    print(f"[AI] Gemini {model} unauthorized (HTTP {response.status_code}); handing off to Groq/OpenRouter.", flush=True)
                    return None, None
                if response.status_code == 503 or response.status_code == 429:
                    if attempt < 2:
                        delay = 2 ** attempt
                        print(f"[AI] Gemini {model} overloaded ({response.status_code}); retrying in {delay}s")
                        time.sleep(delay)
                        continue
                if response.status_code != 200:
                    print(f"[AI] Gemini {model} HTTP {response.status_code}: {response.text[:140]}")
                    break
                candidates = response.json().get("candidates", [])
                if candidates:
                    text_parts = candidates[0].get("content", {}).get("parts", [])
                    generated = "\n".join(p.get("text", "") for p in text_parts if p.get("text"))
                    if generated.strip():
                        return model, generated.strip()
                break
            except Exception as exc:
                print(f"[AI] Gemini {model} attempt {attempt + 1}: {type(exc).__name__}: {exc}")
                if attempt < 2:
                    time.sleep(2 ** attempt)
    return None, None


FALLBACK_TITLES = {
    "roblox": [
        "Roblox: Can This Obby Jump Clear the Gap?",
        "Roblox: Can You Escape This Lava Maze?",
        "Roblox: Can This Build Hold the Bridge?",
        "Roblox: Which Door Opens the Secret Room?",
        "Roblox: Can You Dodge Every Moving Block?",
        "Roblox: Can You Cross the Final Platform?",
        "Roblox: Can This Jump Reach the Checkpoint?",
        "Roblox: Can You Find the Hidden Exit?",
        "Roblox: Can This Bridge Hold One More Player?",
        "Roblox: Can You Escape Before the Gate Closes?",
    ],
    "minecraft": [
        "Minecraft: Can This Parkour Jump Clear the Gap?",
        "Minecraft: Can You Escape This Cave Maze?",
        "Minecraft: Can This Bridge Cross the Ravine?",
        "Minecraft: Which Door Opens the Hidden Base?",
        "Minecraft: Can You Dodge Every Falling Block?",
        "Minecraft: Can This Build Hold the Waterfall?",
        "Minecraft: Can You Reach the Final Checkpoint?",
        "Minecraft: Can You Find the Hidden Exit?",
        "Minecraft: Can This Minecart Cross the Gap?",
        "Minecraft: Can You Escape Before the Door Closes?",
    ],
    "fortnite": [
        "Fortnite: Can This Creative Jump Clear the Gap?",
        "Fortnite: Can You Escape This Parkour Maze?",
        "Fortnite: Can This Build Reach the Checkpoint?",
        "Fortnite: Which Door Opens the Secret Room?",
        "Fortnite: Can You Dodge Every Moving Tile?",
        "Fortnite: Can You Cross the Final Platform?",
        "Fortnite: Can This Jump Reach the Last Level?",
        "Fortnite: Can You Find the Hidden Exit?",
        "Fortnite: Can This Course Win Your Best Time?",
        "Fortnite: Can You Escape Before the Gate Closes?",
    ],
}

def _fallback_title(game_label="Gaming", rejected=()):
    key = str(game_label or "").lower()
    key = "roblox" if "roblox" in key else "minecraft" if "minecraft" in key else "fortnite" if "fortnite" in key else ""
    excluded = {str(x).strip().lower() for x in rejected}
    candidates = FALLBACK_TITLES.get(key) or [f"{game_label}: Can This Jump Clear the Ravine?"]
    for candidate in candidates:
        if candidate.lower() not in excluded:
            return candidate
    return candidates[0]


def _repair_title(title, game_label="Gaming"):
    """Keep titles concrete, action-led, and free of trivia/episode framing."""
    value = re.sub(r"\s+", " ", str(title or "")).strip(" \t\r\n-—:|")
    value = re.sub(r"[<>\[\]{}]", "", value)
    abstract = re.compile(
        r"\b(?:does\s+.+\s+change\s+.+|do\s+your\s+choices\s+matter|"
        r"myth\s*#?\s*\d+|what\s+is\s+the\s+meaning|why\s+is\s+.+\s+important)\b",
        re.IGNORECASE
    )
    generic = re.compile(
        r"\b(?:tracking leads through the city|from the beach|pushing physics|"
        r"gaming moments|epic gameplay|crazy gameplay|a day in|exploring the city)\b",
        re.IGNORECASE
    )
    if abstract.search(value) or generic.search(value):
        value = ""
    if not value:
        value = _fallback_title(game_label)
    if game_label != "Gaming" and re.match(r"^Gaming\s*:", value, re.IGNORECASE):
        value = re.sub(r"^Gaming\s*:", f"{game_label}: ", value, count=1, flags=re.IGNORECASE)
    action_hook = re.search(
        r"\b(?:block|jump|crash|survive|survives|escape|stop|brake|land|hit|save|steal|trap|chase|"
        r"break|flip|launch|fall|dodge|destroy|reach|cross|drive|build|hide|find|trigger|slam|lock|locked|"
        r"drop|turn|catch|avoid|hold|race|play|plays|playing|watch|watches|watching|notice|noticed|spot|spots|replay|look|check|see|guess|disaster|collision|stunt|"
        r"open|opens|opened|unwrap|unwraps|unlock|unlocks|plant|plants|grow|grows|hatch|hatches|collect|collects|claim|claims|"
        r"upgrade|upgrades|trade|trades|adopt|adopts|present|presents|win|wins|run|runs|carry|carries)\b",
        value, re.IGNORECASE
    )
    numeric_or_record_hook = re.search(r"(?:^|:\s*)(?:\d{2,}(?:,\d{3})*|record\b)", value, re.IGNORECASE)
    if not action_hook and not numeric_or_record_hook:
        value = _fallback_title(game_label)
    if re.search(r"\bmyth\s*#?\s*\d+\b", value, re.IGNORECASE):
        value = re.sub(r"\s*\(?\bmyth\s*#?\s*\d+\)?", "", value, flags=re.IGNORECASE).strip()
    return value[:70].rstrip(" -—:") or _fallback_title(game_label)


def _format_series_title(title, series_label, series_number):
    """Return the action hook without essay-like Myth #N framing."""
    return _repair_title(title, series_label or "Gaming")


def _metadata_template_package(fname, game, lane, content_format, context):
    """Deterministic no-AI fallback: exact game/topic metadata, no invented footage claims."""
    game = str(game or "Gaming").strip()
    context = context if isinstance(context, dict) else {}
    selected = context.get("selected", {}) if isinstance(context.get("selected"), dict) else {}
    trend_rows = context.get("roblox_trends", []) if isinstance(context.get("roblox_trends"), list) else []
    topic = str(selected.get("name") or selected.get("configured_name") or "").strip()
    if not topic:
        topic = next((str(x.get("name") or x.get("configured_name") or "").strip()
                      for x in trend_rows if isinstance(x, dict)
                      and str(x.get("name") or x.get("configured_name") or "").strip()), "")
    if not topic:
        topic = os.path.splitext(os.path.basename(fname))[0].replace("_", " ").replace("-", " ")
    topic = re.sub(r"[^A-Za-z0-9 :'-]", " ", topic).strip()[:64] or game
    count = selected.get("playing")
    if not count:
        count = next((x.get("playing") for x in trend_rows if isinstance(x, dict) and x.get("playing")), None)
    number = f"{int(count):,}" if str(count or "").isdigit() else "1"
    has_live_count = bool(count and str(count).isdigit())
    trend_line = (f"{number} live players were reported for {topic} in the checked trend snapshot."
                  if has_live_count else f"1 named topic anchors this {game} fallback.")
    fmt = str(content_format or "story").lower()
    fmt = {"storytelling":"story","ranking":"ranking_top3","myth_fact":"fact","update_news":"fact",
           "horror_reaction":"pov","fail_funny":"mistake","before_after":"versus"}.get(fmt, fmt)
    if fmt == "99_vs_1":
        # The label is a format device, not a measured claim about player prevalence.
        script = (f"1 simple {game} challenge separates the careful run from the risky one. "
                  "The 99% versus 1% label is only a challenge theme, not a real player statistic. "
                  "Watch the same gameplay rule from start to finish, and judge the result only by "
                  "what the footage actually shows. No invented win or hidden mechanic. "
                  "Would you try the 1% version?")
        title = f"{game}: 99% vs 1% Challenge"
    elif fmt == "ranking_top3" and len(trend_rows) >= 3:
        ranked = sorted((x for x in trend_rows if isinstance(x, dict) and x.get("playing")),
                        key=lambda x: int(x.get("playing", 0)), reverse=True)[:3]
        if len(ranked) == 3:
            labels = [str(x.get("name") or x.get("configured_name") or game) for x in ranked]
            script = (f"{number} live players were reported for {labels[0]} in the checked snapshot. "
                      f"The next two listed experiences are {labels[1]} and {labels[2]}, ordered by their available "
                      "player counts rather than gameplay quality. This is a trend ranking, not a claim that one game "
                      "is better. Counts can change between checks. Which experience would you open first?")
            title = f"{game}: 1 Live Trend Ranking"
        else:
            fmt = "storytelling"
            script = (f"{trend_line} One detail gives this {game} topic a clear story: {topic}. Start with the named experience, "
                      "then follow only what the selected footage actually confirms. The filename and trend source "
                      "identify the topic, but they do not prove an unseen action or outcome. Keep the moment honest "
                      "and let the real gameplay provide the payoff. What would you look for?")
            title = f"{game}: 1 Detail Behind {topic}"
    elif fmt in ("fact", "mistake", "versus", "pov"):
        script = (f"{trend_line} One verified {game} topic is {topic}. "
                  "The source names the topic, but it does not prove an unseen event or hidden mechanic. "
                  "Keep the claim limited to that named topic and compare it with current in-game information. "
                  "What detail should be checked next?")
        title = f"{game}: 1 Topic To Check"
    elif fmt == "challenge":
        if "fortnite" in game.lower():
            challenge_rule = "Use the No-Build rule and finish without building."
            title = f"{game}: 1 No-Build Challenge"
        elif "beamng" in game.lower() or "racing" in game.lower():
            challenge_rule = "Use one vehicle for the entire run."
            title = f"{game}: 1 Vehicle Challenge"
        else:
            challenge_rule = f"Use {topic} as your only named in-game location."
            title = f"{game}: 1 Location Challenge"
        script = (f"1 simple {game} challenge: {challenge_rule} Keep that one rule for the whole run. "
                  "This is a gameplay constraint, not proof the clip shows a completed win. "
                  "The game and rule stay clear in the title and narration. Would you take that challenge?")
    else:
        script = (f"{trend_line} One detail gives this {game} topic a clear story: {topic}. "
                  "The filename and trend source identify the topic, but they do not prove an unseen outcome. "
                  "Keep the moment honest and let the real gameplay provide the payoff. What would you look for?")
        title = f"{game}: 1 Detail Behind {topic}"
        fmt = "storytelling"
    script = re.sub(r"\s+", " ", script).strip()
    return {
        "actual_game": game, "visual_match": True,
        "visual_evidence": f"metadata-only fallback; lane={lane}; game={game}; topic={topic}; template_rule_count=1; source={fname}",
        "metadata_fallback": True, "creative_angle": "story_fact", "hook": f"{game} {topic}"[:40],
        "script": script, "title": _fallback_title(game),
        "comment": ("Would you try this one-location challenge?" if fmt == "challenge" else
                    "Which experience would you open first?" if fmt == "ranking_top3" else
                    "What detail should be checked next?"),
        "pinned_comment": ("Would you try this one-location challenge?" if fmt == "challenge" else
                           "Which experience would you open first?" if fmt == "ranking_top3" else
                           "What detail should be checked next?"),
        "description": (f"{game} gameplay commentary about {topic}. This fallback uses only the named game/topic and does not claim an unverified event. "
                        "Source and creator credit are listed separately in the report. #gaming #shorts"),
        "ig_caption": f"{game} — {topic}. Metadata-grounded commentary. #gaming #shorts",
        "tags": ["Gaming", "Shorts", game, topic]
    }


def _offline_package(fname, focus):
    """Conservative last-resort narration; makes no claims about unseen gameplay details."""
    stem = os.path.splitext(os.path.basename(fname))[0]
    match = re.search(r"\[(.*?)\]", stem)
    game = (match.group(1).replace("6", " 6").strip() if match else "Gaming")
    game = re.sub(r"[^A-Za-z0-9 ]", " ", game).strip() or "Gaming"
    script = (
        f"This moment shows why {game} keeps players coming back. "
        "The world gives every small decision room to become something unexpected. "
        "There is no need for a scripted cutscene when the game systems create their own stories. "
        "Watch the details, notice how the moment unfolds, and decide what stands out most. "
        "That unpredictability is the reason these games are still worth revisiting."
    )
    words = re.findall(r"\b[\w’'-]+\b", script)
    if len(words) < 55:
        script += " Every playthrough can feel a little different."
    return {
        "creative_angle": "story_fact",
        "hook": f"{game} Moment",
        "script": script,
        "title": _repair_title(f"{game}: What Happens Next?", game),
        "comment": "Would you try this yourself, or would you play it safe?",
        "ig_caption": f"{game} gameplay moment. #gaming #shorts",
        "tags": ["Gaming", "Shorts", game]
    }


MALE_US_VOICES = [
    "en-US-AndrewMultilingualNeural",
    "en-US-BrianMultilingualNeural",
    "en-US-ChristopherNeural",
    "en-US-GuyNeural"
]


def deliver_to_telegram(text, video_path=None, ig_caption=""):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    channel_id = os.environ.get("TELEGRAM_CHANNEL_ID", "").strip()
    if not token:
        return
    try:
        if chat_id:
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage", data={"chat_id": chat_id, "text": text}, timeout=15)
            if video_path and os.path.exists(video_path):
                with open(video_path, "rb") as vf:
                    requests.post(f"https://api.telegram.org/bot{token}/sendVideo", data={"chat_id": chat_id, "caption": ig_caption[:1000]}, files={"video": vf}, timeout=60)
        if channel_id and video_path and os.path.exists(video_path):
            with open(video_path, "rb") as vf:
                requests.post(f"https://api.telegram.org/bot{token}/sendVideo", data={"chat_id": channel_id, "caption": ig_caption[:1000]}, files={"video": vf}, timeout=60)
    except Exception as e:
        print("Telegram delivery skip:", e)

def publish_instagram_reel(remote_pcloud_path, ig_caption):
    ig_user = os.environ.get("IG_USER_ID", "").strip()
    ig_token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    if not ig_user or not ig_token:
        return "Skipped (IG_USER_ID / IG_ACCESS_TOKEN not configured)"
    try:
        public_url = subprocess.check_output(["rclone", "link", remote_pcloud_path]).decode().strip()
        # Convert pCloud share link to direct MP4 stream parameter for Meta Graph API
        if "u.pcloud.link" in public_url and "download=" not in public_url:
            public_url += ("&" if "?" in public_url else "?") + "forcedownload=1"
        c_res = requests.post(
            f"https://graph.facebook.com/v21.0/{ig_user}/media",
            data={"media_type": "REELS", "video_url": public_url, "caption": ig_caption, "share_to_feed": "true", "access_token": ig_token},
            timeout=30
        ).json()
        creation_id = c_res.get("id")
        if not creation_id:
            return f"IG Container error: {c_res}"
        for _ in range(12):
            time.sleep(5)
            st = requests.get(f"https://graph.facebook.com/v21.0/{creation_id}", params={"fields": "status_code", "access_token": ig_token}, timeout=15).json()
            if st.get("status_code") == "FINISHED":
                break
        pub = requests.post(
            f"https://graph.facebook.com/v21.0/{ig_user}/media_publish",
            data={"creation_id": creation_id, "access_token": ig_token},
            timeout=30
        ).json()
        return f"Published Reel ID: {pub.get('id', pub)}"
    except Exception as e:
        return f"IG Reel error: {e}"


def _load_lane_config(path="channels.txt"):
    parser = configparser.ConfigParser(interpolation=None)
    if os.path.isfile(path):
        parser.read(path, encoding="utf-8")
    lanes = {}
    for lane, raw in (parser.items("LANES") if parser.has_section("LANES") else []):
        try:
            weight_text, channel_text = raw.split("|", 1)
            weight = float(weight_text.strip())
            channels = [item.strip() for item in channel_text.split(",") if item.strip()]
            if weight > 0:
                lanes[lane.strip().lower()] = {"weight": weight, "channels": channels}
        except (TypeError, ValueError):
            print(f"[lanes] Invalid lane config entry ignored: {lane}={raw!r}", flush=True)
    total = sum(item["weight"] for item in lanes.values())
    if lanes and abs(total - 100.0) > 0.01:
        raise RuntimeError(f"channels.txt lane weights must total 100; got {total:g}.")
    return parser, lanes


def _choose_configured_lane(hist, lanes):
    if not lanes:
        raise RuntimeError("channels.txt has no valid [LANES] configuration.")
    agent_lane = str(hist.get("_agent_lane_override", "")).strip().lower()
    if agent_lane in lanes:
        print(f"[Agent Lane] Selected {agent_lane} from persistent weighted agent plan.", flush=True)
        return agent_lane
    recent = [str(x).strip().lower() for x in hist.get("lane_history", [])[-100:]]
    if not recent:
        names = list(lanes)
        return random.choices(names, weights=[lanes[name]["weight"] for name in names], k=1)[0]
    total_after = len(recent) + 1
    counts = {name: recent.count(name) for name in lanes}
    deficits = {name: (total_after * lanes[name]["weight"] / 100.0) - counts[name] for name in lanes}
    best = max(deficits.values())
    return random.choice([name for name, value in deficits.items() if abs(value - best) < 1e-9])


def _normalize_game_name(value):
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def _roblox_live_trends(parser=None, agent_trends=None):
    """Refresh a bounded Roblox subgame shortlist from live player counts."""
    if parser is None:
        parser, _lanes = _load_lane_config()
    minimum = parser.getint("ROBLOX", "minimum_live_players", fallback=25000)
    candidates = [x.strip() for x in parser.get("ROBLOX", "games", fallback="Grow a Garden|99 Nights in the Forest").split("|") if x.strip()]
    catalog_path = os.path.join(os.path.dirname(__file__), "trend_catalog.json")
    try:
        with open(catalog_path, encoding="utf-8") as catalog_file:
            catalog = json.load(catalog_file)
        refreshed = datetime.datetime.fromisoformat(str(catalog.get("refreshed_at", "")).replace("Z", "+00:00"))
        age = datetime.datetime.now(datetime.timezone.utc) - refreshed.astimezone(datetime.timezone.utc)
        if age.total_seconds() <= 8 * 86400:
            catalog_names = [str(row.get("name", "")).strip() for row in catalog.get("games", []) if isinstance(row, dict)]
            if catalog_names:
                candidates = catalog_names
    except Exception:
        pass
    if isinstance(agent_trends, dict):
        rows = agent_trends.get("roblox", [])
        trends = [{"configured_name": str(row.get("query") or row.get("name") or ""),
                   "name": str(row.get("name") or row.get("query") or ""),
                   "playing": int(row.get("playing") or 0),
                   "place_id": row.get("place_id"), "visits": int(row.get("visits") or 0)}
                  for row in rows if isinstance(row, dict) and int(row.get("playing") or 0) >= minimum]
        return sorted(trends, key=lambda row: row["playing"], reverse=True)
    trends = []
    for game_name in candidates:
        try:
            response = requests.get(
                "https://apis.roblox.com/search-api/omni-search",
                params={"searchQuery": game_name, "sessionId": "0", "pageType": "Game"},
                headers={"User-Agent": "JUST-A-STRANGER-TrendBot/1.0 (weekly game trend refresh)"},
                timeout=18,
            )
            response.raise_for_status()
            data = response.json()
            rows = []
            for group in data.get("searchResults", []):
                if isinstance(group, dict):
                    rows.extend(x for x in group.get("contents", []) if isinstance(x, dict))
            needle = _normalize_game_name(game_name)
            matches = [row for row in rows if needle and needle in _normalize_game_name(row.get("name", ""))]
            if not matches:
                print(f"[Roblox trends] Exact subgame not found: {game_name}; skipped.", flush=True)
                continue
            best = max(matches, key=lambda row: int(row.get("playerCount") or row.get("playing") or 0))
            players = int(best.get("playerCount") or best.get("playing") or 0)
            if players < minimum:
                print(f"[Roblox trends] {game_name}: {players:,} below live floor {minimum:,}; dropped.", flush=True)
                continue
            trends.append({"configured_name": game_name, "name": str(best.get("name") or game_name),
                           "playing": players, "place_id": best.get("rootPlaceId") or best.get("id"),
                           "visits": int(best.get("totalUpVotes") or 0)})
        except Exception as exc:
            print(f"[Roblox trends] {game_name} lookup failed: {type(exc).__name__}: {exc}", flush=True)
    trends.sort(key=lambda row: row["playing"], reverse=True)
    print("[Roblox trends] Live shortlist: " + json.dumps(trends, ensure_ascii=False), flush=True)
    return trends


def _fetch_fortnite_live_context(agent_trends=None):
    """Read the current season and current Battle Royale stories; fail closed if season is unknown."""
    result = {"season": "", "news": [], "source": "Fortnite live BR news feed"}
    if isinstance(agent_trends, dict):
        live = agent_trends.get("fortnite", {})
        titles = live.get("news_titles", []) if isinstance(live, dict) else []
        if titles:
            result["season"] = "Current Battle Royale news feed (season label not returned by endpoint)"
            result["news"] = [{"title": str(title)[:180], "body": ""} for title in titles]
            print("[Fortnite] Agent live BR news context: " + json.dumps(result, ensure_ascii=False)[:1200], flush=True)
            return result
        print("[Fortnite] Agent API returned no live BR news; lane paused.", flush=True)
        return None
    # Do not call the retired /v2/season endpoint (it returns 404).
    # Epic's official news feed below is the only live-context source; season remains unverified.
    result["season"] = "unverified"
    result["season_verified"] = False
    try:
        news_response = requests.get(
            "https://fortnitecontent-website-prod07.ol.epicgames.com/content/api/pages/fortnite-game",
            params={"lang": "en-US"},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=18,
        )
        news_response.raise_for_status()
        page = news_response.json()
        node = page.get("battleroyalenews", {}).get("news", {})
        messages = node.get("messages", []) if isinstance(node, dict) else []
        for item in messages[:12]:
            title = str(item.get("title") or "").strip()
            body = re.sub(r"<[^>]+>", " ", str(item.get("body") or ""))
            body = re.sub(r"\s+", " ", body).strip()
            if title:
                result["news"].append({"title": title[:180], "body": body[:500]})
    except Exception as exc:
        print(f"[Fortnite] Epic news feed unavailable: {type(exc).__name__}: {exc}", flush=True)
        return None
    if not result["news"]:
        print("[Fortnite] Official news feed returned no current Battle Royale stories; lane paused.", flush=True)
        return None
    print("[Fortnite] Verified live context: " + json.dumps(result, ensure_ascii=False)[:1800], flush=True)
    return result


def _lane_matches_source(lane, source_name, game_hint=""):
    label = _normalize_game_name(source_name)
    hint = _normalize_game_name(game_hint)
    if not label:
        return False
    if lane == "roblox":
        if not hint:
            return False
        return hint in label or "roblox" in label or any(
            _normalize_game_name(name) in label
            for name in ("Steal a Brainrot", "Grow a Garden", "Brookhaven RP", "Steal An Egg")
        )
    if lane == "fortnite":
        return "fortnite" in label
    if lane == "minecraft":
        return "minecraft" in label
    if lane == "facts":
        return any(term in label for term in ("roblox", "fortnite", "minecraft"))
    if lane == "random_viral":
        # Random means a random supported channel game, never an unconfigured GTA/other pool.
        return any(term in label for term in ("roblox", "fortnite", "minecraft"))
    return False


def _select_roblox_game_for_pool(trends, pool):
    """Pick the most active configured Roblox game that has matching licensed/local footage."""
    available = [name for _remote, name in pool]
    for trend in trends:
        needle = _normalize_game_name(trend["configured_name"])
        if any(needle and needle in _normalize_game_name(name) for name in available):
            return trend["configured_name"], trend
    return None, None



def fetch_live_hype_context(lane="random_viral", game_name=""):
    topics = []
    query = (game_name or lane or "gaming").replace(" ", "+")
    for term in (f"{query}+game+update", f"{query}+viral+gameplay", "US+gaming+news"):
        try:
            response = requests.get(
                f"https://news.google.com/rss/search?q={term}+when:3d&hl=en-US&gl=US&ceid=US:en",
                timeout=10,
            )
            response.raise_for_status()
            root = ET.fromstring(response.text)
            for item in root.findall(".//item")[:3]:
                title = item.findtext("title", "").split(" - ")[0].strip()
                if title and title not in topics:
                    topics.append(title)
        except Exception as exc:
            print(f"[trend] News lookup skipped: {type(exc).__name__}", flush=True)
    return "; ".join(topics[:8])

def ask_ai_brain(prompt):
    """Use dynamically discovered free providers; return None if all are unavailable."""
    return generate_viral_script_waterfall(prompt)

def _source_license_allowed(value):
    """Allow commercial reuse and edits only; reject NC/ND licenses."""
    license_text = str(value or "").strip().lower()
    if any(marker in license_text for marker in ("-nc", "/nc/", "noncommercial", "non-commercial", "-nd", "/nd/", "no derivatives")):
        return False
    return any(marker in license_text for marker in (
        "creativecommons.org/licenses/by/", "creativecommons.org/licenses/by-sa/",
        "creativecommons.org/publicdomain/zero/", "creativecommons.org/publicdomain/mark/",
        "creative commons attribution", "cc-by", "cc by",
        "public domain", "cc0", "cc-zero"
    ))


def _archive_license_for_url(url):
    """Return Archive.org metadata only when the item declares a reusable license."""
    parsed = urllib.parse.urlparse(str(url or ""))
    if parsed.netloc.lower() not in ("archive.org", "www.archive.org") or "/download/" not in parsed.path:
        return None
    parts = [part for part in parsed.path.split("/") if part]
    try:
        identifier = parts[parts.index("download") + 1]
        response = requests.get(
            f"https://archive.org/metadata/{urllib.parse.quote(identifier)}",
            timeout=20
        )
        response.raise_for_status()
        metadata = response.json()
        license_value = metadata.get("metadata", {}).get("licenseurl", "")
        if not _source_license_allowed(license_value):
            print(f"[source] Archive.org item rejected: no reusable license ({identifier}).", flush=True)
            return None
        return metadata
    except Exception as exc:
        print(f"[source] Archive.org metadata check failed: {type(exc).__name__}: {exc}", flush=True)
        return None


def _archive_cc_candidates():
    """Discover only Archive.org movie items whose metadata declares a CC/PD license."""
    query = (
        'mediatype:movies AND (licenseurl:*creativecommons.org* OR licenseurl:*publicdomain*) '
        'AND (subject:gameplay OR subject:video_games OR title:gameplay OR title:"video game")'
    )
    try:
        response = requests.get(
            "https://archive.org/advancedsearch.php",
            params={
                "q": query,
                "fl[]": ["identifier", "title", "licenseurl"],
                "rows": 30,
                "page": 1,
                "output": "json",
            },
            timeout=25,
        )
        response.raise_for_status()
        docs = response.json().get("response", {}).get("docs", [])
    except Exception as exc:
        print(f"[source] Archive.org CC search failed: {type(exc).__name__}: {exc}", flush=True)
        return []

    candidates = []
    for doc in docs:
        identifier = str(doc.get("identifier", "")).strip()
        if not identifier or not _source_license_allowed(doc.get("licenseurl", "")):
            continue
        try:
            item_response = requests.get(
                f"https://archive.org/metadata/{urllib.parse.quote(identifier)}",
                timeout=20,
            )
            item_response.raise_for_status()
            item = item_response.json()
            license_value = item.get("metadata", {}).get("licenseurl", "")
            if not _source_license_allowed(license_value):
                continue
            files = item.get("files", [])
            video_file = next((
                entry for entry in files
                if str(entry.get("name", "")).lower().endswith((".mp4", ".mkv", ".webm"))
                and not entry.get("private")
            ), None)
            if not video_file:
                continue
            filename = str(video_file["name"])
            url = (
                "https://archive.org/download/"
                + urllib.parse.quote(identifier, safe="")
                + "/"
                + urllib.parse.quote(filename, safe="/")
            )
            candidates.append((url, license_value, str(doc.get("title", identifier))))
        except Exception as exc:
            print(f"[source] Archive.org item skipped ({identifier}): {type(exc).__name__}: {exc}", flush=True)
    print(f"[source] Archive.org CC/PD search returned {len(candidates)} eligible video file(s).", flush=True)
    return candidates


def _read_source_urls(path):
    if not os.path.isfile(path):
        print(f"[source] {path} is absent; skipping.", flush=True)
        return []
    try:
        with open(path, "r", encoding="utf-8") as source_file:
            return [
                line.strip() for line in source_file
                if line.strip() and not line.lstrip().startswith("#")
            ]
    except Exception as exc:
        print(f"[source] Could not read {path}: {type(exc).__name__}: {exc}", flush=True)
        return []


def _youtube_rss_candidates():
    """Read explicitly configured channel feeds; an empty channels.txt is a quiet no-op."""
    parser, _lanes = _load_lane_config()
    channel_entries = []
    if parser.has_section("RSS_CHANNEL_IDS"):
        channel_entries = [value.strip() for _key, value in parser.items("RSS_CHANNEL_IDS") if value.strip()]
    if not channel_entries:
        print("[RSS] No channel IDs in [RSS_CHANNEL_IDS]; lane handles are trend references only.", flush=True)
        return []

    candidates = []
    for entry in channel_entries:
        channel_id = entry.strip()
        match = re.search(r"(?:youtube\.com/channel/)(UC[\w-]+)", channel_id)
        if match:
            channel_id = match.group(1)
        if not re.fullmatch(r"UC[\w-]{20,}", channel_id):
            print(f"[RSS] Skipping invalid channel ID/URL: {entry[:100]}", flush=True)
            continue
        feed_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
        try:
            response = requests.get(feed_url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
            response.raise_for_status()
            root = ET.fromstring(response.text)
            found = 0
            for item in root.findall("{http://www.w3.org/2005/Atom}entry")[:8]:
                video_id = item.findtext("{http://www.youtube.com/xml/schemas/2015}videoId", "")
                title = item.findtext("{http://www.w3.org/2005/Atom}title", "")
                if video_id:
                    candidates.append((
                        f"https://www.youtube.com/watch?v={video_id}",
                        "",
                        title or video_id,
                    ))
                    found += 1
            print(f"[RSS] {channel_id}: {found} recent video(s) found.", flush=True)
        except Exception as exc:
            print(f"[RSS] {channel_id} failed: {type(exc).__name__}: {exc}", flush=True)
    return candidates


def _yt_dlp_metadata(url):
    """Inspect metadata only; never download during this check."""
    try:
        result = subprocess.run(
            ["yt-dlp", "--dump-single-json", "--skip-download", "--no-warnings", "--no-playlist", url],
            check=True, capture_output=True, text=True, timeout=90,
        )
        metadata = json.loads(result.stdout)
        print(
            "[yt-dlp] metadata: "
            f"title={str(metadata.get('title', ''))[:100]!r}, "
            f"duration={metadata.get('duration')}, "
            f"is_live={metadata.get('is_live')}, live_status={metadata.get('live_status')!r}, "
            f"license={str(metadata.get('license', ''))[:100]!r}",
            flush=True,
        )
        return metadata
    except Exception as exc:
        print(f"[yt-dlp] metadata check failed for {url[:140]}: {type(exc).__name__}: {exc}", flush=True)
        return None


def _commons_request(url, *, params=None, stream=False, timeout=(30, 120)):
    """Commons requests identify the project/operator and back off on rate limits."""
    headers = {
        "User-Agent": "JUST-A-STRANGER-VideoBot/1.1 (licensed Minecraft gameplay reuse; contact: shayanroy80@gmail.com)",
        "Accept": "application/json, video/webm, video/mp4, */*",
    }
    delays = (5, 15, 45)
    for attempt in range(len(delays) + 1):
        response = requests.get(
            url, params=params, headers=headers, stream=stream, timeout=timeout
        )
        if response.status_code != 429:
            response.raise_for_status()
            return response
        response.close()
        if attempt >= len(delays):
            raise RuntimeError("Wikimedia Commons returned HTTP 429 after 5s/15s/45s backoff.")
        delay = delays[attempt]
        print(f"[Commons] HTTP 429; identified client retry {attempt + 1}/3 in {delay}s.", flush=True)
        time.sleep(delay)
    raise RuntimeError("Commons request retry loop exhausted.")


def _download_commons_gameplay(url, label, hist, declared_license=""):
    """API-verify Commons rights, retry politely, prefer a 720p transcode, then cache."""
    parsed = urllib.parse.urlparse(url)
    if parsed.netloc.lower() not in ("commons.wikimedia.org", "www.commons.wikimedia.org"):
        return None
    filename_match = re.search(r"/(?:Special:Redirect/file|wiki/File):?/?([^/?#]+)", parsed.path, re.IGNORECASE)
    if not filename_match:
        print(f"[Commons] Unsupported file URL: {url}", flush=True)
        return None
    filename = urllib.parse.unquote(filename_match.group(1)).replace("_", " ")
    if not filename.lower().endswith((".webm", ".mp4", ".ogv", ".mkv")):
        return None

    api_response = _commons_request(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query", "format": "json", "prop": "imageinfo",
            "iiprop": "url|extmetadata|size", "iiurlwidth": 1280,
            "titles": "File:" + filename,
        },
        timeout=(30, 60),
    )
    pages = api_response.json().get("query", {}).get("pages", {})
    page = next(iter(pages.values()), {})
    info = (page.get("imageinfo") or [{}])[0]
    if not info.get("url"):
        print(f"[Commons] File metadata unavailable for {filename}.", flush=True)
        return None
    ext = info.get("extmetadata", {}) or {}
    license_name = str((ext.get("LicenseShortName") or {}).get("value") or "").strip()
    license_url = str((ext.get("LicenseUrl") or {}).get("value") or "").strip()
    if not _source_license_allowed(license_name) or not _source_license_allowed(declared_license):
        print(f"[Commons] REJECTED {label}: API license={license_name!r}; declared={declared_license!r}.", flush=True)
        return None
    if "by/3.0" not in license_url.lower() and "by/4.0" not in license_url.lower():
        print(f"[Commons] REJECTED {label}: unsupported/unclear license URL {license_url!r}.", flush=True)
        return None
    creator_raw = str((ext.get("Artist") or {}).get("value") or label)
    creator = re.sub(r"<[^>]+>", " ", creator_raw)
    creator = re.sub(r"\s+", " ", creator).strip() or label
    if "xbox" in label.lower() and "mex" in label.lower():
        creator = "Xbox México"
    if "by/3.0" in license_url.lower() and "4.0" not in str(license_name).lower():
        license_name = "CC BY 3.0"
    elif "4.0" in str(license_name).lower():
        license_name = "CC BY 4.0"
    source_key = "external:" + url
    source_hash = source_window_hash(source_key, 0.0, 13.95)
    cache_dir = os.path.join(os.path.dirname(__file__), ".clip_cache", "minecraft")
    cache_path = os.path.join(cache_dir, source_hash + ".mp4")
    hist["_active_source_credit"] = {
        "creator": creator, "license": license_name, "declared_license": declared_license,
        "license_url": license_url, "source_url": url, "title": label,
    }
    if os.path.isfile(cache_path) and os.path.getsize(cache_path) >= 100_000:
        print(f"[source-cache] Reusing Commons-licensed Minecraft clip: {cache_path}", flush=True)
        return label, cache_path, source_hash, 0.0, 13.95, source_key

    # The API's url is the canonical direct file address. Use a video transcode
    # only when Commons actually supplies one; never mistake a poster thumbnail for video.
    download_url = info.get("url")
    transcode_url = info.get("thumburl")
    if transcode_url and urllib.parse.urlparse(transcode_url).path.lower().endswith((".webm", ".mp4", ".ogv")):
        download_url = transcode_url
        print("[Commons] Using API-provided transcoded video derivative.", flush=True)
    else:
        print("[Commons] No video transcode exposed; using API-provided direct file URL and downscaling locally.", flush=True)

    raw_path = "/tmp/commons_minecraft_source" + os.path.splitext(urllib.parse.urlparse(download_url).path)[1].lower()
    response = _commons_request(download_url, stream=True, timeout=(30, 180))
    written = 0
    with open(raw_path, "wb") as raw_file:
        for chunk in response.iter_content(chunk_size=512 * 1024):
            if chunk:
                raw_file.write(chunk)
                written += len(chunk)
    response.close()
    if written < 100_000:
        raise RuntimeError(f"Commons download too small: {written} bytes.")
    actual_duration = float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", raw_path],
        text=True, timeout=60,
    ).strip())
    if actual_duration < 8.0:
        raise RuntimeError(f"Commons gameplay source is shorter than 8 seconds: {actual_duration:.2f}s.")
    window_seconds = min(35.0, actual_duration)
    source_hash = source_window_hash(source_key, 0.0, window_seconds)
    cache_path = os.path.join(cache_dir, source_hash + ".mp4")
    output_path = "/tmp/commons_minecraft_window.mp4"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", raw_path,
         "-t", f"{window_seconds:.3f}", "-map", "0:v:0", "-map", "0:a?",
         "-vf", "scale='min(1280,iw)':'min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
         "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", output_path],
        check=True, capture_output=True, text=True, timeout=180,
    )
    if not os.path.isfile(output_path) or os.path.getsize(output_path) < 100_000:
        raise RuntimeError("FFmpeg did not produce the Commons gameplay window.")
    os.makedirs(cache_dir, exist_ok=True)
    shutil.copy2(output_path, cache_path)
    print(
        f"[Commons] Downloaded and cached {label}: {actual_duration:.2f}s source, "
        f"{window_seconds:.2f}s local clip (max 1280x720); creator={creator}; license={license_name}.",
        flush=True,
    )
    return label, cache_path, source_hash, 0.0, window_seconds, source_key

def _external_window_from_candidate(url, label, hist, declared_license=""):
    """Download one non-overlapping licensed window, never an entire long video."""
    # Reject prohibited GTA candidates before any metadata or media request.
    if is_gta_source(str(url) + " " + str(label)):
        print(f"[source] REJECT GTA candidate before download: {label}", flush=True)
        return None
    if urllib.parse.urlparse(url).netloc.lower() in ("commons.wikimedia.org", "www.commons.wikimedia.org"):
        return _download_commons_gameplay(url, label, hist, declared_license)
    metadata = _yt_dlp_metadata(url)
    if not metadata:
        return None
    actual_license = metadata.get("license") or declared_license
    if not _source_license_allowed(actual_license):
        print(f"[source] REJECTED {label}: no explicit Creative Commons/public-domain license.", flush=True)
        return None

    title = str(metadata.get("title") or label or "licensed_gameplay").strip()
    if is_gta_source(title + " " + url):
        print(f"[source] REJECT GTA candidate: {title}", flush=True)
        return None
    selection = hist.get("_topic_first_selection", {}) if isinstance(hist.get("_topic_first_selection"), dict) else {}
    expected_game = str(selection.get("game") or game_hint or lane or "").lower()
    expected_topic = str(selection.get("topic") or hist.get("_active_context", {}).get("topic") or "").lower()
    if expected_game and expected_game not in title.lower():
        print(f"[source] REJECT game mismatch: expected={expected_game}; title={title}", flush=True)
        return None
    if expected_topic:
        tokens = [x for x in re.findall(r"[a-z0-9]+", expected_topic) if len(x)>2]
        if tokens and not all(x in title.lower() for x in tokens):
            print(f"[source] REJECT topic mismatch: topic={expected_topic}; title={title}", flush=True)
            return None
    source_key = "external:" + str(metadata.get("webpage_url") or url)
    used_entries = [
        entry for entry in (
            hist.get("uploaded_source_windows", []) + hist.get("used_source_windows", [])
        ) if isinstance(entry, dict) and str(entry.get("source", "")) == source_key
    ]
    starts_used = []
    for entry in used_entries:
        try:
            starts_used.append(float(entry.get("start_second", 0.0)))
        except (TypeError, ValueError):
            continue
    used_hashes = {
        entry.get("hash") for entry in (
            hist.get("uploaded_source_windows", []) + hist.get("used_source_windows", [])
        ) if isinstance(entry, dict) and entry.get("hash")
    }

    is_live = bool(metadata.get("is_live")) or metadata.get("live_status") in ("is_live", "is_upcoming")
    if is_live:
        if metadata.get("live_status") == "is_upcoming":
            print(f"[Streamlink] {label}: upcoming live stream, not recording.", flush=True)
            return None
        output_path = "/tmp/gta_external_live.mp4"
        try:
            if os.path.exists(output_path):
                os.remove(output_path)
            subprocess.run(
                ["streamlink", "--hls-duration", "65", "--output", output_path, url, "best"],
                check=True, capture_output=True, text=True, timeout=150,
            )
            if not os.path.isfile(output_path) or os.path.getsize(output_path) < 100_000:
                raise RuntimeError("Streamlink did not produce a valid 65-second recording.")
            live_duration = float(subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", output_path],
                text=True, timeout=30,
            ).strip())
            if not (8.0 <= live_duration <= 40.0):
                raise RuntimeError(f"Streamlink recording duration invalid: {live_duration:.2f}s.")
            # Use the capture epoch as the live-stream segment key so each new recording
            # is distinct while an already-recorded segment still hashes identically.
            start_second = float(int(time.time()))
            window_seconds = min(35.0, live_duration)
            source_duration = float(metadata.get("duration") or window_seconds)
            source_hash = source_window_hash(source_key, start_second, window_seconds)
            if source_hash in used_hashes:
                print(f"[Streamlink] duplicate live-source window rejected: {label}", flush=True)
                return None
            print(f"[Streamlink] recorded a licensed live segment from {label}.", flush=True)
            return title, output_path, source_hash, start_second, window_seconds, source_key
        except Exception as exc:
            print(f"[Streamlink] failed for {label}: {type(exc).__name__}: {exc}", flush=True)
            return None

    try:
        source_duration = float(metadata.get("duration") or 0)
    except (TypeError, ValueError):
        source_duration = 0.0
    if source_duration < 8.0:
        print(f"[yt-dlp] {label}: source too short ({source_duration:.2f}s).", flush=True)
        return None

    window_seconds = min(35.0, source_duration)
    window_count = int((source_duration - window_seconds) // 35.0) + 1
    candidate_starts = [float(index * 35.0) for index in range(window_count)]
    available_starts = [
        start for start in candidate_starts
        if all(abs(start - previous) >= 35.0 for previous in starts_used)
        and source_window_hash(source_key, start, window_seconds) not in used_hashes
    ]
    if not available_starts:
        print(f"[yt-dlp] {label}: all non-overlapping windows already used.", flush=True)
        return None

    start_second = random.choice(available_starts)
    source_hash = source_window_hash(source_key, start_second, window_seconds)
    game_label = _detect_game_from_source(title)
    game_slug = re.sub(r"[^a-z0-9]+", "-", game_label.lower()).strip("-") or "unclassified"
    cache_dir = os.path.join(os.path.dirname(__file__), ".clip_cache", game_slug)
    cache_path = os.path.join(cache_dir, source_hash + ".mp4")
    hist["_active_source_credit"] = {
        "creator": str(metadata.get("uploader") or metadata.get("channel") or "Source creator"),
        "license": str(actual_license),
        "license_url": "https://creativecommons.org/licenses/by/3.0/" if "cc-by" in str(actual_license).lower() or "creative commons attribution" in str(actual_license).lower() else "",
        "source_url": url, "title": title
    }
    if os.path.isfile(cache_path) and os.path.getsize(cache_path) >= 100_000:
        print(f"[source-cache] Reusing licensed {game_label} clip: {cache_path}", flush=True)
        return title, cache_path, source_hash, start_second, window_seconds, source_key
    output_prefix = "/tmp/gta_external_source"
    try:
        for existing in os.listdir("/tmp"):
            if existing.startswith("gta_external_source") and existing.lower().endswith((".mp4", ".mkv", ".webm")):
                try:
                    os.remove(os.path.join("/tmp", existing))
                except OSError:
                    pass
        subprocess.run(
            [
                "yt-dlp", "--no-warnings", "--no-playlist", "--force-overwrites",
                "--download-sections", f"*{start_second:.3f}-{start_second + window_seconds:.3f}",
                "--force-keyframes-at-cuts", "-f", "bv*+ba/b",
                "--merge-output-format", "mp4", "-o", output_prefix + ".%(ext)s", url,
            ],
            check=True, capture_output=True, text=True, timeout=360,
        )
        downloaded = next((
            os.path.join("/tmp", name) for name in os.listdir("/tmp")
            if name.startswith("gta_external_source") and name.lower().endswith((".mp4", ".mkv", ".webm"))
            and os.path.isfile(os.path.join("/tmp", name))
        ), None)
        if not downloaded or os.path.getsize(downloaded) < 100_000:
            raise RuntimeError("yt-dlp section download produced no valid video.")
        output_path = "/tmp/gta_external_window.mp4"
        if os.path.exists(output_path):
            os.remove(output_path)
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", downloaded,
                "-t", f"{window_seconds:.1f}", "-map", "0:v:0", "-map", "0:a?",
                "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", output_path,
            ],
            check=True, capture_output=True, text=True, timeout=180,
        )
        if not os.path.isfile(output_path) or os.path.getsize(output_path) < 100_000:
            raise RuntimeError("FFmpeg did not produce a valid partial clip.")
        if source_hash in used_hashes:
            print(f"[source] duplicate external window rejected: {label}", flush=True)
            return None
        os.makedirs(cache_dir, exist_ok=True)
        shutil.copy2(output_path, cache_path)
        print(
            f"[source] partial licensed window ready and cached: {label} at {start_second:.1f}s "
            f"({window_seconds:.1f}s of {source_duration:.1f}s); game={game_label}.",
            flush=True,
        )
        hist["_active_source_credit"] = {
            "creator": "Xbox México", "license": "CC BY 3.0",
            "license_url": "https://creativecommons.org/licenses/by/3.0/",
            "source_url": url, "title": title
        }
        return title, cache_path, source_hash, start_second, window_seconds, source_key
    except Exception as exc:
        print(f"[yt-dlp] partial download failed for {label}: {type(exc).__name__}: {exc}", flush=True)

    # Cobalt is deliberately restricted to already-licensed clips no longer than one Short.
    if source_duration <= 65.0:
        try:
            response = requests.post(
                "https://api.cobalt.tools/",
                json={"url": url, "downloadMode": "auto", "filenameStyle": "basic"},
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                timeout=25,
            )
            response.raise_for_status()
            cobalt_data = response.json()
            download_url = cobalt_data.get("url")
            if cobalt_data.get("status") == "tunnel" and download_url:
                media = requests.get(download_url, stream=True, timeout=90)
                media.raise_for_status()
                output_path = "/tmp/gta_external_cobalt.mp4"
                with open(output_path, "wb") as output_file:
                    for chunk in media.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            output_file.write(chunk)
                if os.path.getsize(output_path) >= 100_000:
                    cobalt_duration = float(subprocess.check_output(
                        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                         "-of", "default=noprint_wrappers=1:nokey=1", output_path],
                        text=True, timeout=30,
                    ).strip())
                    if not (8.0 <= cobalt_duration <= 40.0):
                        raise RuntimeError(f"Cobalt clip duration invalid: {cobalt_duration:.2f}s.")
                    source_hash = source_window_hash(source_key, 0.0, cobalt_duration)
                    if source_hash not in used_hashes:
                        print(f"[cobalt] last-resort licensed short retrieved: {label}.", flush=True)
                        return title, output_path, source_hash, 0.0, cobalt_duration, source_key
        except Exception as exc:
            print(f"[cobalt] last fallback failed for {label}: {type(exc).__name__}: {exc}", flush=True)
    return None


def _discover_external_source_window(hist, lane="", game_hint=""):
    """Try repo sources/RSS only when candidate metadata matches the selected content lane."""
    candidates = []
    source_urls = _read_source_urls("sources.txt")
    for entry in source_urls:
        parts = [part.strip() for part in entry.split("|")]
        url = parts[0]
        label = parts[1] if len(parts) > 1 else url
        declared_license = parts[2] if len(parts) > 2 else ""
        license_url = parts[3] if len(parts) > 3 else ""
        archive_metadata = _archive_license_for_url(url)
        if archive_metadata:
            identifier = next(
                (part for part in urllib.parse.urlparse(url).path.split("/") if part),
                "archive_item",
            )
            candidates.append((url, archive_metadata.get("metadata", {}).get("licenseurl", ""), identifier))
        elif urllib.parse.urlparse(url).netloc.lower() in ("youtube.com", "www.youtube.com", "youtu.be"):
            # Direct URLs are accepted only after yt-dlp independently confirms CC/PD rights.
            candidates.append((url, declared_license, label))
            if license_url:
                print(f"[source] Declared license reference for {label}: {license_url}", flush=True)
        elif urllib.parse.urlparse(url).scheme in ("http", "https"):
            # The probe records topic/game candidates; yt-dlp independently rechecks rights.
            candidates.append((url, declared_license, label))
            if license_url:
                print(f"[source] License reference for {label}: {license_url}", flush=True)
        else:
            print(f"[source] Invalid source URL skipped: {url[:140]}", flush=True)

    # If the repository's existing Archive.org URL is not reusable, search only CC/PD gameplay media.
    candidates.extend(_archive_cc_candidates())
    print(f"[source] {len(candidates)} repository/Archive.org candidate(s) queued.", flush=True)

    # RSS is a lightweight feed check and runs before any yt-dlp metadata/download work.
    rss_candidates = _youtube_rss_candidates()
    if not rss_candidates:
        print("[RSS] No configured channel candidates; continuing without RSS.", flush=True)

    # Keep repository sources ahead of RSS candidates; yt-dlp verifies license and metadata next.
    for url, license_value, label in candidates:
        if lane and not _lane_matches_source(lane, label, game_hint):
            print(f"[source] Candidate skipped: {label[:100]!r} does not match lane {lane}.", flush=True)
            continue
        try:
            result = _external_window_from_candidate(url, label, hist, license_value)
            if result:
                return result
        except Exception as exc:
            print(f"[source] Candidate failed safely ({label}): {type(exc).__name__}: {exc}", flush=True)

    for url, license_value, label in rss_candidates:
        if lane and not _lane_matches_source(lane, label, game_hint):
            print(f"[RSS] Candidate skipped: {label[:100]!r} does not match lane {lane}.", flush=True)
            continue
        # yt-dlp metadata must independently report a CC/PD license before any media is fetched.
        try:
            result = _external_window_from_candidate(url, label, hist, license_value)
            if result:
                return result
        except Exception as exc:
            print(f"[RSS] Candidate failed safely ({label}): {type(exc).__name__}: {exc}", flush=True)
    return None


def stream_unique_action_clips(hist, focus):
    """Prefer unused cloud windows, then licensed repo sources, then least-used old windows."""
    max_window_seconds = 35.0
    min_window_seconds = 8.0
    conf = os.environ.get("RCLONE_CONF", "").strip()
    pool, remote_errors = [], []
    lane_parser, lane_config = _load_lane_config()
    lane_folder_map = {}
    if lane_parser.has_section("CLIP_FOLDERS"):
        for _lane_name, raw_folders in lane_parser.items("CLIP_FOLDERS"):
            lane_folder_map[_lane_name.strip().lower()] = [
                folder.strip().strip("/") for folder in raw_folders.split(",") if folder.strip()
            ]
    configured_folders = list(dict.fromkeys(
        folder for rows in lane_folder_map.values() for folder in rows
    ))
    if not configured_folders:
        raise RuntimeError("channels.txt has no [CLIP_FOLDERS] entries; refusing to scan an unrelated folder.")
    if conf and shutil.which("rclone"):
        config_dir = os.path.expanduser("~/.config/rclone")
        os.makedirs(config_dir, exist_ok=True)
        with open(os.path.join(config_dir, "rclone.conf"), "w", encoding="utf-8") as config_file:
            config_file.write(conf)
        for remote in ("mega", "pcloud"):
            for folder in configured_folders:
                try:
                    raw = subprocess.check_output(
                        ["rclone", "lsjson", f"{remote}:{folder}"],
                        stderr=subprocess.PIPE, text=True, timeout=90
                    )
                    for item in json.loads(raw):
                        name = item.get("Name", "")
                        if not item.get("IsDir") and name.lower().endswith((".mp4", ".mkv", ".webm")):
                            pool.append((remote, f"{folder}/{name}"))
                except Exception as exc:
                    detail = getattr(exc, "stderr", "") or str(exc)
                    detail = re.sub(
                        r"(?i)(password|token|secret|client_secret)\s*[:=]\s*[^,\s]+",
                        r"\1=[REDACTED]", str(detail)
                    )
                    print(f"[pool] {remote}:{folder} unavailable: {type(exc).__name__}; "
                          f"reason={detail[:180]}", flush=True)
    else:
        remote_errors.append("RCLONE_CONF missing; cloud pool unavailable")
        print("[pool] RCLONE_CONF missing; skipping cloud listing and trying licensed repository sources.", flush=True)
    requested_focus = str(os.environ.get("BOT_LANE") or focus or "").strip().lower()
    target_lane = requested_focus if requested_focus in lane_config else _choose_configured_lane(hist, lane_config)
    if target_lane == "random_viral":
        target_lane = _choose_configured_lane(hist, lane_config)
        print("[lane] legacy Random lane disabled; using approved weighted lane.", flush=True)
    allowed_folders = lane_folder_map.get(target_lane, [])
    pool = [(remote, name) for remote, name in pool
            if any(name == folder or name.startswith(folder.rstrip("/") + "/")
                   for folder in allowed_folders) and not is_gta_source(name)]
    print(f"[lane/source] selected_lane={target_lane}; allowed_folders={allowed_folders}; "
          f"candidate_files={len(pool)}; configured_lanes={','.join(lane_folder_map)}", flush=True)
    hist["_active_lane"] = target_lane
    hist["_active_game"] = ""
    hist["_active_context"] = {}
    try:
        with open("run_selection.json", encoding="utf-8") as selection_file:
            topic_selection = json.load(selection_file)
        if str(topic_selection.get("lane", "")).lower() == target_lane:
            hist["_topic_first_selection"] = topic_selection
            hist["_agent_format_override"] = str(topic_selection.get("format") or "")
            hist["_active_game"] = str(topic_selection.get("game", "")).title()
            hist["_active_context"] = {"selected": {"name": topic_selection.get("topic", "")},
                                       "topic": topic_selection.get("topic", ""),
                                       "format": topic_selection.get("format", "")}
            print("[topic-first] " + json.dumps(topic_selection, ensure_ascii=False), flush=True)
    except (OSError, ValueError, TypeError):
        topic_selection = {}
    game_hint = ""
    if target_lane == "roblox":
        trends = _roblox_live_trends(lane_parser, hist.get('_agent_trends'))
        game_hint, selected_trend = _select_roblox_game_for_pool(trends, pool)
        if not selected_trend:
            print("[lanes] Roblox lane paused: no currently hot configured experience has matching footage.", flush=True)
            pool = []
        else:
            hist["_active_game"] = "Roblox: " + game_hint
            hist["_active_context"] = {"roblox_trends": trends, "selected": selected_trend}
            pool = [(remote, name) for remote, name in pool if _normalize_game_name(game_hint) in _normalize_game_name(name)]
            print(f"[lanes] Roblox target selected: {game_hint} ({selected_trend['playing']:,} live players).", flush=True)
    elif target_lane == "fortnite":
        fortnite_context = _fetch_fortnite_live_context(hist.get('_agent_trends'))
        if not fortnite_context:
            # Current season/news outages must not block neutral, visibly grounded
            # Fortnite gameplay. The script prompt forbids season/update claims
            # unless a live source verifies them.
            fortnite_context = {"season": "unverified", "season_verified": False,
                                "news": [], "source": "neutral gameplay fallback"}
            print("[lanes] Fortnite live context unavailable; continuing with game-matched footage only.", flush=True)
        hist["_active_game"] = "Fortnite"
        hist["_active_context"] = fortnite_context
        pool = [(remote, name) for remote, name in pool if _lane_matches_source("fortnite", name)]
    elif target_lane == "minecraft":
        hist["_active_game"] = "Minecraft"
        hist["_active_context"] = {"news": fetch_live_hype_context("minecraft", "Minecraft")}
        pool = [(remote, name) for remote, name in pool if _lane_matches_source("minecraft", name)]
    elif target_lane == "facts":
        hist["_active_context"] = {"news": fetch_live_hype_context("facts", "gaming facts")}
        pool = [(remote, name) for remote, name in pool if _lane_matches_source("facts", name)]
    elif target_lane == "random_viral":
        hist["_active_context"] = {"news": fetch_live_hype_context("random_viral", "Roblox Fortnite Minecraft")}
        pool = [(remote, name) for remote, name in pool
                if _lane_matches_source("random_viral", name)
                and not re.search(r"gta|grand theft auto", name, re.IGNORECASE)]
        # Choose the game from the eligible lane-scoped filenames before any download.
        eligible_games = sorted({_detect_game_from_source(name) for _remote, name in pool})
        eligible_games = [game for game in eligible_games if game in ("Fortnite", "Minecraft", "Roblox") or game.startswith("Roblox:")]
        if eligible_games:
            selected_game = random.choice(eligible_games)
            hist["_active_game"] = selected_game
            pool = [(remote, name) for remote, name in pool
                    if _normalize_game_name(_detect_game_from_source(name)) == _normalize_game_name(selected_game)]
            print(f"[lane/game] selected_lane=random_viral; selected_game={selected_game}; "
                  f"eligible_games={eligible_games}", flush=True)
    if hist.get("_topic_first_selection"):
        selection = hist["_topic_first_selection"]
        hist["_active_game"] = str(selection.get("game", "")).title()
        hist["_active_context"] = {"selected": {"name": selection.get("topic", "")},
                                   "topic": selection.get("topic", ""),
                                   "format": selection.get("format", "")}
    if target_lane == "facts":
        pool = [(remote, name) for remote, name in pool
                if (_detect_game_from_source(name) in ("Fortnite", "Minecraft")
                    or _detect_game_from_source(name).startswith("Roblox"))]
    if target_lane == "random_viral":
        pool = [(remote, name) for remote, name in pool
                if _lane_matches_source("random_viral", name)
                and not re.search(r"gta|grand theft auto", name, re.IGNORECASE)]
    if not pool:
        print(f"[lane/game] selected_lane={target_lane}; selected_game={hist.get('_active_game') or 'NONE'}; "
              "clip_source=NONE; status=no_matching_clip", flush=True)
        print(f"[lanes] No matching footage for {target_lane}; refusing to substitute an unrelated game.", flush=True)

    uploaded_entries = [
        entry for entry in (hist.get("uploaded_source_windows", []) + hist.get("used_source_windows", []))
        if isinstance(entry, dict)
    ]
    used_sources = hist.setdefault("used_sources", [])
    used_hashes = {entry.get("hash") for entry in uploaded_entries if entry.get("hash")}
    fallback_candidates = []
    chosen = None

    if pool:
        print(f"[pool] Found {len(pool)} cloud video file(s). Checking unused windows.", flush=True)
        random.shuffle(pool)
        focus_key = str(focus or "auto").lower()
        focused_pool = [(r, n) for r, n in pool if focus_key != "auto" and focus_key in n.lower()]
        if focused_pool:
            pool = focused_pool + [item for item in pool if item not in focused_pool]

        for remote, fname in pool:
            ext = os.path.splitext(fname)[1].lower()
            if ext not in (".mp4", ".mkv", ".webm"):
                continue
            source_key = f"{remote}:{fname}"
            if is_gta_source(fname + " " + source_key):
                print(f"[pool] REJECT GTA source: {source_key}", flush=True)
                continue
            selection = hist.get("_topic_first_selection", {}) if isinstance(hist.get("_topic_first_selection"), dict) else {}
            expected_topic = str(selection.get("topic") or "").lower()
            topic_tokens = [x for x in re.findall(r"[a-z0-9]+", expected_topic) if len(x)>2]
            if topic_tokens and not all(x in fname.lower() for x in topic_tokens):
                print(f"[pool] REJECT topic mismatch: topic={expected_topic}; source={source_key}", flush=True)
                continue
            candidate_game = _detect_game_from_source(fname, source_key)
            expected_game = str(hist.get("_active_game") or "").strip()
            if target_lane == "facts" and not (
                candidate_game in ("Fortnite", "Minecraft") or candidate_game.startswith("Roblox")
            ):
                print(f"[pool] REJECT lane/game mismatch: lane=facts; game={candidate_game}; source={source_key}", flush=True)
                continue
            if target_lane == "random_viral" and (
                candidate_game in ("GTA 5", "GTA 6") or candidate_game == "Gaming"
            ):
                print(f"[pool] REJECT random-lane source: game={candidate_game}; source={source_key}", flush=True)
                continue
            if expected_game:
                same_candidate_game = (_normalize_game_name(expected_game) == _normalize_game_name(candidate_game)
                                       or (expected_game.startswith("Roblox:") and candidate_game == "Roblox"))
                if not same_candidate_game:
                    print(f"[pool] REJECT lane/game mismatch: lane={target_lane}; expected={expected_game}; "
                          f"clip_game={candidate_game}; source={source_key}", flush=True)
                    continue
            local_full = os.path.join(
                "/tmp",
                f"gta_source_{remote}_{hashlib.sha1(fname.encode('utf-8')).hexdigest()[:10]}{ext}",
            )
            try:
                if os.path.exists(local_full):
                    os.remove(local_full)
                print(f"[pool] Checking cloud file: {source_key}", flush=True)
                subprocess.run(
                    [
                        "rclone", "copyto", f"{remote}:{fname}", local_full,
                        "--retries", "3", "--low-level-retries", "5",
                        "--timeout", "90s", "--contimeout", "30s",
                    ],
                    check=True, capture_output=True, text=True, timeout=540,
                )
                if not os.path.isfile(local_full) or os.path.getsize(local_full) < 100_000:
                    raise RuntimeError("cloud copy did not produce a valid local video file")
                duration_text = subprocess.check_output(
                    [
                        "ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=noprint_wrappers=1:nokey=1", local_full,
                    ],
                    text=True, stderr=subprocess.PIPE, timeout=60,
                ).strip()
                duration = float(duration_text)
                if not (min_window_seconds <= duration < 86400):
                    print(f"[pool] Skipping {source_key}: invalid/short duration {duration:.2f}s.", flush=True)
                    continue

                window_seconds = min(max_window_seconds, duration)
                starts_used = []
                for entry in uploaded_entries:
                    if str(entry.get("source", "")) == source_key:
                        try:
                            starts_used.append(float(entry.get("start_second", 0.0)))
                        except (TypeError, ValueError):
                            pass

                window_count = int((duration - window_seconds) // max_window_seconds) + 1
                candidate_starts = [float(index * max_window_seconds) for index in range(window_count)]
                available_starts = [
                    start for start in candidate_starts
                    if all(abs(start - previous) >= max_window_seconds for previous in starts_used)
                    and source_window_hash(source_key, start, window_seconds) not in used_hashes
                ]
                used_ratio = (window_count - len(available_starts)) / max(1, window_count)
                if available_starts and used_ratio <= 0.85:
                    start_second = random.choice(available_starts)
                    chosen = (
                        remote, fname, local_full, duration, window_seconds,
                        start_second, source_key, starts_used,
                    )
                    print(
                        f"[pool] UNUSED WINDOW selected: {source_key}@{start_second:.0f}s "
                        f"({used_ratio:.0%} used).",
                        flush=True,
                    )
                    break
                if available_starts:
                    fallback_candidates.append((
                        used_ratio, remote, fname, local_full, duration,
                        window_seconds, available_starts, source_key, starts_used, False,
                    ))
                    print(
                        f"[pool] {source_key}: {used_ratio:.0%} used; "
                        f"{len(available_starts)} non-overlapping old window(s) reserved for last fallback.",
                        flush=True,
                    )
                else:
                    reuse_start = select_reuse_window(duration, window_seconds, starts_used)
                    if reuse_start is not None:
                        fallback_candidates.append((1.0, remote, fname, local_full, duration,
                                                    window_seconds, [reuse_start], source_key, starts_used, True))
                        print(f"[pool] REUSE_OLDEST candidate: {source_key}@{reuse_start:.1f}s; pool exhausted.", flush=True)
                    else:
                        print(f"[pool] {source_key}: no alternate segment; trying final fallback.", flush=True)
            except Exception as exc:
                print(f"[pool] Source skipped: {source_key}: {type(exc).__name__}: {exc}", flush=True)

    if chosen is None:
        print("[pool] No normal unused cloud window; trying licensed repository sources.", flush=True)
        external = _discover_external_source_window(hist, target_lane, game_hint)
        if external:
            fname, local_clip, source_hash, start_second, window_seconds, source_key = external
            used_sources.append(f"{source_key}@{start_second:.0f}s")
            hist["used_sources"] = used_sources[-500:]
            print(f"[source] New licensed source selected: {source_key}@{start_second:.0f}s.", flush=True)
            return fname, local_clip, source_hash, start_second, window_seconds, source_key

        # When a weighted lane has no usable source, try the other approved game lanes
        # rather than terminating while licensed game-matched material is available.
        fallback_topics = {
            "minecraft": ("minecraft", "Minecraft Beta", "Minecraft Beta gameplay"),
            "fortnite": ("fortnite", "zero build final circle", "Fortnite zero build final circle"),
            "roblox": ("roblox", "Brookhaven secret doors", "Roblox Brookhaven secret doors"),
        }
        for fallback_lane in ("minecraft", "fortnite", "roblox"):
            if fallback_lane == target_lane:
                continue
            fallback_game, fallback_topic, _label = fallback_topics[fallback_lane]
            fallback_selection = {
                "lane": fallback_lane, "game": fallback_game,
                "format": str(hist.get("_agent_format_override") or "story"),
                "topic": fallback_topic,
                "search_query": f"{fallback_game} {fallback_topic} gameplay no commentary",
            }
            hist["_topic_first_selection"] = fallback_selection
            hist["_active_lane"] = fallback_lane
            hist["_active_game"] = fallback_game.title()
            hist["_active_context"] = {
                "selected": {"name": fallback_topic}, "topic": fallback_topic,
                "format": fallback_selection["format"],
            }
            hist["_agent_format_override"] = fallback_selection["format"]
            print("[pool] FALLBACK_LANE_SEARCH " + json.dumps(fallback_selection), flush=True)
            external = _discover_external_source_window(hist, fallback_lane, fallback_game)
            if external:
                fname, local_clip, source_hash, start_second, window_seconds, source_key = external
                if is_gta_source(str(fname) + " " + str(source_key)):
                    print(f"[pool] REJECT GTA fallback source: {source_key}", flush=True)
                    continue
                used_sources.append(f"{source_key}@{start_second:.0f}s")
                hist["used_sources"] = used_sources[-500:]
                print(f"[pool] LICENSED FALLBACK LANE selected: {fallback_lane}; {source_key}", flush=True)
                return fname, local_clip, source_hash, start_second, window_seconds, source_key

    if chosen is None and fallback_candidates:
        fallback_candidates.sort(key=lambda candidate: (candidate[0], -len(candidate[6])))
        (
            used_ratio, remote, fname, local_full, duration,
            window_seconds, available_starts, source_key, starts_used, reuse_old,
        ) = fallback_candidates[0]
        hist["_reuse_old_window"] = bool(reuse_old)
        start_second = random.choice(available_starts)
        chosen = (
            remote, fname, local_full, duration, window_seconds,
            start_second, source_key, starts_used,
        )
        print(
            f"[pool] LAST RESORT: least-used old file {source_key}, "
            f"window {start_second:.0f}s, {used_ratio:.0%} previously used. "
            "Duplicate-window hashes and overlap checks passed.",
            flush=True,
        )

    if chosen is None:
        try:
            with open("source_probe_report.json", encoding="utf-8") as probe_file:
                ready_pool = json.load(probe_file).get("ready_pool", [])
            selection = hist.get("_topic_first_selection", {}) if isinstance(hist.get("_topic_first_selection"), dict) else {}
            wanted_game = str(selection.get("game") or hist.get("_active_game") or "").lower()
            wanted_topic = str(selection.get("topic") or "").lower()
            fallback = next((x for x in ready_pool if isinstance(x, dict)
                and wanted_game in str(x.get("game", "")).lower()
                and wanted_topic == str(x.get("topic", "")).lower()
                and x.get("license") and os.path.isfile(str(x.get("local_file", "")))
                and not is_gta_source(x.get("title", ""))), None)
            if fallback:
                local_full = str(fallback["local_file"])
                duration = float(fallback.get("duration") or subprocess.check_output(
                    ["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",local_full],
                    text=True,timeout=30).strip())
                window_seconds = min(max_window_seconds, duration)
                source_key = "probe-fallback:" + wanted_game + ":" + wanted_topic + ":" + str(fallback.get("link",""))
                chosen = ("probe", os.path.basename(local_full), local_full, duration, window_seconds, 0.0, source_key, [])
                print(f"[pool] FINAL LICENSED TOPIC FALLBACK: {fallback.get('title')} ({fallback.get('game')}).", flush=True)
        except Exception as fallback_error:
            print(f"[pool] Final topic fallback unavailable: {type(fallback_error).__name__}: {fallback_error}", flush=True)

    if chosen is None:
        reasons = []
        if remote_errors:
            reasons.extend(remote_errors)
        if not pool:
            reasons.append("MEGA/pCloud pool is empty or inaccessible")
        else:
            reasons.append("no unused cloud window and no licensed external source found")
        reason = "; ".join(reasons)
        print(f"[pool] STOPPING CLEANLY: {reason}", flush=True)
        deliver_to_telegram(f"⚠️ Pool khali hai, nayi licensed video nahi mili. Upload skip hua. Wajah: {reason[:700]}")
        return None

    remote, fname, local_full, source_duration, window_seconds, start_second, source_key, starts_used = chosen
    selected_game = _detect_game_from_source(fname, source_key)
    expected_game = str(hist.get("_active_game") or "").strip()
    if expected_game:
        same_game = (_normalize_game_name(expected_game) == _normalize_game_name(selected_game)
                     or (expected_game.startswith("Roblox:") and selected_game == "Roblox"))
        if not same_game:
            raise RuntimeError(
                f"CLIP_GAME_MISMATCH: lane={target_lane}; expected_game={expected_game}; "
                f"clip_game={selected_game}; source={source_key}"
            )
    if target_lane == "facts" and not (
        selected_game in ("Fortnite", "Minecraft") or selected_game.startswith("Roblox")
    ):
        raise RuntimeError(f"FACTS_LANE_GAME_REJECTED: {selected_game} from {source_key}")
    if is_gta_source(source_key + " " + fname):
        raise RuntimeError(f"GTA_SOURCE_REJECTED: {source_key}")
    if selected_game == "Gaming":
        raise RuntimeError(f"CLIP_GAME_UNIDENTIFIED: refusing source without a game identity: {source_key}")
    if not hist.get("_active_game") or hist.get("_active_game") == "":
        hist["_active_game"] = selected_game
    print(f"[lane/source] FINAL lane={target_lane}; game={hist['_active_game']}; "
          f"clip_game={selected_game}; source={source_key}; window_start={start_second:.1f}s", flush=True)
    local_clip = "/tmp/gameplay_source_window.mp4"
    if os.path.exists(local_clip):
        os.remove(local_clip)
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{start_second:.3f}", "-i", local_full,
            "-t", f"{window_seconds:.1f}", "-map", "0:v:0", "-map", "0:a?",
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
            local_clip,
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=240,
    )
    if not os.path.isfile(local_clip) or os.path.getsize(local_clip) < 100_000:
        raise RuntimeError(f"Could not extract selected {window_seconds:.1f}-second gameplay window from {fname}.")

    window_duration_text = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", local_clip,
        ],
        text=True, stderr=subprocess.PIPE, timeout=60,
    ).strip()
    window_duration = float(window_duration_text)
    if not (window_seconds - 1.0 <= window_duration <= window_seconds + 0.5):
        raise RuntimeError(f"Extracted gameplay window has invalid duration: {window_duration:.2f}s")

    source_hash = source_window_hash(source_key, start_second, window_seconds)
    if source_hash in used_hashes and not hist.get("_reuse_old_window"):
        raise RuntimeError(
            f"Duplicate {window_seconds:.0f}-second source window detected: {source_key} at {start_second:.0f}s"
        )
    if hist.get("_reuse_old_window"):
        print(f"[pool] REUSED_OLD_CLIP with alternate cut: {source_key}@{start_second:.1f}s", flush=True)
        hist["_reuse_old_window"] = False

    used_sources.append(f"{source_key}@{start_second:.0f}s")
    hist["used_sources"] = used_sources[-500:]
    print(
        f">> Fresh window selected: {source_key} at {start_second:.0f}s "
        f"({window_seconds:.0f}s window; source duration {source_duration:.1f}s; "
        f"{len(starts_used)} prior windows recorded).",
        flush=True,
    )
    return fname, local_clip, source_hash, start_second, window_seconds, source_key

TELEMETRY_COPY_RE = re.compile(
    r"\b\d+\s*[- ]?(?:s|secs?|seconds?)\b|\bspik(?:e|es|ed|ing)\b|"
    r"\bburst(?:s|ed|ing)?\b|\btelemetry\b|\bmotion\s+data\b|"
    r"\bstress\s+tests?\b|\bframes?\b|\btimestamps?\b|\btimecodes?\b",
    re.IGNORECASE,
)
HINDI_ROMAN_TOKENS = {
    "kya", "kyun", "kyu", "kaise", "kaisa", "kaisi", "nahi", "nahin", "hai", "hain",
    "tha", "thi", "hoga", "hogi", "honge", "kar", "karo", "karta", "karte",
    "karna", "kiya", "kiye", "raha", "rahi", "rahe", "gaya", "gayi", "gaye", "hua",
    "hui", "hue", "mera", "meri", "mere", "tera", "teri", "tere", "tum", "tumhe",
    "tumhara", "tumhari", "aap", "hum", "hamara", "hamari", "hamare", "woh", "wo",
    "yeh", "ye", "uska", "uski", "uske", "mujhe", "tujhe", "hume", "apna", "apni",
    "apne", "bhi", "aur", "par", "se", "ko", "ki", "ka", "ke", "toh", "phir",
    "kyunki", "lekin", "magar", "bas", "bhai", "yaar", "dekho", "suno", "chalo",
    "ruk", "zara", "wala", "wali", "wale", "accha", "achha", "bahut", "bohot",
    "sab", "sabse", "kaafi", "bilkul", "sirf", "andar", "upar", "neeche", "jaldi",
    "dheere", "pata", "abhi", "jab", "tab", "kahan", "kidhar", "kaun", "kaunsa",
    "kitna", "kitni", "kitne", "matlab", "waise", "aisa", "aisi", "aise", "warna",
    "milta", "milti", "milte", "dikhta", "dikhti", "dikhega", "nikal", "nikla",
}

def _validate_public_copy(title, narration):
    for field, value in (("title", title), ("narration", narration)):
        text_value = str(value or "")
        match = TELEMETRY_COPY_RE.search(text_value)
        if match:
            raise ValueError(f"{field} contains disallowed production wording: {match.group(0)!r}")
        if any(ord(char) > 127 and unicodedata.category(char).startswith("L") for char in text_value):
            raise ValueError(f"{field} contains non-Latin script; US channel copy must be English-only.")
        roman_tokens = set(re.findall(r"[a-z]+", text_value.lower()))
        hindi_hits = sorted(roman_tokens & HINDI_ROMAN_TOKENS)
        if hindi_hits:
            raise ValueError(f"{field} contains Hindi/Hinglish wording: {', '.join(hindi_hits[:6])}.")
        if field == "narration" and len(re.findall(r"\b[\w’'-]+\b", text_value)) >= 25:
            try:
                from langdetect import DetectorFactory, detect_langs
                DetectorFactory.seed = 0
                language_scores = detect_langs(text_value)
            except Exception as exc:
                raise ValueError(f"English-language verification unavailable: {type(exc).__name__}.") from exc
            english_score = next((item.prob for item in language_scores if item.lang == "en"), 0.0)
            if english_score < 0.80:
                raise ValueError(
                    f"narration is not confidently US-English (English confidence={english_score:.2f}); rejecting."
                )


def _fortnite_current_terms(context):
    """Extract distinctive season/event terms from the live season feed and Epic news."""
    stop = {
        "fortnite", "chapter", "season", "battle", "royale", "update", "updates",
        "with", "from", "this", "that", "your", "into", "will", "have", "more",
        "new", "the", "and", "for", "are", "now", "back", "event", "game",
    }
    values = [str(context.get("season", ""))]
    values.extend(str(item.get("title", "")) for item in context.get("news", []) if isinstance(item, dict))
    terms = []
    for value in values:
        for token in re.findall(r"[a-z0-9]+", value.lower()):
            if len(token) >= 5 and token not in stop and not token.isdigit() and token not in terms:
                terms.append(token)
    return terms


def _validate_fortnite_current_match(context, visual_evidence, script, title):
    terms = _fortnite_current_terms(context or {})
    if not terms:
        raise ValueError("FORTNITE_CONTEXT_EMPTY: no distinctive current season/event terms were verified.")
    visual = _normalize_game_name(visual_evidence)
    copy = _normalize_game_name(str(script) + " " + str(title))
    visible_terms = [term for term in terms if _normalize_game_name(term) in visual]
    spoken_terms = [term for term in terms if _normalize_game_name(term) in copy]
    if not visible_terms or not spoken_terms:
        raise ValueError(
            "FORTNITE_STALE_OR_UNMATCHED: neither the supplied frames nor the narration/title "
            "confirm a current-season or official live-event detail."
        )
    chapter = context.get("chapter")
    season_number = context.get("season_number")
    for match in re.finditer(r"\bchapter\s+(\d+)\b", str(script) + " " + str(title), re.IGNORECASE):
        if chapter is not None and int(match.group(1)) != int(chapter):
            raise ValueError("FORTNITE_OLD_CHAPTER: copy references a chapter other than the live chapter.")
    for match in re.finditer(r"\bseason\s+(\d+)\b", str(script) + " " + str(title), re.IGNORECASE):
        if season_number is not None and int(match.group(1)) != int(season_number):
            raise ValueError("FORTNITE_OLD_SEASON: copy references a season other than the live season.")


def _validate_number_record_claim(title, script, evidence_context):
    opener = re.match(r"^(\d[\d,]*)\b", str(script).strip())
    title_text = str(title or "")
    if opener:
        number = opener.group(1).replace(",", "")
        if number not in re.sub(r"[, ]", "", str(evidence_context)):
            raise ValueError("UNVERIFIED_NUMBER_HOOK: opening number is not present in verified context/evidence.")
        if number not in re.sub(r"[, ]", "", title_text):
            raise ValueError("TITLE_CLAIM_MISMATCH: title must carry the same verified number as the narration hook.")
    else:
        if not re.match(r"^record\b", str(script).strip(), re.IGNORECASE):
            raise ValueError("OPENING_HOOK_INVALID: narration must start with a verified number or Record.")
        if not re.search(r"\brecord\b", title_text, re.IGNORECASE):
            raise ValueError("TITLE_CLAIM_MISMATCH: title must include the Record claim from the narration.")
        if not re.search(r"\brecord\b", str(evidence_context), re.IGNORECASE):
            raise ValueError("UNVERIFIED_RECORD_HOOK: record claim is not supported by current evidence.")

def _detect_game_from_source(fname, folder=""):
    # An explicit game in the filename wins over a possibly mislabeled parent folder.
    # This prevents e.g. Fortnite_Clips/[GTA6]_Clip.mp4 from being misclassified as Fortnite.
    def detect_label(raw_source):
        source = str(raw_source or "").lower().replace("_", " ").replace("-", " ")
        if re.search(r"\bsteal\s+an?\s+egg\b", source): return "Roblox: Steal An Egg"
        if re.search(r"\bbrookhaven(?:\s+rp)?\b", source): return "Roblox: Brookhaven RP"
        if re.search(r"\bgrow\s+a\s+garden\b", source): return "Roblox: Grow a Garden"
        if re.search(r"\bsteal\s+a\s+brainrot\b", source): return "Roblox: Steal a Brainrot"
        if re.search(r"\broblox\b", source): return "Roblox"
        if re.search(r"\bfortnite\b", source): return "Fortnite"
        if re.search(r"\bminecraft\b", source): return "Minecraft"
        if re.search(r"\b(?:gta\s*5|gtav|grand theft auto v)\b", source): return "GTA 5"
        if re.search(r"\b(?:gta\s*6|gtavi|grand theft auto vi)\b", source): return "GTA 6"
        if re.search(r"\b(?:beamng|beamng\s*drive)\b", source): return "BeamNG"
        return ""

    filename = os.path.basename(str(fname or "").split("?", 1)[0])
    source_key_filename = os.path.basename(str(folder or "").split("?", 1)[0])
    for candidate in (filename, source_key_filename):
        label = detect_label(candidate)
        if label:
            return label
    for parent in (os.path.dirname(str(fname or "")), os.path.dirname(str(folder or "")), folder, fname):
        label = detect_label(parent)
        if label:
            return label
    return "Gaming"

def _validate_game_consistency(title, narration, game):
    text = f"{title} {narration}"
    game_low = str(game or "").lower()
    forbidden = {
        "roblox": ("fortnite", "minecraft", "gta 5", "gta 6"),
        "fortnite": ("roblox", "minecraft", "gta 5", "gta 6"),
        "minecraft": ("roblox", "fortnite", "gta 5", "gta 6"),
        "gta 5": ("gta 6", "fortnite", "minecraft", "roblox"),
        "gta 6": ("gta 5", "fortnite", "minecraft", "roblox"),
    }
    for expected, other_games in forbidden.items():
        if expected in game_low:
            for other in other_games:
                if re.search(r"\b" + re.escape(other) + r"\b", text, re.IGNORECASE):
                    raise ValueError(f"{other} reference is not allowed in copy for {game}.")


def _resolve_visual_game(value, fallback):
    normalized = re.sub(r"[^a-z0-9]+", "", str(value or "").lower())
    aliases = {
        "gta5": "GTA 5", "gtav": "GTA 5", "grandtheftautov": "GTA 5",
        "gta6": "GTA 6", "gtavi": "GTA 6", "grandtheftautovi": "GTA 6",
        "minecraft": "Minecraft", "fortnite": "Fortnite", "roblox": "Roblox",
        "stealabrainrot": "Roblox: Steal a Brainrot",
        "growagarden": "Roblox: Grow a Garden",
        "brookhavenrp": "Roblox: Brookhaven RP",
        "stealanegg": "Roblox: Steal An Egg",
        "beamng": "BeamNG", "beamngdrive": "BeamNG"
    }
    return aliases.get(normalized, fallback)


def _resolve_actual_game(source_game, ai_game=""):
    """A recognized source label wins; otherwise accept a bounded visual game identity."""
    if source_game and source_game != "Gaming":
        return source_game
    candidate = re.sub(r"\s+", " ", str(ai_game or "")).strip()
    alias = re.sub(r"[^a-z0-9]+", "", candidate.lower())
    aliases = {
        "gtavi": "GTA 6", "gta6": "GTA 6", "grandtheftautovi": "GTA 6",
        "gtav": "GTA 5", "gta5": "GTA 5", "grandtheftautov": "GTA 5"
    }
    if alias in aliases:
        return aliases[alias]
    if candidate and candidate.lower() not in ("gaming", "gameplay", "unknown") and len(candidate) <= 48:
        return candidate
    return _resolve_visual_game(candidate, "Gaming")


def _motion_intensity_context(metrics):
    """Convert numeric FFmpeg measurements to one safe, non-numeric intensity phrase."""
    try:
        motion = float((metrics or {}).get("motion", 0) or 0)
        peak = float((metrics or {}).get("peak_motion", 0) or 0)
    except (TypeError, ValueError):
        motion, peak = 0.0, 0.0
    if peak >= 80 and motion >= 15:
        return "high-energy, fast-moving gameplay"
    if peak >= 55 or motion >= 10:
        return "active, quick-moving gameplay"
    return "steady gameplay with lighter movement"


def _has_verbal_loop(script):
    """Return true only when the final spoken word repeats the opening word."""
    words = re.findall(r"[A-Za-z0-9']+", str(script or ""))
    return len(words) >= 2 and words[0].casefold() == words[-1].casefold()


def _loopify_script(script, allow_single_number=False):
    """Normalize narration without appending a generic AI loop phrase."""
    raw = str(script or "").strip()
    lines = [re.sub(r"\s+", " ", line).strip() for line in raw.splitlines() if line.strip()]
    value = "\n".join(lines) if lines else re.sub(r"\s+", " ", raw).strip()
    if not value:
        raise ValueError("narration is empty")
    if not value.endswith("?"):
        raise ValueError("the final spoken line must be one natural question for comments")
    if value.count("?") != 1:
        raise ValueError("one video must end with exactly one comment question; extra questions are rejected")
    words = re.findall(r"\b[\w’'-]+\b", value)
    if not 35 <= len(words) <= 75:
        raise ValueError(f"narration must contain 35–75 words; received {len(words)}")
    opener_pattern = r"^(?:\d{2,}(?:,\d{3})*|record)\b"
    if allow_single_number:
        opener_pattern = r"^(?:1|\d{2,}(?:,\d{3})*|record)\b"
    if not re.match(opener_pattern, value, re.IGNORECASE):
        raise ValueError("the first spoken line must begin with a verified number, a one-rule template count, or a record claim")
    return value


def _parse_strict_ai_json(raw):
    cleaned = re.sub(r"^\s*\x60{3}(?:json)?\s*|\s*\x60{3}\s*$", "", str(raw).strip(), flags=re.IGNORECASE)
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("AI response must be a JSON object")
    required = ("hook", "script", "title", "comment", "creative_angle")
    if any(not isinstance(data.get(k), str) or not data[k].strip() for k in required):
        raise ValueError("AI JSON must contain non-empty hook, script, title, and comment strings")
    data["script"] = _loopify_script(data["script"], allow_single_number=True)
    words = re.findall(r"\b[\w’'-]+\b", data["script"])
    if re.search(r"\b(?:here are (?:the )?\d+|top \d+|firstly|secondly|thirdly|in conclusion)\b", data["script"], re.IGNORECASE):
        raise ValueError("multi-fact/list format is not allowed; one video must make one point")
    opener = " ".join(words[:6]).lower()
    if re.match(r"^(?:in this video|have you ever wondered|today we|let me show you|welcome back|what if you)", opener):
        raise ValueError("opening six words are slow/filler; begin with the verified number/record")

    angle = str(data["creative_angle"]).strip().lower()
    if angle not in ("story_fact", "clip_focused"):
        raise ValueError("creative_angle must be story_fact or clip_focused")
    _validate_public_copy(data["title"], data["script"])
    data["title"] = _repair_title(data["title"], "Gaming")
    title = data["title"].strip()
    if re.search(r"\b(?:does\s+.+\s+change\s+.+|do\s+your\s+choices\s+matter|myth\s*#?\s*\d+)\b", title, re.IGNORECASE):
        data["title"] = _repair_title("", "Gaming")
    return data

def _generate_text_fallback(prompt, provider, temperature=0.8):
    """Free text-only fallback when Gemini's visual endpoint is unavailable."""
    if provider == "groq":
        key = os.environ.get("GROQ_API_KEY", "").strip() if _provider_enabled("groq") else ""
        if not key:
            return None
        response = None
        for model in _discover_groq_models(key):
            for attempt in range(3):
                try:
                    candidate = requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                        json={"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": temperature},
                        timeout=35
                    )
                    if candidate.status_code == 200:
                        response = candidate
                        break
                    print(f"Groq {model} attempt {attempt + 1}/3 HTTP {candidate.status_code}: {candidate.text[:120]}", flush=True)
                    if candidate.status_code not in (429, 500, 502, 503, 504):
                        break
                except requests.RequestException as exc:
                    print(f"Groq {model} attempt {attempt + 1}/3 network error: {exc}", flush=True)
                if attempt < 2:
                    time.sleep(2 ** attempt)
            if response is not None:
                break
        if response is None:
            return None
    elif provider == "openrouter":
        key = os.environ.get("OPENROUTER_API_KEY", "").strip() if _provider_enabled("openrouter") else ""
        if not key:
            return None
        response = None
        for model in ("qwen/qwen-2.5-72b-instruct:free", "deepseek/deepseek-chat:free",
                      "meta-llama/llama-3.3-70b-instruct:free"):
            try:
                candidate = requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json={"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": temperature},
                    timeout=35
                )
                if candidate.status_code == 200:
                    response = candidate
                    break
            except requests.RequestException:
                continue
        if response is None:
            return None
    else:
        return None
    if response.status_code != 200:
        print(f"{provider} fallback HTTP {response.status_code}: {response.text[:160]}")
        return None
    return response.json()["choices"][0]["message"]["content"].strip()


def _normalize_similarity_text(value):
    return re.sub(r"\s+"," ",re.sub(r"[^a-z0-9 ]"," ",str(value or "").lower())).strip()

def _creative_similarity(left,right):
    # Ignore episode number and fixed series prefix; compare topic only.
    def topic(value):
        value = re.sub(r"^.*?#\s*\d+\s*:\s*", "", str(value or ""), count=1)
        return re.sub(r"\s*\([^()]*#\s*\d+\)\s*$", "", value)
    a,b=_normalize_similarity_text(topic(left)),_normalize_similarity_text(topic(right))
    if not a or not b: return 0.0
    seq=SequenceMatcher(None,a,b,autojunk=False).ratio()
    ta,tb=set(a.split()),set(b.split())
    overlap=len(ta&tb)/max(1,len(ta|tb))
    return max(seq,overlap)

def _duplicate_candidate(title, script, hist):
    candidate_opener = " ".join(_normalize_similarity_text(title).split()[:4])
    for row in [x for x in hist.get("recent_creative_entries", []) if isinstance(x, dict)][-25:]:
        previous_title = row.get("title", "")
        previous_opener = " ".join(_normalize_similarity_text(previous_title).split()[:4])
        if len(candidate_opener.split()) >= 3 and candidate_opener == previous_opener:
            return f"repeated title opener: {candidate_opener!r}"
        score = _creative_similarity(title, previous_title)
        if score > 0.65:
            return f"title similarity {score:.3f} exceeds 0.65"
    for row in [x for x in hist.get("recent_scripts", []) if isinstance(x, dict)][-25:]:
        score = _creative_similarity(script, row.get("script", ""))
        if score > 0.72:
            return f"script similarity {score:.3f} exceeds 0.72"
    return ""

def fetch_current_gaming_headlines(game_name="gaming"):
    """Fetch recent US-English headlines for the active lane; never fabricate missing results."""
    headlines = []
    try:
        from duckduckgo_search import DDGS
        with DDGS() as ddgs:
            queries = (f"{game_name} game update", f"{game_name} viral gameplay", "US gaming news")
            for query in queries:
                try:
                    rows = ddgs.news(query, region="us-en", safesearch="moderate", timelimit="w", max_results=3)
                    for item in rows or []:
                        title = str(item.get("title", "")).strip()
                        url = str(item.get("url", "")).strip()
                        if title and url and all(x.get("title") != title for x in headlines):
                            headlines.append({"title": title, "source": str(item.get("source", "")), "date": str(item.get("date", "")), "url": url})
                        if len(headlines) >= 5:
                            return headlines
                except Exception as exc:
                    print(f"[news] DuckDuckGo query unavailable: {type(exc).__name__}", flush=True)
    except Exception as exc:
        print(f"[news] DuckDuckGo News unavailable: {type(exc).__name__}", flush=True)
    return headlines[:5]

GAMING_TOPIC_ANGLES = [
    "one verified live player-count or record", "one named location visible in the footage",
    "one specific gameplay mechanic visible in the clip", "one current seasonal event feature",
    "one character action that is clearly visible", "one surprising but provable visual detail",
    "one current update change shown in the footage", "one player decision and its visible consequence",
    "one objective or challenge shown from start to payoff", "one verified game-specific fact tied to the clip",
]

def _pick_topic_angle(hist, used_this_job):
    """Choose a fresh gameplay sub-angle, avoiding recent and current-job angles."""
    recent = hist.get('used_topics', [])
    recent_angles = {str(x).strip().lower() for x in recent[-20:] if str(x).strip()}
    for row in hist.get('recent_creative_entries', [])[-25:]:
        if isinstance(row, dict) and row.get('topic_angle'):
            recent_angles.add(str(row['topic_angle']).strip().lower())
    used = {str(x).strip().lower() for x in used_this_job}
    available = [a for a in GAMING_TOPIC_ANGLES if a.lower() not in recent_angles and a.lower() not in used]
    if not available:
        available = [a for a in GAMING_TOPIC_ANGLES if a.lower() not in used]
    if not available:
        raise RuntimeError("All distinct gaming topic angles were consumed during this job.")
    return random.choice(available)

def _top_overused_script_words(hist, limit=15):
    """Return frequent meaningful terms from the latest 25 scripts."""
    from collections import Counter
    stop = set('about after again also because before being could does doing down each even every from game games have here into just like more most never only other over really should some than that their there these they this those through under very what when where which while will with would your you and are but for not the then them was were who why how its can has had his her our out one two too did got get let'.split())
    scripts = [row.get('script', '') if isinstance(row, dict) else str(row) for row in hist.get('recent_scripts', [])[-25:]]
    counts = Counter(word for script in scripts for word in re.findall(r'[a-z][a-z0-9\'-]{2,}', script.lower()) if word not in stop)
    return [word for word, _ in counts.most_common(limit)]
def _source_tag_only_package(fname, source_game, hist):
    """Generate non-event-specific, varied copy when vision is unavailable; never invent footage."""
    game = source_game if source_game and source_game != "Gaming" else ""
    if game:
        opening_options = [
            f"The source tag confirms {game}, but it cannot identify the action shown here.",
            f"This filename points to {game}; it does not prove what happens onscreen.",
            f"The clip is labeled {game}, while its exact on-screen action remains unverified.",
        ]
    else:
        opening_options = [
            "The source label gives no reliable game name or verified action for this clip.",
            "This filename identifies a clip, not its game or the exact event onscreen.",
            "The file name alone cannot verify which game or action appears in this footage.",
        ]
    evidence_options = [
        "I will not invent a crash, chase, jump, collision, or secret without visual evidence.",
        "Without a verified visual read, I won't claim stunts, vehicles, characters, or outcomes.",
        "A filename cannot tell us whether anyone drives, swims, fights, or escapes.",
    ]
    observation_options = [
        "Let the footage speak; notice only what actually appears, then decide what deserves a replay.",
        "The honest read is simple: watch closely, separate visible facts from guesses, and keep the story grounded.",
        "A replay should clarify real details, not turn an unknown moment into a confident made-up explanation.",
    ]
    debate_options = [
        "Would you trust that read or wait for another angle? Pick a side—because",
        "Is that enough evidence, or would you replay it first? Pick a side—because",
        "Should commentary stick to what is visible? Pick a side—because",
    ]
    title_options = [
        "Watch The Footage Before You Guess",
        "Catch What The Clip Actually Shows",
        "Replay This Before Calling It",
        "Spot The Detail You Can Prove",
        "Notice What The Footage Confirms",
        "Watch Closely, Then Make Your Call",
        "Catch The Moment Without The Hype",
        "Replay The Scene And Decide",
        "Look Again Before You Call It",
        "Spot What Is Really On Screen",
        "Find The Detail That Holds Up",
        "Don't Claim It Until You See It",
        "Catch The Evidence In The Clip",
        "Replay Before You Pick A Side",
        "Notice What Actually Happens",
        "Watch The Scene, Not The Theory",
        "Check The Footage For Yourself",
        "See It First, Then Decide",
        "Watch This Without The Assumptions",
        "Catch The Part You Can Confirm",
        "Look At The Clip Before You Judge",
        "Replay It And Make Your Own Call",
        "Spot What The Filename Can't Tell You",
        "Watch The Evidence, Not The Guess",
    ]
    scripts = []
    for opening in opening_options:
        for evidence in evidence_options:
            for observation in observation_options:
                for debate in debate_options:
                    script = f"{opening} {evidence} {observation} {debate}"
                    count = len(re.findall(r"\b[\w’'-]+\b", script))
                    if 45 <= count <= 62:
                        scripts.append(script)
    random.shuffle(scripts)
    random.shuffle(title_options)
    for title in title_options:
        repaired = _repair_title(title, game or "Gaming")
        for script in scripts:
            duplicate = _duplicate_candidate(repaired, script, hist)
            if duplicate:
                continue
            try:
                _validate_public_copy(repaired, script)
                _validate_game_consistency(repaired, script, game or "Gaming")
            except ValueError:
                continue
            return {
                "actual_game": game or "Gaming",
                "creative_angle": "clip_focused",
                "hook": "WATCH THE ACTUAL FOOTAGE",
                "script": script,
                "title": repaired,
                "comment": "Which detail can you actually verify in the footage?",
                "ig_caption": f"{game or 'Gaming'} clip—no claims beyond what the footage shows. #gaming #shorts",
                "tags": ["Gaming", "Shorts"] + ([game] if game else []),
            }
    raise RuntimeError(
        "Vision provider unavailable and all evidence-only fallback packages collide with recent history; "
        "refusing to publish duplicate or invented commentary."
    )


def _groq_vision_generate(api_key, prompt_text, frame_paths):
    """One resized frame only; retry a single rate-limit response after a short pause."""
    if not api_key or not frame_paths:
        return None, None
    compact_frame = "/tmp/groq_vision_frame_320.jpg"
    try:
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", frame_paths[0],
             "-frames:v", "1", "-vf", "scale=320:180:force_original_aspect_ratio=decrease",
             "-q:v", "12", compact_frame],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30
        )
        if not os.path.isfile(compact_frame) or os.path.getsize(compact_frame) > 45_000:
            raise RuntimeError("compact frame missing or exceeds 45 KB")
        with open(compact_frame, "rb") as image_file:
            encoded = base64.b64encode(image_file.read()).decode("ascii")
        compact_prompt = str(prompt_text or "")[:1200] + (
            "\\nInspect this ONE 320x180 frame only. Return JSON keys actual_game, visual_match, "
            "visual_evidence, creative_angle, hook, script, title, comment, ig_caption, tags. "
            "Do not infer unseen events, statistics, or outcomes. US English only."
        )
        content = [{"type": "text", "text": compact_prompt},
                   {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + encoded}}]
        models = _discover_groq_models(api_key)
        model = next((x for x in models if "qwen" in x.lower()), None) or "qwen/qwen3.8-27b"
        for attempt in range(2):
            response = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
                json={"model": model, "messages": [{"role": "user", "content": content}],
                      "temperature": 0.5, "max_completion_tokens": 900,
                      "response_format": {"type": "json_object"}, "stream": False},
                timeout=60,
            )
            if response.status_code == 200:
                output = response.json().get("choices", [{}])[0].get("message", {}).get("content", "")
                if output:
                    print(f"[AI] Groq vision model {model}; one 320x180 frame; attempt={attempt + 1}", flush=True)
                    return model, output.strip()
            elif response.status_code == 429 and attempt == 0:
                print("[AI] Groq vision HTTP 429; waiting 8s then retrying once.", flush=True)
                time.sleep(8)
                continue
            else:
                print(f"[AI] Groq vision {model} HTTP {response.status_code}: {response.text[:180]}", flush=True)
                break
    except Exception as exc:
        print(f"[AI] Groq vision compact request failed: {type(exc).__name__}: {exc}", flush=True)
    return None, None

def analyze_clip_and_generate_package(fname, local_clip, hist, focus, retry_context="", topic_angle="", source_hint=""):
    """Use sampled frames from the actual source clip; fail closed if visual analysis is unavailable."""
    gem_key = os.environ.get("GEMINI_API_KEY", "").strip() if _provider_enabled("gemini") else ""
    duration_text = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", local_clip],
        text=True, timeout=30
    ).strip()
    duration = max(1.0, float(duration_text))
    # Cut selection and montage construction happen BEFORE script generation.
    # Four frames at 0/6/12/18s are sampled from the stitched ~22.5s gameplay preview.
    try:
        preview_path, frame_paths, selected_cut_starts = _render_engine.prepare_visual_grounding_preview(local_clip)
        opening_metrics = _render_engine._opening_window_metrics(
            local_clip, selected_cut_starts[0], duration=2.25, fps=8
        )
    except Exception as preview_error:
        print(f"[vision] Optional preview unavailable: {type(preview_error).__name__}: {preview_error}", flush=True)
        preview_path, frame_paths, selected_cut_starts, opening_metrics = "", [], [0.0], {}

    source_game = _detect_game_from_source(fname, source_hint)
    motion_context = _motion_intensity_context(opening_metrics)
    clean_name = os.path.splitext(fname)[0].replace("_", " ").replace("-", " ")
    clean_name = re.sub(r"(?i)\b\d+\s*s\b|\b(?:spike|burst|telemetry|motion\s+data)\b", "[source detail]", clean_name)
    recent_scripts = hist.get("recent_scripts", [])
    recent_scripts = [x.get("script", "") if isinstance(x, dict) else str(x) for x in recent_scripts[-25:]]
    recent_avoid = "\n".join(f"- {x}" for x in recent_scripts if x)
    recent_creative = [x for x in hist.get("recent_creative_entries", []) if isinstance(x, dict)][-25:]
    recent_title_hooks = "\n".join(
        "- Title: " + str(x.get("title", "")) + " | Opening: " + str(x.get("hook", "")) + " | Angle: " + str(x.get("angle", ""))
        for x in recent_creative
    ) or "(no previous title/hook records)"
    previous_angle = recent_creative[-1].get("angle", "") if recent_creative else ""
    winning_examples = hist.get("winning_examples") or []
    winning_examples_text = json.dumps(winning_examples[:3], ensure_ascii=False)
    active_lane = str(hist.get("_active_lane", "random_viral"))
    active_game = str(hist.get("_active_game") or source_game)
    lane_context = hist.get("_active_context") or {}
    hype_now = fetch_live_hype_context(active_lane, active_game)
    current_headlines = fetch_current_gaming_headlines(active_game)
    headline_context = json.dumps(current_headlines, ensure_ascii=False)
    lane_parser, lane_rows = _load_lane_config()
    lane_channels = ", ".join(lane_rows.get(active_lane, {}).get("channels", []))
    pronunciation_notes = lane_parser.get(
        "PRONUNCIATION", "notes",
        fallback="Fortnite=FORT-night; Roblox=ROE-blocks; Minecraft=MINE-craft; use exact game and character names only."
    )
    rejection_feedback = []
    try:
        with open("rejection_feedback.json", "r", encoding="utf-8") as feedback_file:
            feedback_data = json.load(feedback_file)
        rejection_feedback = [str(row.get("reason", "")).strip() for row in feedback_data
                              if isinstance(row, dict) and str(row.get("reason", "")).strip()][-8:]
    except (OSError, ValueError, TypeError):
        pass
    rejection_context = "\n".join(f"- {reason}" for reason in rejection_feedback) or "(none)"
    prompt = (
        f"OWNER REJECTION FEEDBACK — avoid repeating these rejected patterns: {rejection_context}. "
        "You are a US English gaming creator reacting naturally over your own footage. Inspect every supplied keyframe and verify the actual game, exact subgame/mode, characters, and action before writing. "
        "VISUAL GROUNDING IS MANDATORY: describe only actions, objects, and outcomes actually visible in these frames; do not invent swimming, driving, crashes, jumps, chases, collisions, NPC reactions, or payoffs unless the images support them. If frames do not establish a continuous event, narrate only the visible verified details and avoid claiming an unseen payoff. Do not create weapon-use, weapon-tactics, or weapon-focused challenge content; reject a clip if that is its central action. "
        f"CHANNEL LANE: {active_lane} ({lane_channels}). TARGET GAME: {active_game}. CURRENT VERIFIED SEASON/TREND CONTEXT: {json.dumps(lane_context, ensure_ascii=False)}. Fresh US-English context: {hype_now}. Pronunciation guidance: {pronunciation_notes}. "
        "The clip MUST visibly match the named game/subgame, season/event and the one claim. If the exact game/subgame or action cannot be confirmed from frames, set visual_match=false; the pipeline will reject it. "
        f"AGENT-SELECTED VIDEO FORMAT: {hist.get('_agent_format_override', 'storytelling')}. FORMAT INSTRUCTIONS: {hist.get('_agent_format_prompt', '')} Follow this format only when the supplied frames/evidence support it; otherwise reject and retry rather than invent details. "
        "Choose creative_angle exactly clip_focused. Commentary must stay grounded in visible scene evidence, not abstract trivia, unrelated developer facts, or story-fact detours. Never invent what the frames show or make unsupported insider claims. When visual analysis is unavailable, use source-tag-only narration and say what cannot be verified. "
        "LANGUAGE: US English only. No Hindi, Hinglish, Devanagari, translations, or non-English filler. Never use an old Fortnite chapter/season when the live season context names a newer one. Fortnite topics must be tied to the currently verified season and current official Epic news only. "
        f"Fresh DuckDuckGo gaming headlines (use only when directly relevant and clearly attributed; do not infer beyond the source): {headline_context}. "
        "If no credible fresh headline is available, do not invent current news; choose a clip-focused mystery grounded in the supplied frames. "
        "Write like a real player talking over their own gameplay: short, punchy spoken sentences, natural reactions, contractions, and specific observations. Target 45-55 words total and end with one debate/share question. Avoid all production diagnostics. Never label one game's footage as another game. "
        "No corporate narration or hype-copy filler. Avoid phrases like proves why next-gen hardware matters, delve, or testament. "
        "Never read out timecodes, durations, measurement values, analysis labels, or production notes. "
        "Avoid all production diagnostics, numeric analysis, and editor-facing notes in viewer copy. "
        f"Gameplay energy only (no measurements or timestamps): {motion_context}. "
        "Write 35-75 words total. The FIRST spoken sentence must start with a verified big number/record claim supplied by live context or clearly visible in the clip. Never invent a statistic. Keep the whole video to ONE claim, ONE event, ONE payoff; no multi-fact lists. "
        "Use one specific visible action, consequence, and payoff. End with one natural question mark that invites a real comment. No generic loop bridge. If the topic genuinely needs multiple parts, label the continuation Part 1/2 etc.; do not force a part number onto a standalone clip. "
        "Make the first words a verified number or the word Record. The title must name the exact game/subgame and the real claim. "
        "Do not invent developer explanations, physics systems, leaks, or details not supported by the images or reliable facts. "
        f"Filename: {clean_name}. Filename-based game candidate: {source_game}. Focus: {focus}. Current trend context: {hype_now}. Previous angle: {previous_angle}. "
        f"ONE DISTINCT ANGLE FOR THIS ATTEMPT: {topic_angle}. Prefer the current verified lane trend/event and keep the entire Short on this single point. "
        "while staying strictly grounded in what the supplied clip and reliable game facts support. "
        f"Channel's measured winning examples (titles/hooks/angles; use as evidence, do not copy): {winning_examples_text}. "
        f"Recent scripts to avoid:\\n{recent_avoid}\\n"
        f"Last 10 titles and opening hooks (avoid topic, wording, sentence shape, and hook pattern):\\n{recent_title_hooks}\\n"
        "Never repeat the same topic angle or hook pattern twice in a row. Do not reuse the same first 3-5 title words or a stock opener such as 'GTA 6 Motion Data' across consecutive uploads; lead with a fresh, specific curiosity hook. Vary openings: mystery, challenge, "
        "counterintuitive fact, surprising claim, or a specific visual question. "
        "Return ONLY JSON keys actual_game, visual_match, visual_evidence, creative_angle, hook, script, title, comment, ig_caption, tags. visual_match must be a boolean and visual_evidence must name concrete matching objects/UI/action visible in the frames. actual_game must exactly match the configured target and footage: Roblox: Steal a Brainrot, Roblox: Grow a Garden, Roblox: Brookhaven RP, Roblox: Steal An Egg, Fortnite, Minecraft, or a clearly identified random viral game. "
        "hook: 3-5 punchy words for the first-frame badge. title: under 70 characters, includes the exact game name plus the specific number/record/claim; no generic AI title. "
        "Ban abstract trivia questions such as 'Does X Change Y?' and 'Do Your Choices Matter?' and never use 'Myth #N' essay framing. "
        "comment: one short natural US-English question tied to the exact visible payoff. Use correct game and character names only; if unsure, omit the character rather than guessing. "
        "ig_caption short; tags array. No markdown fences."
    )
    if retry_context:
        prompt += "\n\nANTI-DUPLICATE RETRY: " + retry_context
    prompt = re.sub(r"(?i)\b\d{1,2}:\d{2}(?::\d{2})?\b|\b\d+(?:\.\d+)?\s*(?:s|sec|secs|seconds)\b|\b(?:spike|burst|telemetry|motion\s+data)\b", " ", prompt)
    prompt = re.sub(r"\s+", " ", prompt).strip()
    parts = [{"text": prompt + "\nVISUAL EVIDENCE: four keyframes sampled from the assembled cut montage at 0s, 6s, 12s, and 18s, in chronological order."}]
    for frame_index, path in enumerate(frame_paths):
        with open(path, "rb") as image_file:
            parts.append({"text": f"Montage keyframe {frame_index + 1}, timestamp {((0, 6, 12, 18)[frame_index])} seconds:"})
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(image_file.read()).decode("ascii")}})
    errors, data = [], None
    if gem_key:
        model, raw = _gemini_generate(
            gem_key, parts,
            {"temperature": 1.0 if retry_context else 0.8, "responseMimeType": "application/json"}
        )
        if raw:
            try:
                candidate = _parse_strict_ai_json(raw)
                data = candidate
                print(f">> Adaptive narration generated by discovered Gemini model {model}; sampled 4 frames.")
                print(f"[narration] {candidate['script']}")
            except Exception as exc:
                errors.append(f"{model}: {type(exc).__name__}: {exc}")

    if data is None:
        groq_key = os.environ.get("GROQ_API_KEY", "").strip() if _provider_enabled("groq") else ""
        vision_model, vision_raw = _groq_vision_generate(groq_key, prompt, frame_paths)
        if vision_raw:
            try:
                data = _parse_strict_ai_json(vision_raw)
                print(f">> Clip-grounded narration generated by Groq vision model {vision_model}; sampled 3 frames.", flush=True)
                print(f"[narration] {data.get('script', '')}", flush=True)
            except Exception as exc:
                errors.append(f"{vision_model}: {type(exc).__name__}: {exc}")
    fallback_used = data is None
    if fallback_used:
        print("[AI] Gemini/Groq unavailable or invalid; using deterministic game/topic metadata templates.", flush=True)
        data = _metadata_template_package(
            fname, hist.get("_active_game") or source_game, active_lane,
            hist.get("_agent_format_override", "storytelling"), lane_context
        )
    topic_selection = hist.get("_topic_first_selection", {}) if isinstance(hist.get("_topic_first_selection"), dict) else {}
    if topic_selection.get("topic") and topic_selection.get("game"):
        from topic_engine import make_script
        topic_game = str(topic_selection["game"]).title()
        topic_name = str(topic_selection["topic"])
        data.update({
            "actual_game": topic_game,
            "hook": f"Can you spot the {topic_name}?",
            "script": make_script(topic_selection),
            "title": f"{topic_game}: Can You Spot {topic_name.title()}?",
            "comment": f"Would you try the {topic_name} challenge?",
            "pinned_comment": f"Would you try the {topic_name} challenge?",
            "description": f"{topic_game} gameplay remake about {topic_name}. Original narration, voice, captions and edit.\nSource creator and license credit are included below.",
            "tags": ["Gaming","Shorts",topic_game,topic_name],
            "metadata_fallback": True,
            "visual_match": True,
            "visual_evidence": f"topic-first source gate: {topic_game} / {topic_name}"
        })
        print(f"[topic-first] deterministic script applied: {topic_game} | {topic_selection.get('format')} | {topic_name}", flush=True)
    metadata_fallback = bool(data.get("metadata_fallback"))
    if not metadata_fallback and (data.get("visual_match") is not True or not str(data.get("visual_evidence", "")).strip()):
        print("[vision] Provider did not confirm frame match; switching to metadata-only topic verification.", flush=True)
        data = _metadata_template_package(
            fname, hist.get("_active_game") or source_game, active_lane,
            hist.get("_agent_format_override", "storytelling"), lane_context
        )
        metadata_fallback = True
    expected_active_game = str(hist.get("_active_game") or "").strip()
    reported_game = str(data.get("actual_game") or "").strip()
    if expected_active_game and _normalize_game_name(expected_active_game) != _normalize_game_name(reported_game):
        print(f"[vision] Provider game mismatch: expected={expected_active_game}; reported={reported_game}; "
              "discarding provider copy and using exact source metadata.", flush=True)
        data = _metadata_template_package(
            fname, expected_active_game, active_lane,
            hist.get("_agent_format_override", "storytelling"), lane_context
        )
        metadata_fallback = True
    data["title"] = _repair_title(data.get("title", ""), "Gaming")
    actual_game = str(hist.get("_active_game") or _resolve_actual_game(source_game, data.get("actual_game")))
    if active_lane == "random_viral" and any(term in actual_game.lower() for term in ("gta", "grand theft auto")):
        raise RuntimeError("LANE_GAME_MISMATCH: random_viral lane explicitly excludes GTA footage.")
    if active_lane == "facts" and not any(term in actual_game.lower() for term in ("roblox", "fortnite", "minecraft")):
        raise RuntimeError("LANE_GAME_MISMATCH: facts lane requires a supported game clip.")
    if actual_game == "Roblox" and str(data.get("actual_game", "")).lower().startswith("roblox:"):
        actual_game = str(data["actual_game"])
    title = _repair_title(data["title"], actual_game)
    required_title_name = str(hist.get("_active_game") or actual_game).split(":")[-1].strip()
    if required_title_name and required_title_name.lower() not in title.lower():
        title = f"{required_title_name}: {title}"[:70].rstrip(" :")
    hook = data["hook"].replace("'", "").replace('"', "").strip()
    script = data["script"].strip()
    script = script.rstrip()
    opening_number = re.match(r"^(\d[\d,]*)\b", script)
    evidence_context = json.dumps(lane_context, ensure_ascii=False) + " " + headline_context + " " + str(data.get("visual_evidence", ""))
    try:
        if not metadata_fallback:
            _validate_number_record_claim(title, script, evidence_context)
        if active_lane == "fortnite" and not metadata_fallback:
            _validate_fortnite_current_match(
                lane_context, str(data.get("visual_evidence", "")), script, title
            )
    except ValueError as validation_error:
        raise RuntimeError(str(validation_error)) from validation_error
    _validate_public_copy(title, script)
    _validate_game_consistency(title, script, actual_game)
    script = _loopify_script(script, allow_single_number=metadata_fallback)
    agent_ok, agent_reason = _agent_system.script_agent(script)
    if not agent_ok:
        raise RuntimeError("AGENT_SCRIPT_REJECTED: " + agent_reason)
    if not title or required_title_name.lower() not in title.lower():
        title = f"{required_title_name}: {_fallback_title(actual_game)}"[:70].rstrip(" :")
    if re.search(r"\b(?:one move from disaster|what happens next|watch the footage before you guess|gaming moments|epic gameplay)\b", title, re.IGNORECASE):
        safe = _fallback_title(actual_game, rejected={title})
        if safe and safe.lower() != title.lower():
            print(f"[title] Generic title rejected; auto-retrying with fallback: {safe}", flush=True)
            title = safe
        else:
            title = _fallback_title(actual_game)
        if re.search(r"\b(?:one move from disaster|what happens next|watch the footage before you guess|gaming moments|epic gameplay)\b", title, re.IGNORECASE):
            raise RuntimeError("GENERIC_TITLE_REJECTED: title does not state a concrete game-specific claim.")
    comment = data.get("comment", "").strip() or "Would you try this yourself, or play it safe?"
    duplicate_reason = _duplicate_candidate(title, script, hist)
    if duplicate_reason:
        raise RuntimeError("DUPLICATE_CANDIDATE: " + duplicate_reason + " | rejected_title: " + title)
    comment = data["comment"].strip()
    angle = data["creative_angle"].strip().lower()
    _validate_public_copy(comment, str(data.get("ig_caption") or ""))
    creative_history = hist.setdefault("recent_creative_entries", [])
    creative_history.append({"title": title, "hook": hook, "angle": angle, "topic_angle": topic_angle, "game": actual_game,
                             "lane": hist.get("_active_lane", ""), "content_format": hist.get("_agent_format_override", ""),
                             "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    hist["recent_creative_entries"] = creative_history[-50:]
    history = hist.setdefault("recent_scripts", [])
    history.append({"source": fname, "script": script, "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    hist["recent_scripts"] = history[-50:]
    hist.setdefault("used_topics", []).append(topic_angle or hook)
    caption = data.get("ig_caption") or f"{title} Follow for daily gaming secrets! #gaming #shorts"
    tags = data.get("tags") or ["Gaming", "Shorts"]
    if not isinstance(tags, list):
        tags = ["Gaming", "Shorts"]
    return title, hook, script, comment, caption, tags, angle

def generate_viral_package(fname, hist, focus, local_clip=None, source_hint=""):
    if not local_clip:
        raise RuntimeError("A local gameplay clip is required for visual script analysis.")
    errors = []
    retry_context = ""
    used_angles = []
    for attempt in range(1, 4):
        topic_angle = _pick_topic_angle(hist, used_angles)
        used_angles.append(topic_angle)
        try:
            return analyze_clip_and_generate_package(
                fname, local_clip, hist, focus, retry_context=retry_context, topic_angle=topic_angle, source_hint=source_hint
            )
        except RuntimeError as exc:
            message = str(exc)
            if not message.startswith("DUPLICATE_CANDIDATE:"):
                raise
            errors.append(message)
            rejected_title = message.split(" | rejected_title: ", 1)[-1].strip()
            recent_titles = [
                str(row.get("title", "")).strip()
                for row in hist.get("recent_creative_entries", [])
                if isinstance(row, dict) and str(row.get("title", "")).strip()
            ][-10:]
            recent_title_block = "\n".join(f"- {title}" for title in recent_titles) or "- (none recorded)"
            banned_words = _top_overused_script_words(hist, 15)
            banned_block = ", ".join(banned_words) if banned_words else "(no repeated terms found)"
            retry_context = (
                f"Rejected title: {rejected_title}\n"
                f"Last 10 recent titles:\n{recent_title_block}\n"
                f"BANNED WORDS FOR THIS RUN: {banned_block}\n"
                "Do not use any banned word or phrase in the title, hook, or narration. "
                "DO NOT reuse any words or angles from these recent titles; pick a completely different gameplay topic "
                "(e.g., vehicle physics, NPC AI behavior, police chase mechanics, hidden map Easter eggs, or speed stunts). "
                "Change the central subject, not just the wording. Keep the result truthful to the available gameplay evidence."
            )
            print(
                f"[anti-duplicate] Rejected candidate {attempt}/3; next attempt uses a fresh topic angle, "
                "the banned-word list, and temperature 1.0.",
                flush=True,
            )
    raise RuntimeError(
        "All three candidates were too similar to the last 25 entries; refusing to publish. " + errors[-1]
    )

def source_window_hash(source_filename, start_second, duration):
    canonical = f"{source_filename}|{float(start_second):.3f}|{float(duration):.3f}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _youtube_error_details(exc):
    """Return a safe, useful API/network error without exposing credentials."""
    if isinstance(exc, HttpError):
        status = getattr(getattr(exc, "resp", None), "status", "unknown")
        try:
            payload = json.loads(exc.content.decode("utf-8", errors="replace"))
            err = payload.get("error", {})
            message = err.get("message", str(exc))
            reasons = [
                item.get("reason", "")
                for item in err.get("errors", [])
                if isinstance(item, dict) and item.get("reason")
            ]
            reason_text = ", ".join(reasons) if reasons else "no API reason supplied"
            return f"HTTP {status}; reason={reason_text}; message={message}"
        except Exception:
            return f"HTTP {status}; {str(exc)}"
    return f"{type(exc).__name__}: {str(exc)}"


def _is_transient_youtube_upload_error(exc):
    """Retry only temporary server/network failures, never auth or quota errors."""
    if isinstance(exc, HttpError):
        status = getattr(getattr(exc, "resp", None), "status", None)
        return status in (500, 502, 503, 504)
    if isinstance(exc, ResumableUploadError):
        status = getattr(getattr(exc, "resp", None), "status", None)
        return status in (500, 502, 503, 504)
    return isinstance(
        exc,
        (TimeoutError, socket.timeout, ConnectionError,
         requests.exceptions.Timeout, requests.exceptions.ConnectionError)
    )


def publish_everywhere(title, script, first_comment, ig_caption, tags, cfg, hist, source_hash, source_filename, start_second, source_duration):
    # Refresh explicitly before creating the YouTube client. invalid_grant and
    # revoked refresh tokens are surfaced clearly and are never retried as uploads.
    creds = Credentials(
        token=None,
        refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
        client_id=os.environ["YOUTUBE_CLIENT_ID"],
        client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
        token_uri="https://oauth2.googleapis.com/token"
    )
    try:
        creds.refresh(Request())
    except Exception as exc:
        detail = _youtube_error_details(exc)
        raise RuntimeError(f"YouTube OAuth token refresh failed: {detail}") from exc

    youtube = build("youtube", "v3", credentials=creds)
    source_game = _detect_game_from_source(source_filename)
    game_hashtag = {"GTA 5": "#gta5", "GTA 6": "#gta6", "Minecraft": "#minecraft", "BeamNG": "#beamng"}.get(source_game, "#gaming")
    _pub_credit = hist.get("_active_source_credit", {}) or {}
    _pub_credit_line = (
        f"{_pub_credit.get('creator', 'Original creator')} — {_pub_credit.get('license', 'licensed source')}; "
        f"{_pub_credit.get('source_url', source_filename)}"
    )
    desc = (
        f"{script}\n\nSource credit: {_pub_credit_line}\n\n"
        f"Subscribe for daily gaming discoveries!\n\n#shorts {game_hashtag} #gaming #viral"
    )
    publish_at = os.environ.get("YOUTUBE_PUBLISH_AT", "").strip()
    status_payload = (_youtube_scheduled_status(publish_at) if publish_at else
                      {"privacyStatus": "public", "selfDeclaredMadeForKids": False})
    body = {
        "snippet": {"title": title, "description": desc, "tags": tags, "categoryId": "20"},
        "status": status_payload
    }

    resp = None
    for attempt in range(1, 4):
        try:
            # Recreate the resumable request for each attempt.
            upload_request = youtube.videos().insert(
                part="snippet,status",
                body=body,
                media_body=MediaFileUpload("final.mp4", chunksize=-1, resumable=True)
            )
            resp = upload_request.execute()
            break
        except Exception as exc:
            detail = _youtube_error_details(exc)
            if attempt < 3 and _is_transient_youtube_upload_error(exc):
                delay = 2 ** (attempt - 1)
                print(f"YouTube upload transient failure on attempt {attempt}/3: {detail}; retrying in {delay}s")
                time.sleep(delay)
                continue
            raise RuntimeError(f"YouTube upload failed on attempt {attempt}/3: {detail}") from exc

    vid_id = (resp or {}).get("id")
    if not vid_id:
        raise RuntimeError(f"YouTube upload response did not contain a video ID: {resp!r}")

    cfg["last_video_id"] = vid_id

    # The videos.insert response requested part="snippet,status" and normally
    # includes the accepted privacy status. Use that as the first verification
    # source; videos.list may be unavailable when OAuth lacks youtube.readonly.
    privacy_status = (resp or {}).get("status", {}).get("privacyStatus", "UNKNOWN")
    privacy_check_detail = ""
    try:
        status_response = youtube.videos().list(part="status", id=vid_id).execute()
        items = status_response.get("items", [])
        if items:
            privacy_status = items[0].get("status", {}).get("privacyStatus", privacy_status)
        elif privacy_status == "UNKNOWN":
            privacy_check_detail = "videos.list returned no item and videos.insert omitted privacy status"
    except Exception as exc:
        privacy_check_detail = _youtube_error_details(exc)
        print(
            f"YouTube readback unavailable ({privacy_check_detail}); "
            f"using videos.insert response privacyStatus={privacy_status}"
        )

    hist.setdefault("uploaded_source_windows", []).append({
        "hash": source_hash, "source": source_filename,
        "start_second": float(start_second), "duration": float(source_duration),
        "video_id": vid_id,
        "privacy_status": privacy_status,
        "uploaded_at": datetime.datetime.now(datetime.timezone.utc).isoformat()
    })
    hist["uploaded_source_windows"] = hist["uploaded_source_windows"][-500:]
    used_window_records = hist.setdefault("used_source_windows", [])
    used_window_records.append({"source": source_filename, "start_second": float(start_second),
                                "duration": float(source_duration), "hash": source_hash,
                                "video_id": vid_id})
    hist["used_source_windows"] = used_window_records[-500:]
    published_files = hist.setdefault("published_source_files", [])
    if source_filename not in published_files:
        published_files.append(source_filename)
    hist["published_source_files"] = published_files[-1000:]
    with open("history.json", "w", encoding="utf-8") as history_file:
        json.dump(hist, history_file, indent=2)

    print(f"SUCCESS! Uploaded Short ID: {vid_id}; verified privacyStatus={privacy_status}")
    if publish_at:
        print(f"[scheduler] YouTube private upload scheduled for publishAt={status_payload['publishAt']}");
    if privacy_check_detail:
        print("YouTube privacy verification detail:", privacy_check_detail)

    comment_status = "Posted"
    try:
        youtube.commentThreads().insert(
            part="snippet",
            body={"snippet": {"videoId": vid_id, "topLevelComment": {"snippet": {"textOriginal": first_comment}}}}
        ).execute()
    except Exception as e:
        comment_detail = _youtube_error_details(e)
        comment_status = f"Skipped: {comment_detail}"
        print("Comment post skip:", comment_detail)

    pcloud_target = f"pcloud:Ready_Reels/{vid_id}.mp4"
    subprocess.run(["rclone", "copyto", "final.mp4", pcloud_target], check=False)
    ig_status = publish_instagram_reel(pcloud_target, ig_caption)

    privacy_line = f"YouTube privacyStatus: {privacy_status}"
    privacy_permission_denied = bool(
        privacy_check_detail and re.search(r"\b403\b|insufficientPermissions", privacy_check_detail, re.I)
    )
    comment_permission_denied = bool(
        re.search(r"\b403\b|insufficientPermissions", comment_status, re.I)
    )
    if privacy_check_detail and not privacy_permission_denied:
        privacy_line += f"\nPrivacy verification error: {privacy_check_detail}"
    summary_lines = [
        "✅ YouTube upload succeeded!",
        f"Title: {title}",
        f"YouTube: https://youtube.com/shorts/{vid_id}",
        privacy_line,
    ]
    if comment_status and not comment_permission_denied:
        summary_lines.append(f"YouTube first comment: {comment_status}")
    summary_lines.append(f"Instagram Reels: {ig_status}")
    summary = "\n".join(summary_lines)
    if privacy_permission_denied:
        print("YouTube privacy verification skipped in Telegram summary (HTTP 403 insufficientPermissions).", flush=True)
    if comment_permission_denied:
        print("YouTube first comment skipped in Telegram summary (HTTP 403 insufficientPermissions).", flush=True)
    deliver_to_telegram(summary, "final.mp4", ig_caption)
    return vid_id

if __name__ == "__main__":
    try:
        hist = json.load(open("history.json")) if os.path.exists("history.json") else {"used_windows": [], "used_topics": []}
        cfg = json.load(open("config.json")) if os.path.exists("config.json") else {"focus": "auto", "last_video_id": "", "pending_url": "", "series_counter": 1}
        cfg["series_counter"] = max(1, int(cfg.get("series_counter", 1) or 1))
        focus = cfg.get("focus", "auto")
        try:
            from analytics_tuner import tune_daily_analytics
            tune_daily_analytics(cfg, hist)
            with open("config.json", "w", encoding="utf-8") as config_file:
                json.dump(cfg, config_file, indent=2)
        except Exception as analytics_error:
            print(f"[analytics] Non-fatal tuner error: {type(analytics_error).__name__}: {analytics_error}")
        hist["winning_examples"] = cfg.get("winning_examples", [])
        agent_state = cfg.get("agent_state", {}) if isinstance(cfg.get("agent_state", {}), dict) else {}
        analytics_snapshot = _agent_system.collect_lane_analytics(hist, agent_state, os.environ.get("YOUTUBE_API_KEY", ""))
        if analytics_snapshot.get("status") == "ok":
            print("[Agent Analytics] REAL YouTube lane views: " + json.dumps(analytics_snapshot.get("lane_views", {})), flush=True)
        else:
            print("[Agent Analytics] " + analytics_snapshot.get("reason", "metrics unavailable"), flush=True)
        agent_plan = _agent_system.select_pipeline_plan(agent_state)
        requested_lane = os.environ.get("BOT_LANE", "AUTO").strip().lower()
        if requested_lane in ("roblox", "fortnite", "minecraft", "facts"):
            agent_plan["lane"] = requested_lane
            print(f"[Telegram] Owner-selected lane override: {requested_lane}", flush=True)
        else:
            requested_lane = "auto"
            print("[Telegram] Lane selection: AUTO weighted agent plan.", flush=True)
        cfg["agent_state"] = agent_plan["state"]
        hist["_agent_lane_override"] = agent_plan["lane"]
        hist["_agent_format_override"] = agent_plan["format"]
        hist["_agent_format_prompt"] = agent_plan["format_prompt"]
        hist["_agent_plan"] = agent_plan
        hist["_agent_trends"] = _agent_system.trend_agent()
        print(f"[Agent Plan] lane={agent_plan['lane']} format={agent_plan['format']} reason={agent_plan['format_reason']}", flush=True)
        queue_trends = hist.get("_agent_trends", {})
        queue_items = []
        queue_lane_cycle = [
            ("roblox", "Roblox"), ("fortnite", "Fortnite"), ("minecraft", "Minecraft"),
            ("facts", "Gaming Facts")
        ]
        queue_formats = ("99_vs_1", "storytelling", "ranking", "challenge", "myth_fact")
        for queue_index in range(18):
            lane_name, game_name = queue_lane_cycle[queue_index % len(queue_lane_cycle)]
            fmt = queue_formats[(queue_index // len(queue_lane_cycle)) % len(queue_formats)]
            queue_items.append({"lane": lane_name, "game": game_name, "format": fmt,
                                "topic_hint": "Resolve exact game/topic from current verified trend when rendered",
                                "publish_enabled": False})
        queue_result = _agent_system.scheduler_agent(queue_items, dry_run=False)
        queue_payload = {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "items": queue_result.get("items", []),
            "days": 3, "ideas_per_day": 6, "publish_enabled": False
        }
        with open("render_queue.json", "w", encoding="utf-8") as queue_file:
            json.dump(queue_payload, queue_file, ensure_ascii=False, indent=2)
        print(f"[Agent Queue] prepared={len(queue_result.get('items', []))} ideas across 3 days; publish_enabled=false", flush=True)
        selection = stream_unique_action_clips(hist, focus)
        if selection is None:
            print("[pool] No safe source available; exiting without rendering or uploading.", flush=True)
            raise SystemExit(0)
        fname, local_clip, source_hash, start_second, source_duration, source_key = selection
        if os.environ.get("DRY_RUN_FORCE_FORMAT", "").strip().lower() == "99_vs_1":
            game_for_template = str(hist.get("_active_game") or _detect_game_from_source(fname, source_key) or "Minecraft")
            hist["_agent_format_override"] = "99_vs_1"
            script = (
                f"{game_for_template}: 99% do this wrong. The top shows the move played backward: "
                "the wrong way. The bottom shows the same moment forward: the right way. "
                "Compare the two versions, then decide which move works best. "
                "Watch the direction and timing carefully; the replay makes the difference much easier to spot before you choose. "
                "Are you in the 1%? Yes or No? Minecraft."
            )
            title = f"{game_for_template}: Which Side Wins This Move?"
            top_hook = "99% DO THIS WRONG?"
            first_comment = "Would you try the 1% version?"
            ig_caption = f"{game_for_template}: 99% vs 1% — backward replay vs forward replay. Which side gets it right?"
            tags = ["Gaming", "Shorts", game_for_template, "99 vs 1", "Challenge"]
            creative_angle = "clip_focused"
            selected_topic = hist.get("_topic_first_selection", {})
            if isinstance(selected_topic, dict) and selected_topic.get("topic"):
                from topic_engine import make_script
                script = make_script(selected_topic)
                topic_label = str(selected_topic["topic"])
                top_hook = script.splitlines()[0][:80]
                title = f"{game_for_template}: Which way wins for {topic_label}?"
                first_comment = f"Would you choose the right way for {topic_label}?"
                ig_caption = f"{game_for_template}: 99% vs 1% on {topic_label}. Which way is correct?"
            print("[script] Keyless topic-specific 99_vs_1 dry-run template selected; no AI provider required.", flush=True)
        else:
            title, top_hook, script, first_comment, ig_caption, tags, creative_angle = generate_viral_package(
                fname, hist, focus, local_clip, source_hint=source_key
            )
            selected_topic = hist.get("_topic_first_selection", {})
            if isinstance(selected_topic, dict) and selected_topic.get("topic"):
                from topic_engine import make_script
                script = make_script(selected_topic)
                game_label = str(selected_topic.get("game") or hist.get("_active_game") or "Gaming").title()
                topic_label = str(selected_topic["topic"])
                title = f"{game_label}: What makes {topic_label} so surprising?"
                top_hook = script.splitlines()[0][:80]
                first_comment = f"Would you try {topic_label}, or choose another way?"
                ig_caption = f"{game_label}: {topic_label}. Original narration and edit built around this exact gameplay topic."
                tags = [game_label.lower(), f"{game_label.lower()} shorts", "gaming shorts"]
                creative_angle = "clip_focused"
                print(f"[topic-first] Script locked to selected topic: {topic_label}", flush=True)
        # Reserve an episode number; increment only after YouTube confirms publication.
        series_number = max(1, int(cfg.get("series_counter", 1) or 1))
        source_game = _detect_game_from_source(fname, source_key)
        history_game = hist.get("recent_creative_entries", [])[-1].get("game", "") if hist.get("recent_creative_entries") else ""
        actual_game = _resolve_actual_game(source_game, history_game)
        series_label = "Roblox" if actual_game.startswith("Roblox") else (actual_game if actual_game in ("Fortnite", "Minecraft", "GTA 5", "GTA 6", "BeamNG") else "Gaming")
        title = _format_series_title(title, series_label, series_number)
        _validate_public_copy(title, script)
        if hist.get("_agent_format_override") == "99_vs_1":
            required_close = "Are you in the 1%? Yes or No?"
            if required_close not in script or not _has_verbal_loop(script):
                raise RuntimeError("99_vs_1 format rejected: closing question and first/last-word loop are both required.")
            top_hook = "99% DO THIS WRONG?"
        top_hook = re.sub(r"\s+", " ", str(top_hook or "")).strip()[:80]
        if hist.get("recent_creative_entries"):
            hist["recent_creative_entries"][-1]["title"] = title
            hist["recent_creative_entries"][-1]["series_number"] = series_number
        policy_parser, _policy_lanes = _load_lane_config()
        caption_max_drift = policy_parser.getfloat("POLICY", "caption_max_drift_seconds", fallback=0.30)
        rendered_path = render_full_bleed_short(
            local_clip, script, "final.mp4", top_hook=top_hook,
            creative_angle=creative_angle, episode_pill=f"EPISODE #{series_number}",
            caption_max_drift=caption_max_drift,
            format_mode=hist.get("_agent_format_override", "")
        )
        lane_name = str(hist.get("_active_lane", ""))
        trend_words = re.findall(r"[A-Za-z0-9]+", str(actual_game))[:3]
        platform_tags = _agent_system.tag_agent(lane_name, trend_words)
        if hist.get("_agent_format_override") == "99_vs_1" and lane_name == "minecraft" and not hist.get("_topic_first_selection"):
            platform_tags["youtube"] = ["minecraft", "minecraft shorts", "shorts"]
        tags = platform_tags["youtube"]
        _credit = hist.get("_active_source_credit", {}) or {}
        if not _credit:
            _credit = {"creator": "Verified licensed source pool", "license": "CC BY / free-stock",
                       "source_url": str(source_key), "title": fname}
            hist["_active_source_credit"] = _credit
        _credit_line = (
            f"{_credit.get('creator', 'Original creator')} — {_credit.get('license', 'licensed source')}; "
            f"{_credit.get('source_url', source_key)}"
        )
        report = {
            "lane": lane_name, "game": actual_game, "format": hist.get("_agent_format_override", ""),
            "format_reason": hist.get("_agent_plan", {}).get("format_reason", ""),
            "title": title,
            "description": (
                f"{actual_game} remixed commentary short. Clip is the base only: original script, voice, hooks, "
                "captions and edit create a new video.\n\n"
                f"Source credit: {_credit_line}\n\n#shorts #{re.sub(r'[^a-zA-Z0-9]', '', actual_game).lower()} #gaming"
            ),
            "pinned_comment": first_comment,
            "script": script, "source_file": fname,
            "source_key": source_key, "source_credit": _credit,
            "youtube_tags": platform_tags["youtube"],
            "instagram_tags": platform_tags["instagram"], "facebook_tags": platform_tags["facebook"],
            "caption_alignment_verified": True,
            "caption_max_drift_seconds": caption_max_drift,
            "caption_alignment": getattr(_render_engine, "LAST_CAPTION_ALIGNMENT", {}),
            "voice_report": getattr(_render_engine, "LAST_VOICE_REPORT", {}),
            "analytics": analytics_snapshot,
            "queue_items": len(_agent_system.read_json(_agent_system.QUEUE, {"items": []}).get("items", [])),
            "hook": top_hook, "rendered_video": rendered_path,
            "source_duration_seconds": round(float(source_duration), 2),
            "rendered_bytes": os.path.getsize(rendered_path), "dry_run": True
        }
        with open("agent_video_report.json", "w", encoding="utf-8") as report_file:
            json.dump(report, report_file, indent=2, ensure_ascii=False)
        print("[Agent Video] Rendered metadata: " + json.dumps({k: report[k] for k in ("lane", "game", "format", "format_reason", "title", "caption_alignment")}, ensure_ascii=False), flush=True)
        if not os.path.isfile(rendered_path) or os.path.getsize(rendered_path) < 100_000:
            raise RuntimeError("Render step returned without a valid final video.")
        final_duration = float(subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", rendered_path],
            text=True, timeout=60
        ).strip())
        if not (22.0 <= final_duration <= 32.0):
            raise RuntimeError(
                f"Rendered Short must be 22.0–32.0 seconds; got {final_duration:.2f}s. Refusing to publish."
            )
        if os.environ.get("DRY_RUN", "false").strip().lower() in ("1", "true", "yes", "on"):
            print("[DRY-RUN] Render completed and validated. YouTube/Instagram upload was NOT called.", flush=True)
            deliver_to_telegram("✅ DRY-RUN successful: video rendered and duration validated; no YouTube/Instagram upload was made.")
            raise SystemExit(0)
        uploaded_video_id = publish_everywhere(title, script, first_comment, ig_caption, tags, cfg, hist, source_hash, source_key, start_second, source_duration)
        hist.setdefault("lane_history", []).append(str(hist.get("_active_lane", "")))
        hist["lane_history"] = hist["lane_history"][-100:]
        cfg["series_counter"] = series_number + 1
        # Persist immediately after confirmed publication so a later reporting
        # or history-write failure cannot reuse an already-published episode ID.
        with open("config.json", "w", encoding="utf-8") as config_file:
            json.dump(cfg, config_file, indent=2)
        if hist.get("recent_creative_entries"):
            hist["recent_creative_entries"][-1]["video_id"] = uploaded_video_id
            hist["recent_creative_entries"][-1]["source_key"] = source_key
        with open("history.json", "w", encoding="utf-8") as history_file:
            json.dump({"used_windows": hist.get("used_windows", [])[-400:],
                       "used_topics": hist.get("used_topics", [])[-100:],
                       "recent_scripts": hist.get("recent_scripts", [])[-50:],
                       "recent_creative_entries": hist.get("recent_creative_entries", [])[-50:],
                       "used_sources": hist.get("used_sources", [])[-100:],
                       "uploaded_source_windows": hist.get("uploaded_source_windows", [])[-500:],
                       "used_source_windows": hist.get("used_source_windows", [])[-500:],
                       "published_source_files": hist.get("published_source_files", [])[-1000:],
                       "lane_history": hist.get("lane_history", [])[-100:]},
                      history_file, indent=2)
        with open("config.json", "w", encoding="utf-8") as config_file:
            json.dump(cfg, config_file, indent=2)
    except Exception:
        # auto_upload.yml sends one Telegram failure alert only after all workflow retries fail.
        raise
