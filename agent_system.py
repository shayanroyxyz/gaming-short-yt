"""Daily multi-agent control plane for JUST A STRANGER.

Safe by default: this module discovers trends and prepares recommendations/queues.
It never downloads third-party creator videos or publishes anything. Any source adapter
must be restricted to owned/licensed media. Publishing is disabled unless a separate,
explicitly enabled production workflow is approved by the owner.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "agent_state.json"
REPORT = ROOT / "agent_report.json"
QUEUE = ROOT / "render_queue.json"
LANES = {"roblox": 45, "minecraft": 30, "fortnite": 15, "facts": 10}
FORMATS = ["99_vs_1", "storytelling", "ranking", "update_news", "myth_fact", "challenge",
           "horror_reaction", "fail_funny", "before_after"]
FORMAT_PROMPTS = {
    "99_vs_1": "Use the 99% vs 1% visual/story structure only for a genuinely obscure, source-verified game mechanic. Never invent a percentage or imply a measured player survey. If no credible evidence supports the exact 99% claim, say 'Most players miss this' and treat 99%/1% as a clearly illustrative split, not a statistic. Explain the common mistake, then the correct method. Finish with exactly: Are you in the 1%? Yes or No?",
    "storytelling": "Tell a compact In this world mini-story with a clear twist, grounded only in visible gameplay.",
    "ranking": "Rank five distinct, visibly supported items from worst to best; reveal number one last. If five cannot be verified in this clip, reject this format and choose a different supported angle.",
    "update_news": "Explain one verified current game update, pet, mode, or event in ten seconds of clear context; only use the live verified feed and matching footage.",
    "myth_fact": "State one numbered, verifiable game fact or myth and explain only what the clip/evidence supports.",
    "challenge": "Frame a non-weapon gameplay challenge with a safe in-game constraint (for example, one named loot location); do not feature weapons or dangerous stunts.",
    "horror_reaction": "Build a tense reaction around an actually visible in-game scare or suspense moment; no invented reaction or event.",
    "fail_funny": "Tell the short setup and payoff of a visible in-game fail or funny moment.",
    "before_after": "Compare a visible before/after change in the game; do not invent settings or outcomes."
}
VOICE = "en-US-AndrewMultilingualNeural"
TIMEOUT = 15
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "JUST-A-STRANGER-Agent/1.0 (trend validation; contact via GitHub repo)"})

def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)

def read_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback

def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

def fetch_json(url: str, *, params: dict | None = None) -> dict:
    response = SESSION.get(url, params=params, timeout=TIMEOUT)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object from {url}")
    return data

# 1. Trend Agent — live APIs, no pinned seasons or stale event claims.
def trend_agent() -> dict:
    out = {"checked_at": utc_now().isoformat(), "roblox": [], "fortnite": {}, "minecraft": {}, "errors": []}
    candidates = ["Grow a Garden", "Steal An Egg", "Fisch", "Brookhaven RP", "Adopt Me", "Dress To Impress"]
    for name in candidates:
        try:
            # Roblox retired games.roblox.com/v1/games/search. Use the current
            # omni-search endpoint and its searchResults[].contents shape.
            data = fetch_json("https://apis.roblox.com/search-api/omni-search",
                              params={"searchQuery": name, "sessionId": "0", "pageType": "Game"})
            groups = data.get("searchResults", [])
            rows = []
            for group in groups if isinstance(groups, list) else []:
                if isinstance(group, dict):
                    contents = group.get("contents", [])
                    if isinstance(contents, list):
                        rows.extend(x for x in contents if isinstance(x, dict))
            needle = re.sub(r"[^a-z0-9]", "", name.lower())
            matches = [row for row in rows if needle in re.sub(r"[^a-z0-9]", "", str(row.get("name", "")).lower())]
            selected = matches or rows[:1]
            for game in selected[:3]:
                players = int(game.get("playerCount") or 0)
                out["roblox"].append({"query": name, "name": game.get("name", name),
                                      "place_id": game.get("rootPlaceId"),
                                      "universe_id": game.get("universeId"),
                                      "playing": players, "hot": players >= 25000})
            # Continue through the bounded shortlist so stale subgames drop out.
        except Exception as exc:
            out["errors"].append(f"Roblox {name}: {type(exc).__name__}: {exc}")
    out["roblox"].sort(key=lambda x: int(x.get("playing") or 0), reverse=True)
    # Weekly catalogue contains only currently active, exact-name matches.
    out["roblox_catalog"] = [
        {**row, "last_verified": out["checked_at"]}
        for row in out["roblox"] if row.get("hot") and row.get("place_id")
    ]
    try:
        # Fortnite-API's current-season route was retired; its no-key current
        # news endpoint is the live event/update signal. Do not invent a season.
        news = fetch_json("https://fortnite-api.com/v2/news", params={"language": "en"})
        data = news.get("data", {})
        br = data.get("br", {}) if isinstance(data, dict) else {}
        motds = br.get("motds", []) if isinstance(br, dict) else []
        out["fortnite"]["news_titles"] = [str(x.get("title", "")) for x in motds
                                           if isinstance(x, dict) and x.get("title")][:20]
        out["fortnite"]["news_source"] = "Fortnite-API current BR news"
        out["fortnite"]["season"] = None
        if not out["fortnite"]["news_titles"]:
            out["errors"].append("Fortnite news: response had no BR news titles")
    except Exception as exc:
        out["errors"].append(f"Fortnite news: {type(exc).__name__}: {exc}")
    try:
        manifest = fetch_json("https://launchermeta.mojang.com/mc/game/version_manifest_v2.json")
        latest = manifest.get("latest", {})
        out["minecraft"] = {"latest_release": latest.get("release"), "latest_snapshot": latest.get("snapshot")}
    except Exception as exc:
        out["errors"].append(f"Minecraft manifest: {type(exc).__name__}: {exc}")
    return out

# 2. Channel Watch Agent — discovers channels through YouTube search API only.
# Candidates are metadata-only; no videos are downloaded/copied and no automatic
# channel is trusted as a footage source.
def channel_watch_agent(api_key: str = "") -> dict:
    if not api_key:
        return {"status": "skipped", "reason": "YOUTUBE_API_KEY not configured", "candidates": []}
    candidates = []
    for query in ("Roblox gaming", "Fortnite gaming", "Minecraft gaming"):
        try:
            data = fetch_json("https://www.googleapis.com/youtube/v3/search",
                              params={"part": "snippet", "type": "channel", "order": "viewCount",
                                      "maxResults": 5, "q": query, "key": api_key})
            for item in data.get("items", []):
                snippet = item.get("snippet", {})
                channel_id = item.get("id", {}).get("channelId")
                if channel_id:
                    candidates.append({"channel_id": channel_id, "title": snippet.get("title", ""),
                                       "query": query, "source": "YouTube Data API"})
        except Exception as exc:
            candidates.append({"query": query, "error": f"{type(exc).__name__}: {exc}"})
    # Do not mutate channels.txt with unknown/unlicensed sources.
    unique = {x["channel_id"]: x for x in candidates if x.get("channel_id")}
    return {"status": "ok", "candidates": list(unique.values())}

# 3. Lane Agent — desired weights plus a bounded analytics adjustment.
def lane_agent(history: dict | None = None) -> dict:
    """Keep the channel's declared lane allocation exact and auditable."""
    return {lane: float(weight) for lane, weight in LANES.items()}


def choose_weighted_format(state: dict) -> tuple[str, str]:
    """Choose with a persistent view-performance weight plus an exploration floor."""
    results = [x for x in state.get("format_results", []) if isinstance(x, dict) and x.get("format")]
    recent = list(state.get("format_history", []))
    verified_99_claim = state.get("verified_99_vs_1_claim")
    has_99_evidence = isinstance(verified_99_claim, dict) and bool(
        str(verified_99_claim.get("source_url", "")).startswith(("https://", "http://"))
        and str(verified_99_claim.get("claim", "")).strip()
    )
    eligible_formats = [name for name in FORMATS if name != "99_vs_1" or has_99_evidence]
    eligible = [name for name in eligible_formats if name not in recent[-2:]] or list(eligible_formats)
    totals = {}
    for row in results[-100:]:
        name = str(row.get("format", ""))
        if name in FORMATS:
            bucket = totals.setdefault(name, {"views": 0, "videos": 0})
            bucket["views"] += max(0, int(row.get("views", 0) or 0))
            bucket["videos"] += 1
    averages = {name: data["views"] / data["videos"] for name, data in totals.items() if data["videos"]}
    baseline = (sum(averages.values()) / len(averages)) if averages else 0.0
    weights = []
    for name in eligible:
        avg = averages.get(name)
        performance = 1.0 if avg is None or baseline <= 0 else max(0.5, min(2.5, avg / baseline))
        format_priority = 2.5 if name == "99_vs_1" else 1.0
        weights.append((0.75 + performance) * format_priority)
    selected = random.choices(eligible, weights=weights, k=1)[0]
    if not averages:
        reason = "No real format-level view sample yet; equal exploration weights with two-run cooldown."
    else:
        chosen_avg = averages.get(selected)
        reason = f"Weighted by observed mean views/video ({chosen_avg if chosen_avg is not None else 0:.0f}) plus exploration floor; sample={totals.get(selected, {}).get('videos', 0)}."
    return selected, reason


def select_pipeline_plan(state: dict | None = None) -> dict:
    """Production entry point consumed by main.py; returns a lane and weighted format."""
    state = dict(state or {})
    seed_value = os.getenv("AGENT_RANDOM_SEED", "").strip()
    if seed_value:
        random.seed(int(seed_value))
    lane_weights = lane_agent(state)
    lane_names = list(lane_weights)
    lane = random.choices(lane_names, weights=[lane_weights[x] for x in lane_names], k=1)[0]
    content_format, reason = choose_weighted_format(state)
    next_state = dict(state)
    next_state["last_lane"] = lane
    next_state["last_format"] = content_format
    next_state["format_history"] = (list(state.get("format_history", [])) + [content_format])[-14:]
    next_state["last_format_reason"] = reason
    return {"lane": lane, "lane_weights": lane_weights, "format": content_format,
            "format_reason": reason, "format_prompt": FORMAT_PROMPTS[content_format],
            "state": next_state}


def collect_lane_analytics(history: dict, state: dict, api_key: str) -> dict:
    """Fetch real public view counts for known published IDs; never fabricate missing metrics."""
    if not api_key:
        return {"status": "skipped", "reason": "YOUTUBE_API_KEY unavailable", "lane_views": {}}
    entries = [x for x in history.get("recent_creative_entries", [])
               if isinstance(x, dict) and x.get("video_id")][-50:]
    if not entries:
        return {"status": "skipped", "reason": "No published video IDs mapped to creative entries", "lane_views": {}}
    ids = list(dict.fromkeys(str(x["video_id"]) for x in entries))
    try:
        response = SESSION.get("https://www.googleapis.com/youtube/v3/videos",
                               params={"part": "statistics,snippet", "id": ",".join(ids[:50]), "key": api_key},
                               timeout=20)
        response.raise_for_status()
        items = response.json().get("items", [])
        by_id = {str(x.get("id")): x for x in items}
        buckets, format_rows = {}, []
        for entry in entries:
            item = by_id.get(str(entry.get("video_id")))
            if not item:
                continue
            views = int(item.get("statistics", {}).get("viewCount", 0) or 0)
            game = str(entry.get("game", "")).lower()
            lane = ("roblox" if "roblox" in game else "fortnite" if "fortnite" in game else
                    "minecraft" if "minecraft" in game else str(entry.get("lane", "")))
            if lane in LANES:
                bucket = buckets.setdefault(lane, {"views": 0, "videos": 0})
                bucket["views"] += views
                bucket["videos"] += 1
            fmt = str(entry.get("content_format", ""))
            if fmt:
                format_rows.append({"format": fmt, "views": views, "video_id": str(entry["video_id"])})
        if buckets:
            overall = sum(x["views"] for x in buckets.values()) / max(1, sum(x["videos"] for x in buckets.values()))
            state["lane_scores"] = {lane: max(0.5, min(2.0, (row["views"] / max(1, row["videos"])) / max(1.0, overall)))
                                    for lane, row in buckets.items()}
        if format_rows:
            seen = {row["video_id"] for row in format_rows}
            old = [x for x in state.get("format_results", []) if x.get("video_id") not in seen]
            state["format_results"] = (old + format_rows)[-100:]
        return {"status": "ok", "videos_fetched": len(items), "lane_views": buckets, "format_samples": len(format_rows)}
    except Exception as exc:
        return {"status": "error", "reason": f"{type(exc).__name__}: {exc}", "lane_views": {}}


# 4. Source Agent — ordered adapters. Only owned/licensed sources may be fetched.
SOURCE_ORDER = ["yt-dlp", "streamlink", "gallery-dl", "licensed_pool"]
def source_agent() -> dict:
    return {"fallback_order": SOURCE_ORDER,
            "available": {name: bool(shutil.which(name)) for name in SOURCE_ORDER},
            "policy": "Only user-owned or explicitly licensed URLs/files; never scrape other creators."}

# 5. Story Agent / 6. Script Agent — deterministic guardrails around generated copy.
def story_prompt(game: str, trend: str, format_name: str) -> str:
    return (f"Write one short {format_name} for {game}, based only on this verified topic: {trend}. "
            "US English only. First line starts with a verified number/record hook when evidence supports one. "
            "One claim only. Use a compact 'In this world...' setup and a genuine twist; end with one question. "
            "Do not invent numbers, events, gameplay details, or quote another creator.")

HINDI_MARKERS = {"hai", "hain", "tha", "thi", "kya", "kyun", "kaise", "mera", "meri", "tum", "aap", "nahi", "nahin"}
def script_agent(text: str) -> tuple[bool, str]:
    words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", text or "")
    if not words:
        return False, "empty narration"
    if re.search(r"[\u0900-\u097f]", text or ""):
        return False, "non-English/Devanagari text detected"
    lowered = {w.lower() for w in words}
    if lowered & HINDI_MARKERS:
        return False, "Hindi marker detected"
    if len(words) > 3 and not re.search(r"\b\d[\d,.]*\b|\brecord\b", text, re.I):
        return False, "missing numeric/record hook"
    if not re.search(r"\?\s*$", (text or "").strip()):
        return False, "final question missing"
    return True, "US-English structural checks passed"

# 7. Voice Agent — one stable US voice; optional pronunciation dictionary.
def voice_agent() -> dict:
    return {"voice": VOICE, "pronunciation_dictionary": str(ROOT / "pronunciations.txt"),
            "policy": "Do not rotate voice; reject uncertain proper-name pronunciation."}

# 8. Editor Agent — FFmpeg baseline, optional specialist tools, never a hard dependency.
EDITOR_TOOLS = ["ffmpeg", "auto-editor", "scenedetect", "whisperx", "faster-whisper",
                "piper", "kokoro", "demucs", "rembg", "opencv_version", "moviepy"]
def editor_agent() -> dict:
    return {"primary": "ffmpeg", "available": {tool: bool(shutil.which(tool)) for tool in EDITOR_TOOLS},
            "optional": ["auto-editor", "PySceneDetect", "WhisperX/faster-whisper", "Piper/Kokoro",
                         "Demucs", "rembg", "OpenCV", "MoviePy"],
            "fallback": "FFmpeg + existing render_engine.py"}

# 9. Caption Agent — strict maximum word drift.
def caption_agent(word_rows: list[dict], max_drift: float = 0.30) -> tuple[bool, float]:
    if not word_rows:
        return False, float("inf")
    drift = max(abs(float(row.get("start", 0)) - float(row.get("reference_start", row.get("start", 0))))
                for row in word_rows)
    return drift <= max_drift, drift

# 10. Quality Gate — claim/topic match must be asserted by evidence, no generic title.
GENERIC_TITLE = re.compile(r"\b(gameplay moments|epic gameplay|crazy gameplay|tracking leads|pushing physics|from the beach)\b", re.I)
def quality_gate(title: str, topic: str, clip_topic: str, evidence_verified: bool) -> tuple[bool, str]:
    if GENERIC_TITLE.search(title or ""):
        return False, "generic AI title"
    if not evidence_verified:
        return False, "claim lacks verified evidence"
    if not topic or not clip_topic or topic.casefold() not in clip_topic.casefold():
        return False, "topic/clip match not proven"
    return True, "quality checks passed"

# 11. Tag Agent — platform-specific sets; trend labels can be updated daily.
def tag_agent(lane: str, trend_words: list[str] | None = None) -> dict:
    lane_tags = {"roblox": ["roblox", "robloxgaming"], "fortnite": ["fortnite", "fortniteclips"],
                 "minecraft": ["minecraft", "minecraftgaming"], "facts": ["gamingfacts", "didyouknow"],
                 "random_viral": ["gaming", "mobilegaming"]}
    base = lane_tags.get(lane, ["gaming"])
    extra = [re.sub(r"[^a-z0-9]", "", x.lower()) for x in (trend_words or [])]
    extra = [x for x in extra if x and len(x) <= 30][:3]
    return {"youtube": list(dict.fromkeys(base + extra + ["shorts"])),
            "instagram": list(dict.fromkeys(["reels"] + base + extra)),
            "facebook": list(dict.fromkeys(["gaming"] + base + extra))}

# 12. Scheduler Agent — prepare a 3-day queue only. No uploads in dry-run.
def scheduler_agent(items: list[dict], dry_run: bool = True) -> dict:
    now = utc_now()
    queue = read_json(QUEUE, {"items": []})
    existing = [x for x in queue.get("items", []) if x.get("status") == "ready"]
    for item in items:
        if len(existing) >= 18:
            break
        slot = now + dt.timedelta(hours=4 * len(existing))
        existing.append({**item, "scheduled_at_utc": slot.isoformat(), "status": "ready",
                         "publish_enabled": False})
    result = {"updated_at": now.isoformat(), "items": existing[-18:],
              "note": "Queue prepared only; private upload/publishAt is disabled pending explicit approval."}
    if not dry_run:
        write_json(QUEUE, result)
    return result

# 13. Analytics Agent — consumes real, previously recorded metrics; no fabricated estimates.
def analytics_agent(history: dict | None = None) -> dict:
    history = history or {}
    rows = history.get("format_results", [])
    totals = {}
    for row in rows:
        name = row.get("format")
        if not name:
            continue
        bucket = totals.setdefault(name, {"views": 0, "videos": 0})
        bucket["views"] += int(row.get("views", 0) or 0)
        bucket["videos"] += 1
    return {"formats": totals, "sample_size": len(rows), "recommendation": "insufficient_data" if len(rows) < 8 else "rank_by_views_per_video"}

# 14. Comment Miner — requires authorized API key and existing published video IDs.
def comment_miner(api_key: str = "", video_ids: list[str] | None = None) -> dict:
    if not api_key or not video_ids:
        return {"status": "skipped", "reason": "API key or published video IDs unavailable", "topics": []}
    topics = []
    for video_id in video_ids[:10]:
        try:
            data = fetch_json("https://www.googleapis.com/youtube/v3/commentThreads",
                              params={"part": "snippet", "videoId": video_id, "maxResults": 100,
                                      "textFormat": "plainText", "key": api_key})
            for item in data.get("items", []):
                snippet = item.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
                text = snippet.get("textDisplay", "")
                if text:
                    topics.append(text[:240])
        except Exception:
            continue
    return {"status": "ok", "topics": topics[:100]}

# 15. Watchdog — concise cause, never silent; Telegram is optional.
def watchdog(message: str, *, failed: bool = False) -> None:
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN", ""), os.getenv("TELEGRAM_CHAT_ID", "")
    print(f"[watchdog] {'FAIL' if failed else 'INFO'}: {message}", flush=True)
    if token and chat:
        try:
            SESSION.post(f"https://api.telegram.org/bot{token}/sendMessage",
                         data={"chat_id": chat, "text": f"[JUST A STRANGER] {message}"}, timeout=10)
        except Exception as exc:
            print(f"[watchdog] Telegram unavailable: {type(exc).__name__}: {exc}", flush=True)

def run_daily(dry_run: bool = True) -> dict:
    state = read_json(STATE, {})
    trends_file = os.getenv("AGENT_TRENDS_FILE", "").strip()
    cached_trends = read_json(ROOT / trends_file, None) if trends_file else None
    trends = cached_trends if isinstance(cached_trends, dict) else trend_agent()
    lanes = lane_agent(state)
    formats = state.get("format_history", [])
    format_name, format_reason = choose_weighted_format(state)
    report = {"generated_at": utc_now().isoformat(), "dry_run": dry_run, "trends": trends,
              "lane_weights": lanes, "content_format_candidate": format_name,
              "format_reason": format_reason,
              "source": source_agent(), "voice": voice_agent(), "editor": editor_agent(),
              "analytics": analytics_agent(state), "channel_watch": channel_watch_agent(os.getenv("YOUTUBE_API_KEY", "")),
              "comments": comment_miner(os.getenv("YOUTUBE_API_KEY", ""), state.get("published_video_ids", [])),
              "tags": {lane: tag_agent(lane) for lane in LANES},
              "queue": scheduler_agent(state.get("prepared_items", []), dry_run=True),
              "publishing": "DISABLED — no upload or publishAt call in agent dry-run"}
    write_json(REPORT, report)
    if not dry_run:
        state["last_agent_run"] = report["generated_at"]
        state["format_history"] = (formats + [format_name])[-14:]
        write_json(STATE, state)
    return report

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Live public trend APIs; no upload or queue mutation")
    parser.add_argument("--refresh-trends", action="store_true", help="Refresh the weekly Roblox trend catalogue only")
    args = parser.parse_args()
    try:
        if args.refresh_trends:
            trends = trend_agent()
            catalog = {"checked_at": trends["checked_at"], "source": "Roblox public search API",
                       "minimum_live_players": 25000, "games": trends.get("roblox_catalog", []),
                       "errors": trends.get("errors", [])}
            write_json(ROOT / "roblox_trends.json", catalog)
            print(json.dumps({"weekly_catalog_games": len(catalog["games"]),
                              "games": catalog["games"], "errors": catalog["errors"]}, ensure_ascii=False))
            return 0 if catalog["games"] and not catalog["errors"] else 2
        report = run_daily(dry_run=args.dry_run)
        print("AGENT_DRY_RUN_OK" if args.dry_run else "AGENT_DAILY_OK")
        print(json.dumps({"roblox_candidates": len(report["trends"]["roblox"]),
                          "roblox_hot_candidates": sum(1 for x in report["trends"]["roblox"] if x.get("hot")),
                          "fortnite_live_news": len(report["trends"]["fortnite"].get("news_titles", [])),
                          "minecraft_release": report["trends"]["minecraft"].get("latest_release"),
                          "api_errors": report["trends"]["errors"],
                          "format": report["content_format_candidate"],
                          "queue_items": len(report["queue"]["items"])}, ensure_ascii=False))
        return 0 if not report["trends"]["errors"] else 2
    except Exception as exc:
        watchdog(f"agent run failed: {type(exc).__name__}: {exc}", failed=True)
        return 1

if __name__ == "__main__":
    sys.exit(main())
