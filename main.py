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
    groq_key = os.environ.get("GROQ_API_KEY", "").strip() if _provider_enabled("groq") else ""
    if groq_key:
        for model in _discover_groq_models(groq_key):
            try:
                response = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                    json={"model": model, "messages": [{"role": "user", "content": prompt_text}], "temperature": 0.8},
                    timeout=35
                )
                if response.status_code == 200:
                    text_out = response.json()["choices"][0]["message"]["content"].strip()
                    if text_out:
                        print(f"[AI] Groq model selected: {model}")
                        return text_out
                else:
                    print(f"[AI] Groq {model} HTTP {response.status_code}: {response.text[:120]}")
            except Exception as exc:
                print(f"[AI] Groq {model}: {type(exc).__name__}: {exc}")

    or_key = os.environ.get("OPENROUTER_API_KEY", "").strip() if _provider_enabled("openrouter") else ""
    if or_key:
        for model in ("qwen/qwen-2.5-72b-instruct:free", "deepseek/deepseek-chat:free",
                      "meta-llama/llama-3.3-70b-instruct:free"):
            try:
                response = requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {or_key}", "Content-Type": "application/json"},
                    json={"model": model, "messages": [{"role": "user", "content": prompt_text}], "temperature": 0.8},
                    timeout=35
                )
                if response.status_code == 200:
                    text_out = response.json()["choices"][0]["message"]["content"].strip()
                    if text_out:
                        return text_out
            except Exception as exc:
                print(f"[AI] OpenRouter {model}: {type(exc).__name__}: {exc}")

    gem_key = os.environ.get("GEMINI_API_KEY", "").strip() if _provider_enabled("gemini") else ""
    if gem_key:
        _, generated = _gemini_generate(gem_key, [{"text": prompt_text}])
        if generated:
            return generated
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

import os, re, json, time, random, asyncio, textwrap, subprocess, urllib.parse, xml.etree.ElementTree as ET, requests, edge_tts, hashlib, datetime, base64
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError, ResumableUploadError
from google.auth.transport.requests import Request
import socket
from google import genai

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
        value = f"{game_label}: One Move From Disaster"
    if game_label != "Gaming" and re.match(r"^Gaming\s*:", value, re.IGNORECASE):
        value = re.sub(r"^Gaming\s*:", f"{game_label}: ", value, count=1, flags=re.IGNORECASE)
    action_hook = re.search(
        r"\b(?:block|jump|crash|survive|survives|escape|stop|brake|land|hit|save|steal|trap|chase|"
        r"break|flip|launch|fall|dodge|destroy|reach|cross|drive|build|hide|find|trigger|slam|lock|locked|"
        r"drop|turn|catch|avoid|hold|race|disaster|collision|stunt|jump|crash)\b",
        value, re.IGNORECASE
    )
    if not action_hook:
        value = f"{game_label}: One Move From Disaster"
    if re.search(r"\bmyth\s*#?\s*\d+\b", value, re.IGNORECASE):
        value = re.sub(r"\s*\(?\bmyth\s*#?\s*\d+\)?", "", value, flags=re.IGNORECASE).strip()
    return value[:70].rstrip(" -—:") or f"{game_label}: One Move From Disaster"


def _format_series_title(title, series_label, series_number):
    """Return the action hook without essay-like Myth #N framing."""
    return _repair_title(title, series_label or "Gaming")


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

CAPTION_STYLES = [
    "FontName=DejaVu Sans,FontSize=25,Bold=1,PrimaryColour=&H0000FFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=1,Alignment=5",
    "FontName=DejaVu Sans,FontSize=24,Bold=1,PrimaryColour=&H00FFFFFF,BackColour=&H80000000,BorderStyle=3,Outline=2,Shadow=0,Alignment=5",
    "FontName=DejaVu Sans,FontSize=25,Bold=1,PrimaryColour=&H0000FF66,OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=1,Alignment=5",
    "FontName=DejaVu Sans,FontSize=25,Bold=1,PrimaryColour=&H00FFFF00,OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=1,Alignment=5"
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

def fetch_live_hype_context():
    topics = []
    for q in ["GTA+6", "GTA+5", "Minecraft", "Roblox", "Valorant"]:
        try:
            r = requests.get(f"https://news.google.com/rss/search?q={q}+gaming+when:2d&hl=en-US&gl=US&ceid=US:en", timeout=8)
            root = ET.fromstring(r.text)
            for item in root.findall(".//item")[:2]:
                topics.append(item.find("title").text.split(" - ")[0])
        except Exception:
            pass
    return "; ".join(topics[:6]) if topics else "GTA 6 realistic open world details and viral gaming physics"

def ask_ai_brain(prompt):
    """Use dynamically discovered free providers; return None if all are unavailable."""
    return generate_viral_script_waterfall(prompt)

def stream_unique_action_clips(hist, focus):
    """Download a cloud source and extract a fresh, non-overlapping window up to 65 seconds."""
    max_window_seconds = 65.0
    min_window_seconds = 58.5
    conf = os.environ.get("RCLONE_CONF", "").strip()
    if not conf:
        raise RuntimeError("Missing RCLONE_CONF secret.")

    config_dir = os.path.expanduser("~/.config/rclone")
    os.makedirs(config_dir, exist_ok=True)
    with open(os.path.join(config_dir, "rclone.conf"), "w", encoding="utf-8") as config_file:
        config_file.write(conf)

    pool, remote_errors = [], []
    for remote in ("mega", "pcloud"):
        try:
            raw = subprocess.check_output(
                ["rclone", "lsjson", f"{remote}:GTA_Clips"],
                stderr=subprocess.PIPE, text=True, timeout=90
            )
            for item in json.loads(raw):
                name = item.get("Name", "")
                if not item.get("IsDir") and name.lower().endswith((".mp4", ".mkv", ".webm")):
                    pool.append((remote, name))
        except Exception as exc:
            remote_errors.append(f"{remote}: {type(exc).__name__}")

    if not pool:
        detail = ", ".join(remote_errors) if remote_errors else "No supported video files found"
        raise RuntimeError(f"No source clips available in MEGA/pCloud GTA_Clips ({detail}).")

    # Probe each cloud source's duration before selecting it. Use a 65s window
    # when available (at least 58.5s is required for the longest supported Short).
    random.shuffle(pool)
    focus_key = str(focus or "auto").lower()
    focused_pool = [(r, n) for r, n in pool if focus_key != "auto" and focus_key in n.lower()]
    if focused_pool:
        pool = focused_pool + [item for item in pool if item not in focused_pool]

    uploaded_entries = [
        entry for entry in (hist.get("uploaded_source_windows", []) + hist.get("used_source_windows", []))
        if isinstance(entry, dict)
    ]
    used_sources = hist.setdefault("used_sources", [])

    chosen = None
    exhausted_files = []
    for remote, fname in pool:
        ext = os.path.splitext(fname)[1].lower()
        if ext not in (".mp4", ".mkv", ".webm"):
            continue
        source_key = f"{remote}:{fname}"
        local_full = os.path.join("/tmp", f"gta_source_{remote}_{hashlib.sha1(fname.encode('utf-8')).hexdigest()[:10]}{ext}")
        try:
            if os.path.exists(local_full):
                os.remove(local_full)
            print(f">> Downloading selected source from {remote}: {fname}")
            subprocess.run(
                ["rclone", "copyto", f"{remote}:GTA_Clips/{fname}", local_full,
                 "--retries", "3", "--low-level-retries", "5",
                 "--timeout", "90s", "--contimeout", "30s"],
                check=True, capture_output=True, text=True, timeout=540
            )
            if not os.path.isfile(local_full) or os.path.getsize(local_full) < 100_000:
                raise RuntimeError("download did not produce a valid local video file")
            duration_text = subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", local_full],
                text=True, stderr=subprocess.PIPE, timeout=60
            ).strip()
            duration = float(duration_text)
            if not (min_window_seconds <= duration < 86400):
                print(f">> Skipping {source_key}: source is shorter than {min_window_seconds:.0f}s ({duration:.2f}s).")
                continue
            window_seconds = min(max_window_seconds, duration)
            starts_used = []
            for entry in uploaded_entries:
                entry_source = str(entry.get("source", ""))
                if entry_source == source_key:
                    try:
                        starts_used.append(float(entry.get("start_second", 0.0)))
                    except (TypeError, ValueError):
                        continue
            window_count = int((duration - window_seconds) // max_window_seconds) + 1
            candidate_starts = [float(i * max_window_seconds) for i in range(window_count)]
            available_starts = [
                start for start in candidate_starts
                if all(abs(start - used_start) >= max_window_seconds for used_start in starts_used)
            ]
            used_count = len(candidate_starts) - len(available_starts)
            used_ratio = used_count / max(1, window_count)
            if used_ratio > 0.85 or not available_starts:
                exhausted_files.append(f"{source_key} ({used_ratio:.0%} used)")
                continue
            start_second = random.choice(available_starts)
            chosen = (remote, fname, local_full, duration, window_seconds, start_second, source_key, starts_used)
            break
        except Exception as exc:
            print(f"⚠️ Cloud source skipped; trying next source: {source_key}: {type(exc).__name__}: {exc}")
            exhausted_files.append(f"{source_key} (source error: {type(exc).__name__})")
            continue

    if chosen is None:
        details = "; ".join(exhausted_files[:5])
        raise RuntimeError(
            "No unused source windows up to 65 seconds remain in the cloud pool; "
            f"files are only exhausted after >85% of their candidate windows are used. {details}"
        )

    remote, fname, local_full, source_duration, window_seconds, start_second, source_key, starts_used = chosen
    local_clip = "/tmp/gta_source_window.mp4"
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
            local_clip
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=240
    )
    if not os.path.isfile(local_clip) or os.path.getsize(local_clip) < 100_000:
        raise RuntimeError(f"Could not extract selected {window_seconds:.1f}-second gameplay window from {fname}.")

    window_duration_text = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", local_clip
        ],
        text=True, stderr=subprocess.PIPE, timeout=60
    ).strip()
    window_duration = float(window_duration_text)
    if not (window_seconds - 1.0 <= window_duration <= window_seconds + 0.5):
        raise RuntimeError(f"Extracted gameplay window has invalid duration: {window_duration:.2f}s")

    source_hash = source_window_hash(source_key, start_second, window_seconds)
    uploaded_hashes = {
        entry.get("hash") for entry in uploaded_entries if entry.get("hash")
    }
    if source_hash in uploaded_hashes:
        raise RuntimeError(f"Duplicate {window_seconds:.0f}-second source window detected: {source_key} at {start_second:.0f}s")

    used_sources.append(f"{source_key}@{start_second:.0f}s")
    hist["used_sources"] = used_sources[-500:]
    print(
        f">> Fresh window selected: {source_key} at {start_second:.0f}s "
        f"({window_seconds:.0f}s window; source duration {source_duration:.1f}s; "
        f"{len(starts_used)} prior windows recorded)."
    )
    return fname, local_clip, source_hash, start_second, window_seconds, source_key

TELEMETRY_COPY_RE = re.compile(
    r"\b\d+\s*[- ]?(?:s|secs?|seconds?)\b|\bspik(?:e|es|ed|ing)\b|"
    r"\bburst(?:s|ed|ing)?\b|\btelemetry\b|\bmotion\s+data\b|"
    r"\bstress\s+tests?\b|\bframes?\b|\btimestamps?\b|\btimecodes?\b",
    re.IGNORECASE,
)

def _validate_public_copy(title, narration):
    for field, value in (("title", title), ("narration", narration)):
        match = TELEMETRY_COPY_RE.search(str(value or ""))
        if match: raise ValueError(f"{field} contains disallowed production wording: {match.group(0)!r}")

def _detect_game_from_source(fname, folder=""):
    # The filename is the strongest source label; folder metadata is fallback only.
    for raw_source in (fname, folder):
        source = str(raw_source or "").lower().replace("_", " ").replace("-", " ")
        if re.search(r"\b(?:gta\s*5|gtav|grand theft auto v)\b", source): return "GTA 5"
        if re.search(r"\b(?:gta\s*6|gtavi|grand theft auto vi)\b", source): return "GTA 6"
        if re.search(r"\bminecraft\b", source): return "Minecraft"
        if re.search(r"\b(?:beamng|beamng\s*drive)\b", source): return "BeamNG"
    return "Gaming"

def _validate_game_consistency(title, narration, game):
    text = f"{title} {narration}"
    if game == "GTA 5" and re.search(r"\b(?:gta\s*6|gtavi|grand theft auto vi)\b", text, re.IGNORECASE):
        raise ValueError("GTA 6 references are not allowed in copy for a GTA 5 clip.")
    if game == "GTA 6" and re.search(r"\b(?:gta\s*5|gtav|grand theft auto v)\b", text, re.IGNORECASE):
        raise ValueError("GTA 5 references are not allowed in copy for a GTA 6 clip.")


def _resolve_visual_game(value, fallback):
    normalized = re.sub(r"[^a-z0-9]+", "", str(value or "").lower())
    aliases = {"gta5": "GTA 5", "gtav": "GTA 5", "grandtheftautov": "GTA 5", "gta6": "GTA 6", "gtavi": "GTA 6", "grandtheftautovi": "GTA 6", "minecraft": "Minecraft", "beamng": "BeamNG", "beamngdrive": "BeamNG"}
    return aliases.get(normalized, fallback)


def _resolve_actual_game(source_game, ai_game=""):
    """A recognized source filename/folder beats a model guess; visual guess is fallback only."""
    if source_game and source_game != "Gaming":
        return source_game
    return _resolve_visual_game(ai_game, "Gaming")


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


def _loopify_script(script):
    """End on a compact debate trigger that grammatically joins the replayed opener."""
    value = re.sub(r"\s+", " ", str(script or "")).strip()
    if re.search(r"pick a side\s*[—-]\s*because\s*$", value, re.IGNORECASE):
        return value
    words = value.split()
    if not words:
        raise ValueError("narration is empty")
    # Reserve the final line for the loop bridge; preserve the strongest opening/payoff.
    body = " ".join(words[:55]).rstrip(" .!?;:,")
    if len(body.split()) < 38:
        raise ValueError("narration needs at least 38 words before its loop debate line")
    return body + " Skill or luck? Pick a side—because"


def _parse_strict_ai_json(raw):
    cleaned = re.sub(r"^\s*\x60{3}(?:json)?\s*|\s*\x60{3}\s*$", "", str(raw).strip(), flags=re.IGNORECASE)
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("AI response must be a JSON object")
    required = ("hook", "script", "title", "comment", "creative_angle")
    if any(not isinstance(data.get(k), str) or not data[k].strip() for k in required):
        raise ValueError("AI JSON must contain non-empty hook, script, title, and comment strings")
    data["script"] = _loopify_script(data["script"])
    words = re.findall(r"\b[\w’'-]+\b", data["script"])
    if not 45 <= len(words) <= 62:
        raise ValueError(f"narration must contain 45–62 words including the loop debate; received {len(words)}")
    opener = " ".join(words[:6]).lower()
    if re.match(r"^(?:in this video|have you ever wondered|today we|let me show you|welcome back|what if you)", opener):
        raise ValueError("opening six words are slow/filler; begin with the visible action or payoff")
    if len(words) < 6:
        raise ValueError("script needs at least six opening words")
    if not re.search(r"(?:[.!?][\"')\]]?|pick a side[—-]because)$", data["script"].strip(), re.IGNORECASE):
        raise ValueError("narration must end with a complete sentence or the intentional loop bridge")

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

def fetch_current_gaming_headlines():
    """Fetch up to three recent DuckDuckGo News results; missing results are never fabricated."""
    headlines=[]
    try:
        from duckduckgo_search import DDGS
        with DDGS() as ddgs:
            for query in ("GTA VI Rockstar Games gaming","GTA V gaming update","gaming industry news"):
                try:
                    rows=ddgs.news(query,region="us-en",safesearch="moderate",timelimit="w",max_results=3)
                    for item in rows or []:
                        title=str(item.get("title","")).strip()
                        url=str(item.get("url","")).strip()
                        if title and url and all(x.get("title")!=title for x in headlines):
                            headlines.append({"title":title,"source":str(item.get("source","")),"date":str(item.get("date","")),"url":url})
                        if len(headlines)>=3: return headlines
                except Exception as exc: print(f"[news] DuckDuckGo query unavailable: {type(exc).__name__}",flush=True)
    except Exception as exc: print(f"[news] DuckDuckGo News unavailable: {type(exc).__name__}",flush=True)
    return headlines[:3]

GAMING_TOPIC_ANGLES = [
    "police AI chase decisions", "underwater secrets and submerged locations",
    "NPC daily routines and schedules", "vehicle damage and deformation realism",
    "hidden map Easter eggs", "speedrun glitches and unintended shortcuts",
    "weather and lighting physics", "heist planning and escape mechanics",
    "vehicle suspension and collision physics", "map scale and traversal comparisons",
    "classic game callbacks and references", "stunt physics and landing outcomes",
    "wildlife behavior and ecosystem AI", "radio stations and environmental sound design",
    "wanted-level escalation and search logic", "traffic AI and road behavior",
    "destructible objects and environmental reactions", "water physics and swimming mechanics",
    "mission scripting and player choice consequences", "crowd reactions and pedestrian AI",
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
    preview_path, frame_paths, selected_cut_starts = _render_engine.prepare_visual_grounding_preview(local_clip)
    opening_metrics = _render_engine._opening_window_metrics(
        local_clip, selected_cut_starts[0], duration=2.25, fps=8
    )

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
    hype_now = fetch_live_hype_context()
    current_headlines=fetch_current_gaming_headlines()
    headline_context=json.dumps(current_headlines,ensure_ascii=False)
    prompt = (
        "You are a real gaming creator reacting on mic, not a marketing narrator. Inspect the four supplied keyframes extracted from a prebuilt, motion-ranked ~22.5-second cut montage, plus the source filename/folder tags. "
        "VISUAL GROUNDING IS MANDATORY: describe only actions, objects, and outcomes actually visible in these frames; do not invent swimming, driving, crashes, jumps, chases, collisions, NPC reactions, or payoffs unless the images support them. If frames do not establish a continuous event, narrate only the visible verified details and avoid claiming an unseen payoff. "
        "Use the source filename/folder as authoritative game identity when it clearly names a game; never label GTA 5 footage as GTA 6. If ambiguous, use HUD/logos/world design and otherwise return Gaming. "
        "Choose creative_angle exactly clip_focused. Commentary must stay grounded in visible scene evidence, not abstract trivia, unrelated developer facts, or story-fact detours. Never invent what the frames show or make unsupported insider claims. "
        "FACT CHECK: GTA VI launched on PS5 and Xbox Series X|S on November 19, 2026. Rockstar's official listing currently names those consoles only; no official PC release date is announced. Never say GTA VI has not launched on console, and never invent a deleted PC port, leak, cancellation, or release date. "
        f"Fresh DuckDuckGo gaming headlines (use only when directly relevant and clearly attributed; do not infer beyond the source): {headline_context}. "
        "If no credible fresh headline is available, do not invent current news; choose a clip-focused mystery grounded in the supplied frames. "
        "Write like a real player talking over their own gameplay: short, punchy spoken sentences, natural reactions, contractions, and specific observations. "
        "No corporate narration or hype-copy filler. Avoid phrases like proves why next-gen hardware matters, delve, or testament. "
        "Never read out timecodes, durations, measurement values, analysis labels, or production notes. "
        "Avoid all production diagnostics, numeric analysis, and editor-facing notes in viewer copy. "
        f"Gameplay energy only (no measurements or timestamps): {motion_context}. "
        "Write 45-55 words total. Start with a concrete visible action or immediate danger; avoid scene-setting. "
        "Use a specific action, consequence, and payoff. The final line must be exactly a short debate/share trigger ending with 'because' so replaying the first word completes the sentence. "
        "Make the first word a strong concrete subject (for example Nobody, This, One, or Watch), not a greeting. "
        "Do not invent developer explanations, physics systems, leaks, or details not supported by the images or reliable facts. "
        f"Filename: {clean_name}. Filename-based game candidate: {source_game}. Focus: {focus}. Current trend context: {hype_now}. Previous angle: {previous_angle}. "
        f"MANDATORY DISTINCT GAMEPLAY SUB-ANGLE FOR THIS ATTEMPT: {topic_angle}. Build the whole idea around this angle, "
        "while staying strictly grounded in what the supplied clip and reliable game facts support. "
        f"Channel's measured winning examples (titles/hooks/angles; use as evidence, do not copy): {winning_examples_text}. "
        f"Recent scripts to avoid:\\n{recent_avoid}\\n"
        f"Last 10 titles and opening hooks (avoid topic, wording, sentence shape, and hook pattern):\\n{recent_title_hooks}\\n"
        "Never repeat the same topic angle or hook pattern twice in a row. Do not reuse the same first 3-5 title words or a stock opener such as 'GTA 6 Motion Data' across consecutive uploads; lead with a fresh, specific curiosity hook. Vary openings: mystery, challenge, "
        "counterintuitive fact, surprising claim, or a specific visual question. "
        "Return ONLY JSON keys actual_game, creative_angle, hook, script, title, comment, ig_caption, tags. actual_game must be GTA 5, GTA 6, Minecraft, BeamNG, or Gaming based on the source filename/folder first. "
        "hook: 3-5 punchy words for the first-frame badge. title: under 70 characters, concrete and action-led, with a clear risk, stunt, collision, escape, or surprising payoff. "
        "Ban abstract trivia questions such as 'Does X Change Y?' and 'Do Your Choices Matter?' and never use 'Myth #N' essay framing. "
        "comment: one short natural gamer debate/share question tied to the visible payoff; invite a real opinion, not spam. "
        "ig_caption short; tags array. No markdown fences."
    )
    if retry_context:
        prompt += "\n\nANTI-DUPLICATE RETRY: " + retry_context
    prompt = re.sub(r"(?i)\b\d{1,2}:\d{2}(?::\d{2})?\b|\b\d+(?:\.\d+)?\s*(?:s|sec|secs|seconds)\b|\b(?:spike|burst|telemetry|motion\s+data)\b", " ", prompt)
    prompt = re.sub(r"\s+", " ", prompt).strip()
    parts = [{"text": prompt + "\\nVISUAL EVIDENCE: four keyframes sampled from the assembled cut montage at 0s, 6s, 12s, and 18s, in chronological order."}]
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
        # Gemini has exhausted every discovered Flash/Pro model and its retries.
        # Now try every active Groq model with three attempts each, using measured
        # action timestamps as evidence; never fabricate unseen events.
        fallback_prompt = (
            prompt + "\\nGemini vision was unavailable. You are text-only and MUST use source folder/filename tags as the only clip-specific evidence. "
            "Never infer a visual action from the game genre, source remote name, or generic gameplay stereotypes. "
            "If the filename has no explicit action tag, use restrained game-context commentary and openly avoid asserting a specific on-screen event or payoff. "
            "Do not describe unobserved gameplay. Return the same strict JSON schema."
        )
        for provider in ("groq", "openrouter"):
            try:
                fallback_raw = _generate_text_fallback(fallback_prompt, provider, temperature=1.0 if retry_context else 0.8)
                if not fallback_raw:
                    continue
                candidate = _parse_strict_ai_json(fallback_raw)
                data = candidate
                print(f">> Adaptive narration generated by {provider} action-evidence text fallback.")
                break
            except Exception as exc:
                errors.append(f"{provider}: {type(exc).__name__}: {exc}")

    if data is None:
        # Safe filename-tag-only fallback: no clip-specific event is asserted without vision.
        game_tag = source_game if source_game != "Gaming" else "Gaming"
        fallback_script = (
            f"This clip is tagged {game_tag}, so that is the only detail I can confirm from its filename. "
            "I will not invent a crash, chase, jump, or secret when the scene has not been visually verified. "
            "In games like this, player choices can create memorable moments, but the footage must earn its own explanation. "
            "Would you trust the move or play it safe? Pick a side—because"
        )
        data = {
            "actual_game": game_tag, "creative_angle": "clip_focused",
            "hook": f"{game_tag} moment", "script": fallback_script,
            "title": _repair_title(f"{game_tag}: One Move From Disaster", game_tag),
            "comment": "What detail in the clip would convince you?",
            "ig_caption": f"{game_tag} gameplay. #gaming #shorts",
            "tags": ["Gaming", "Shorts", game_tag]
        }
        print("[AI] Gemini vision and text providers unavailable; using explicitly filename-tagged non-event fallback.", flush=True)
    data["title"] = _repair_title(data.get("title", ""), "Gaming")
    actual_game = _resolve_actual_game(source_game, data.get("actual_game"))
    title = _repair_title(data["title"], actual_game)
    hook = data["hook"].replace("'", "").replace('"', "").strip()
    script = data["script"].strip()
    script = script.rstrip()
    _validate_public_copy(title, script)
    _validate_game_consistency(title, script, actual_game)
    script = _loopify_script(script)
    comment = data.get("comment", "").strip() or "Would you try this yourself, or play it safe?"
    duplicate_reason = _duplicate_candidate(title, script, hist)
    if duplicate_reason:
        raise RuntimeError("DUPLICATE_CANDIDATE: " + duplicate_reason + " | rejected_title: " + title)
    comment = data["comment"].strip()
    angle = data["creative_angle"].strip().lower()
    creative_history = hist.setdefault("recent_creative_entries", [])
    creative_history.append({"title": title, "hook": hook, "angle": angle, "topic_angle": topic_angle, "game": actual_game,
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

async def build_voice_and_captions(script, top_hook):
    chosen_voice = random.choice(MALE_US_VOICES)
    communicate = edge_tts.Communicate(script, chosen_voice, rate="+12%", pitch="-1Hz")
    await communicate.save("voice.mp3")

    probe = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", "voice.mp3"
    ]).decode().strip()
    total_dur = float(probe)

    words = script.split()
    chunks = [" ".join(words[i:i+2]).upper() for i in range(0, len(words), 2)]
    step = total_dur / max(1, len(chunks))

    def fmt_ts(sec):
        h, m, s = int(sec // 3600), int((sec % 3600) // 60), int(sec % 60)
        ms = int((sec - int(sec)) * 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    srt = [f"{i+1}\n{fmt_ts(i*step)} --> {fmt_ts((i+1)*step)}\n{c}\n" for i, c in enumerate(chunks)]
    open("subs.srt", "w").write("\n".join(srt))
    open("hook.txt", "w").write("\n".join(textwrap.wrap(top_hook.upper(), width=22)))

def render_with_dynamic_fx():
    cap_style = random.choice(CAPTION_STYLES)
    vf = (
        "[0:v]setpts=0.95*PTS,scale=1080:1920:flags=lanczos:force_original_aspect_ratio=increase,setsar=1,"
        "crop=1080:1920:x='(iw-ow)/2+15*sin(t*2)':y='(ih-oh)/2',"
        "unsharp=5:5:0.9:5:5:0.0,eq=contrast=1.10:saturation=1.18,"
        "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:textfile=hook.txt:"
        "fontcolor=white:fontsize=46:box=1:boxcolor=black@0.80:boxborderw=18:x=(w-text_w)/2:y=190,"
        f"subtitles=subs.srt:force_style='{cap_style}'[v]"
    )
    subprocess.run([
        "ffmpeg", "-y", "-i", "raw.mp4", "-i", "voice.mp3",
        "-f", "lavfi", "-i", "sine=frequency=55:sample_rate=44100",
        "-filter_complex",
        vf + ";[2:a]volume=0.04[bg];[1:a][bg]amix=inputs=2:duration=first[a]",
        "-map", "[v]", "-map", "[a]", "-shortest",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-c:a", "aac", "-b:a", "192k", "final.mp4"
    ], check=True)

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
    desc = f"{script}\n\nSubscribe for daily gaming discoveries!\n\n#shorts {game_hashtag} #gaming #viral"
    body = {
        "snippet": {"title": title, "description": desc, "tags": tags, "categoryId": "20"},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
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
        fname, local_clip, source_hash, start_second, source_duration, source_key = stream_unique_action_clips(hist, focus)
        title, top_hook, script, first_comment, ig_caption, tags, creative_angle = generate_viral_package(fname, hist, focus, local_clip, source_hint=source_key)
        # Reserve an episode number; increment only after YouTube confirms publication.
        series_number = max(1, int(cfg.get("series_counter", 1) or 1))
        source_game = _detect_game_from_source(fname, source_key)
        history_game = hist.get("recent_creative_entries", [])[-1].get("game", "") if hist.get("recent_creative_entries") else ""
        actual_game = _resolve_actual_game(source_game, history_game)
        series_label = actual_game if actual_game in ("GTA 5", "GTA 6", "Minecraft", "BeamNG") else "Gaming"
        title = _format_series_title(title, series_label, series_number)
        _validate_public_copy(title, script)
        top_hook = re.sub(r"\s+", " ", str(top_hook or "")).strip()[:80]
        if hist.get("recent_creative_entries"):
            hist["recent_creative_entries"][-1]["title"] = title
            hist["recent_creative_entries"][-1]["series_number"] = series_number
        rendered_path = render_full_bleed_short(
            local_clip, script, "final.mp4", top_hook=top_hook,
            creative_angle=creative_angle, episode_pill=f"EPISODE #{series_number}"
        )
        if not os.path.isfile(rendered_path) or os.path.getsize(rendered_path) < 100_000:
            raise RuntimeError("Render step returned without a valid final video.")
        final_duration = float(subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", rendered_path],
            text=True, timeout=60
        ).strip())
        if not (18.0 <= final_duration <= 26.0):
            raise RuntimeError(
                f"Rendered Short must be 18.0–26.0 seconds; got {final_duration:.2f}s. Refusing to publish."
            )
        uploaded_video_id = publish_everywhere(title, script, first_comment, ig_caption, tags, cfg, hist, source_hash, source_key, start_second, source_duration)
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
                       "published_source_files": hist.get("published_source_files", [])[-1000:]},
                      history_file, indent=2)
        with open("config.json", "w", encoding="utf-8") as config_file:
            json.dump(cfg, config_file, indent=2)
    except Exception:
        # auto_upload.yml sends one Telegram failure alert only after all workflow retries fail.
        raise
