#!/usr/bin/env python3
"""Real, auditable public gameplay source probe. Never bypasses login or paywalls."""
import json, re, subprocess, tempfile, html, urllib.parse
from pathlib import Path
import requests

GAMES = {
    "roblox": {
        "query": "Roblox obby gameplay no commentary",
        "queries": ["Roblox obby gameplay no commentary", "Roblox gameplay Creative Commons", "Roblox parkour gameplay"],
    },
    "minecraft": {
        "query": "Minecraft parkour gameplay no commentary",
        "queries": ["Minecraft parkour gameplay no commentary", "Minecraft gameplay Creative Commons", "Minecraft speedrun gameplay"],
    },
    "fortnite": {
        "query": "Fortnite creative gameplay no commentary",
        "queries": ["Fortnite creative gameplay no commentary", "Fortnite gameplay Creative Commons", "Fortnite parkour creative mode"],
    },
}
SEARCH_PLATFORMS = [
    ("YouTube", "https://www.youtube.com/results?search_query={q}&sp=EgIwAQ%253D%253D", "youtube.com"),
    ("Dailymotion", "https://www.dailymotion.com/search/{q}/videos", "dailymotion.com"),
    ("Vimeo", "https://vimeo.com/search?q={q}", "vimeo.com"),
    ("Rumble", "https://rumble.com/search/video?q={q}", "rumble.com"),
    ("Internet Archive", "https://archive.org/advancedsearch.php?q={q}+AND+mediatype%3Amovies+AND+%28licenseurl%3A%2Acreativecommons%2A+OR+licenseurl%3A%2Apublicdomain%2A%29&fl%5B%5D=identifier&fl%5B%5D=title&fl%5B%5D=licenseurl&rows=10&page=1&output=json", "archive.org"),
    ("Medal.tv", "https://medal.tv/search?q={q}", "medal.tv"),
    ("Twitch clips", "https://clips.twitch.tv/", "twitch.tv"),
    ("Official trailers", "https://www.youtube.com/results?search_query={q}+official+trailer", "youtube.com"),
    ("Pexels", "https://www.pexels.com/search/videos/{q}/", "pexels.com"),
    ("Pixabay", "https://pixabay.com/videos/search/{q}/", "pixabay.com"),
    ("Mixkit", "https://mixkit.co/free-stock-video/{q}/", "mixkit.co"),
]
SEED_URLS = {
    "roblox": [
        ("YouTube Creative Commons", "https://www.youtube.com/results?search_query=Roblox+gameplay+creative+commons&sp=EgIwAQ%253D%253D"),
        ("Internet Archive", "https://archive.org/advancedsearch.php?q=title%3A%28roblox%29+AND+mediatype%3Amovies&fl%5B%5D=identifier&rows=10&page=1&output=json"),
        ("Pexels", "https://www.pexels.com/search/videos/video%20game/"),
        ("Pixabay", "https://pixabay.com/videos/search/video%20game/"),
        ("Mixkit", "https://mixkit.co/free-stock-video/game/"),
    ],
    "minecraft": [
        ("Wikimedia Commons", "https://commons.wikimedia.org/wiki/File:Minecraft_Beta_Gameplay.webm"),
        ("Internet Archive", "https://archive.org/advancedsearch.php?q=title%3A%28minecraft%29+AND+mediatype%3Amovies&fl%5B%5D=identifier&rows=10&page=1&output=json"),
        ("Official trailers", "https://www.minecraft.net/en-us"),
        ("Pexels", "https://www.pexels.com/search/videos/minecraft/"),
        ("Pixabay", "https://pixabay.com/videos/search/minecraft/"),
        ("Mixkit", "https://mixkit.co/free-stock-video/game/"),
    ],
    "fortnite": [
        ("YouTube Creative Commons", "https://www.youtube.com/results?search_query=Fortnite+creative+gameplay+creative+commons&sp=EgIwAQ%253D%253D"),
        ("Internet Archive", "https://archive.org/advancedsearch.php?q=title%3A%28fortnite%29+AND+mediatype%3Amovies&fl%5B%5D=identifier&rows=10&page=1&output=json"),
        ("Pexels", "https://www.pexels.com/search/videos/video%20game/"),
        ("Pixabay", "https://pixabay.com/videos/search/fortnite/"),
        ("Mixkit", "https://mixkit.co/free-stock-video/game/"),
    ],
}
MIN_READY_PER_GAME = 5
session = requests.Session()
session.headers["User-Agent"] = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 PublicMediaProbe/1.0"
rows, ready = [], []

def run(cmd, timeout=90):
    try:
        return subprocess.run(cmd, text=True, capture_output=True, timeout=timeout)
    except FileNotFoundError as e:
        return subprocess.CompletedProcess(cmd, 127, "", f"missing tool: {cmd[0]}: {e}")
    except Exception as e:
        return subprocess.CompletedProcess(cmd, 1, "", f"{type(e).__name__}: {e}")

def record(game, platform, url, status, error="", creator="", license_name="", extra=None):
    row = {
        "game": game,
        "platform": platform,
        "url": url,
        "downloaded": status == "downloaded",
        "result": status,
        "error": (error or "")[:500],
        "creator": creator,
        "license": license_name,
    }
    if extra:
        row.update(extra)
    rows.append(row)
    print(json.dumps({"probe": row}, ensure_ascii=False), flush=True)

def _cc_license_ok(lic):
    l = str(lic or "").lower()
    return any(x in l for x in ("creative commons", "cc-by", "cc by", "public domain", "cc0", "pdm"))

def _stock_license_ok(platform, lic):
    l = str(lic or "").lower()
    if "all rights reserved" in l:
        return False
    if platform in ("Pexels", "Pixabay", "Mixkit"):
        return True
    return False

def _looks_like_facecam_or_watermark(title, description=""):
    text = f"{title} {description}".lower()
    bad = ["facecam", "face cam", "react", "reaction", "webcam", "my face", "tiktok watermark", "subscribe watermark"]
    return any(b in text for b in bad)

def extract_links(platform, query, template, domain):
    quoted = urllib.parse.quote(query)
    target = template.format(q=quoted)
    links, native_error = [], ""
    if platform == "Internet Archive":
        try:
            resp = session.get(target, timeout=25)
            resp.raise_for_status()
            docs = resp.json().get("response", {}).get("docs", [])
            for doc in docs:
                ident = doc.get("identifier")
                if ident:
                    links.append(f"https://archive.org/details/{ident}")
        except Exception as exc:
            native_error = f"archive API: {type(exc).__name__}: {exc}"
        return list(dict.fromkeys(links))[:3], ("" if links else native_error or "Archive API returned zero CC/public-domain movie items")

    if platform in ("YouTube", "Official trailers"):
        yt_query = f"ytsearch5:{query}" + (" official trailer" if platform == "Official trailers" else "")
        p = run(["yt-dlp", "--flat-playlist", "--dump-single-json", "--no-warnings", "--no-playlist", yt_query], 45)
        if p.returncode == 0:
            try:
                data = json.loads(p.stdout.splitlines()[-1])
                for item in data.get("entries") or [data]:
                    if not item:
                        continue
                    link = item.get("webpage_url") or item.get("original_url") or item.get("url")
                    if link and str(link).startswith("http"):
                        links.append(str(link))
            except Exception as exc:
                native_error = f"yt-dlp search parse: {type(exc).__name__}: {exc}"
        else:
            native_error = (p.stderr or p.stdout or "yt-dlp search returned no result")[-500:]
        return list(dict.fromkeys(links))[:3], ("" if links else native_error or "yt-dlp search completed; zero playable URLs")

    p = run(["yt-dlp", "--flat-playlist", "--dump-single-json", "--no-warnings", "--no-playlist", target], 45)
    if p.returncode == 0:
        try:
            data = json.loads(p.stdout.splitlines()[-1])
            for item in data.get("entries") or [data]:
                if not item:
                    continue
                link = item.get("webpage_url") or item.get("original_url") or item.get("url")
                if link and str(link).startswith("http"):
                    links.append(str(link))
        except Exception as exc:
            native_error = f"yt-dlp search parse: {type(exc).__name__}: {exc}"
        else:
            native_error = ""
    else:
        native_error = (p.stderr or p.stdout or "yt-dlp search returned no result")[-500:]

    if not links:
        try:
            resp = session.get(target, timeout=25)
            resp.raise_for_status()
            for raw in re.findall(r'href=["\']([^"\']+)["\']', resp.text):
                raw = html.unescape(raw)
                if raw.startswith("//"):
                    raw = "https:" + raw
                elif raw.startswith("/"):
                    raw = "https://" + urllib.parse.urlparse(target).netloc + raw
                parsed = urllib.parse.urlparse(raw)
                if parsed.scheme in ("http", "https") and domain in parsed.netloc:
                    if any(x in parsed.path.lower() for x in (".css", ".js", ".png", ".jpg", ".svg", "/about", "/privacy", "/terms", "/login")):
                        continue
                    links.append(raw)
        except Exception as exc:
            native_error += f"; page fallback: {type(exc).__name__}: {exc}"
    links = list(dict.fromkeys(links))[:3]
    return links, ("" if links else native_error or "Search completed; no playable candidate URLs extracted")

def verify_and_download(game, platform, url, base_name):
    meta = run(["yt-dlp", "--dump-single-json", "--no-warnings", "--no-playlist", url], 60)
    if meta.returncode:
        record(game, platform, url, "failed", (meta.stderr or meta.stdout or "yt-dlp metadata failed")[-500:])
        return False
    try:
        info = json.loads(meta.stdout.splitlines()[-1])
    except Exception as exc:
        record(game, platform, url, "failed", f"metadata parse: {type(exc).__name__}: {exc}")
        return False
    title = str(info.get("title") or "")
    desc = str(info.get("description") or "")
    lic = str(info.get("license") or info.get("license_name") or info.get("licenseurl") or "")
    creator = str(info.get("uploader") or info.get("channel") or info.get("artist") or "Unknown")
    if _looks_like_facecam_or_watermark(title, desc):
        record(game, platform, url, "rejected", "Facecam or watermark metadata", creator, lic)
        return False
    if not (_cc_license_ok(lic) or _stock_license_ok(platform, lic)):
        record(game, platform, url, "rejected", "No explicit CC/public-domain/free-stock license metadata", creator, lic)
        return False
    try:
        duration = float(info.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration < 15:
        record(game, platform, url, "rejected", f"Too short: {duration:.1f}s < 15s", creator, lic)
        return False
    with tempfile.TemporaryDirectory() as td:
        out = str(Path(td) / "candidate.%(ext)s")
        dl = run(["yt-dlp", "--no-warnings", "--no-playlist", "--max-filesize", "250M",
                  "-f", "bestvideo[height>=720]+bestaudio/best[height>=720]/best", "-o", out, url], 180)
        media = next(Path(td).glob("candidate.*"), None)
        if dl.returncode or media is None or media.stat().st_size < 10000:
            record(game, platform, url, "failed", (dl.stderr or dl.stdout or "download produced no usable media")[-500:], creator, lic)
            return False
        probe = run(["ffprobe", "-v", "error", "-show_entries",
                     "format=duration,size:stream=codec_type,width,height", "-of", "json", str(media)], 30)
        if probe.returncode:
            record(game, platform, url, "failed", "ffprobe: " + (probe.stderr or "")[-300:], creator, lic)
            return False
        try:
            dat = json.loads(probe.stdout)
            streams = dat.get("streams", [])
            v = next((s for s in streams if s.get("codec_type") == "video"), {})
            dur = float(dat.get("format", {}).get("duration") or 0)
            size = int(dat.get("format", {}).get("size") or media.stat().st_size)
            w = int(v.get("width") or 0)
            h = int(v.get("height") or 0)
        except Exception as exc:
            record(game, platform, url, "failed", f"ffprobe parse: {type(exc).__name__}: {exc}", creator, lic)
            return False
        if dur < 15 or min(w, h) < 720:
            record(game, platform, url, "rejected", f"Quality gate: duration={dur:.1f}s resolution={w}x{h}", creator, lic)
            return False
        folder = Path(game.title() + "_Clips")
        folder.mkdir(exist_ok=True)
        dest = folder / f"{base_name}.mp4"
        conv = run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(media),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                    "-pix_fmt", "yuv420p", "-an", str(dest)], 240)
        if conv.returncode or not dest.exists() or dest.stat().st_size < 10000:
            record(game, platform, url, "failed", "ffmpeg convert: " + (conv.stderr or "")[-300:], creator, lic)
            return False
        item = {
            "game": game, "platform": platform, "url": url, "creator": creator, "license": lic or "free-stock",
            "local_file": str(dest), "credit": f"{creator} — {lic or 'free-stock'}; {url}",
            "duration": dur, "resolution": f"{w}x{h}", "size_bytes": dest.stat().st_size,
        }
        ready.append(item)
        record(game, platform, url, "downloaded", "", creator, item["license"],
               {"duration": dur, "resolution": item["resolution"], "local_file": str(dest), "size_bytes": item["size_bytes"]})
        return True

def main():
    for game, cfg in GAMES.items():
        seen = set()
        base_idx = 0
        for platform, template, domain in SEARCH_PLATFORMS:
            if sum(1 for x in ready if x["game"] == game) >= MIN_READY_PER_GAME:
                break
            query = cfg["query"]
            links, search_error = extract_links(platform, query, template, domain)
            if search_error:
                record(game, platform, "search:" + query, "search_failed", search_error)
            if not links and not search_error:
                record(game, platform, "search:" + query, "no_results", "Search completed; zero links returned")
            for url in links:
                if sum(1 for x in ready if x["game"] == game) >= MIN_READY_PER_GAME:
                    break
                if url in seen:
                    continue
                seen.add(url)
                base_idx += 1
                verify_and_download(game, platform, url, f"{platform.lower().replace(' ', '_')}_{game}_{base_idx}")
        for platform, url in SEED_URLS.get(game, []):
            if sum(1 for x in ready if x["game"] == game) >= MIN_READY_PER_GAME:
                break
            if url in seen:
                continue
            seen.add(url)
            base_idx += 1
            verify_and_download(game, platform, url, f"seed_{platform.lower().replace(' ', '_')}_{game}_{base_idx}")

    platform_names = [p for p, _, _ in SEARCH_PLATFORMS] + sorted({p for urls in SEED_URLS.values() for p, _ in urls})
    stats = {}
    for platform in platform_names:
        subset = [x for x in rows if x["platform"] == platform]
        stats[platform] = {
            "tried": len(subset),
            "downloaded": sum(x["downloaded"] for x in subset),
            "failed": sum(x["result"] in ("failed", "search_failed", "no_results") for x in subset),
            "rejected": sum(x["result"] == "rejected" for x in subset),
        }
    counts = {g: sum(1 for x in ready if x["game"] == g) for g in GAMES}
    Path("source_probe_report.json").write_text(json.dumps({
        "platforms": stats,
        "games": {g: {"ready": counts[g], "target": MIN_READY_PER_GAME} for g in GAMES},
        "candidates": rows,
        "ready_pool": ready,
        "min_ready_per_game": MIN_READY_PER_GAME,
    }, indent=2, ensure_ascii=False))
    Path("probe_attempts.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows))
    lines = [
        "# Runtime-ready source pool (CC/public-domain/free-stock metadata verified)",
        "# Every search, metadata check, rejection and download error is logged in probe_attempts.jsonl.",
    ]
    for x in ready:
        lines.append(" | ".join([x["game"], x["platform"], x["creator"], x["url"], x["license"],
                                 x["credit"], x["resolution"], f'{x["duration"]:.1f}s', x["local_file"]]))
    Path("sources.txt").write_text("\n".join(lines) + "\n")
    print(json.dumps({"games": counts, "platforms": stats, "attempts": len(rows)}, indent=2))

if __name__ == "__main__":
    main()
