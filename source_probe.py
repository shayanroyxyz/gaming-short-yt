#!/usr/bin/env python3
"""Real, auditable public gameplay source probe. Never bypasses login or paywalls."""
import json, re, subprocess, tempfile, html, urllib.parse
from pathlib import Path
import requests

GAMES = {
    "roblox": "Roblox obby gameplay no commentary",
    "minecraft": "Minecraft parkour gameplay no commentary",
    "fortnite": "Fortnite creative gameplay no commentary",
}
SEARCH = {
    "YouTube": ("ytsearch3:", "youtube.com"),
    "Dailymotion": ("https://www.dailymotion.com/search/{q}/videos", "dailymotion.com"),
    "Vimeo": ("https://vimeo.com/search?q={q}", "vimeo.com"),
    "Rumble": ("https://rumble.com/search/video?q={q}", "rumble.com"),
    "Bilibili": ("https://search.bilibili.com/video?keyword={q}", "bilibili.com"),
    "Reddit": ("https://www.reddit.com/search.json?q={q}&limit=10", "reddit.com"),
    "Twitch clips": ("https://www.twitch.tv/search?term={q}", "twitch.tv"),
    "Streamable": ("https://www.google.com/search?q=site%3Astreamable.com+{q}", "streamable.com"),
}
SEEDS = {
    "Internet Archive": ["https://archive.org/advancedsearch.php?q=title%3A%28minecraft%29+AND+mediatype%3Amovies&fl%5B%5D=identifier&rows=5&page=1&output=json"],
    "Medal.tv": ["https://medal.tv/search?q=minecraft%20parkour"],
    "Official trailer/press kit": ["https://www.minecraft.net/en-us"],
    "Pexels": ["https://www.pexels.com/search/videos/parkour/"],
    "Pixabay": ["https://pixabay.com/videos/search/parkour/"],
    "Mixkit": ["https://mixkit.co/free-stock-video/"],
}
QUERIES = {
    "roblox": "Roblox obby gameplay no commentary",
    "minecraft": "Minecraft parkour gameplay",
    "fortnite": "Fortnite creative gameplay",
}
session = requests.Session()
session.headers["User-Agent"] = "Mozilla/5.0 (compatible; PublicMediaProbe/1.0)"
rows, ready = [], []
def run(cmd, timeout=90):
    return subprocess.run(cmd, text=True, capture_output=True, timeout=timeout)
def record(game, platform, url, status, error="", creator="", license_name=""):
    rows.append({"game":game,"platform":platform,"url":url,"downloaded":status=="downloaded",
                 "result":status,"error":error,"creator":creator,"license":license_name})
def extract_links(platform, query, template, domain):
    # Prefer yt-dlp's native search/playlist extractor for supported platforms.
    if platform == "YouTube":
        target=template+query
    else:
        target=template.format(q=urllib.parse.quote(query))
    p=run(["yt-dlp","--flat-playlist","--dump-single-json","--no-warnings","--no-playlist",target],75)
    links=[]
    if p.returncode == 0:
        try:
            data=json.loads(p.stdout.splitlines()[-1])
            entries=data.get("entries") or [data]
            for item in entries:
                if not item: continue
                link=item.get("webpage_url") or item.get("original_url") or item.get("url")
                if link and str(link).startswith("http"): links.append(str(link))
        except Exception as exc:
            native_error=f"yt-dlp search parse: {type(exc).__name__}: {exc}"
        else:
            native_error=""
    else:
        native_error=(p.stderr or p.stdout or "yt-dlp search returned no result")[-500:]
    # Search page parsing is a secondary discovery path, not a success by itself.
    if not links and platform != "YouTube":
        try:
            resp=session.get(target,timeout=25); resp.raise_for_status()
            if platform=="Reddit":
                data=resp.json()
                links=["https://www.reddit.com"+x["data"]["permalink"] for x in data.get("data",{}).get("children",[])]
            else:
                for raw in re.findall(r'href=["\\']([^"\\']+)["\\']',resp.text):
                    raw=html.unescape(raw)
                    if raw.startswith("//"): raw="https:"+raw
                    if raw.startswith("/") and platform in ("Dailymotion","Vimeo","Rumble","Bilibili"):
                        raw="https://"+urllib.parse.urlparse(target).netloc+raw
                    if raw.startswith("http") and domain in urllib.parse.urlparse(raw).netloc:
                        links.append(raw)
        except Exception as exc:
            native_error += f"; page fallback: {type(exc).__name__}: {exc}"
    links=list(dict.fromkeys(links))[:3]
    return links, ("" if links else native_error or "Search completed; no playable candidate URLs extracted")

for game, query in GAMES.items():
    for platform,(template,domain) in SEARCH.items():
        links, search_error=extract_links(platform, query, template, domain)
        if search_error: record(game,platform,"search:"+query,"search_failed",search_error)
        if not links and not search_error: record(game,platform,"search:"+query,"no_results","Search completed; zero links returned")
        for url in links[:3]:
            try:
                meta=run(["yt-dlp","--dump-single-json","--no-warnings","--no-playlist",url],90)
                if meta.returncode: record(game,platform,url,"failed",meta.stderr[-500:]); continue
                info=json.loads(meta.stdout.splitlines()[-1])
                lic=str(info.get("license") or info.get("license_name") or "")
                creator=str(info.get("uploader") or info.get("channel") or "Unknown")
                if not any(x in lic.lower() for x in ("creative commons attribution","cc-by","public domain")):
                    record(game,platform,url,"rejected","No explicit CC BY/public-domain license metadata",creator,lic); continue
                with tempfile.TemporaryDirectory() as td:
                    out=str(Path(td)/"candidate.%(ext)s")
                    dl=run(["yt-dlp","--no-warnings","--no-playlist","-f","bestvideo[height>=720]+bestaudio/best[height>=720]","-o",out,url],180)
                    media=next(Path(td).glob("candidate.*"),None)
                    if dl.returncode or media is None: record(game,platform,url,"failed",dl.stderr[-500:],creator,lic); continue
                    probe=run(["ffprobe","-v","error","-show_entries","format=duration,size:stream=codec_type,width,height","-of","json",str(media)],30)
                    if probe.returncode: record(game,platform,url,"failed","ffprobe: "+probe.stderr[-300:],creator,lic); continue
                    dat=json.loads(probe.stdout); streams=dat.get("streams",[])
                    v=next((s for s in streams if s.get("codec_type")=="video"),{})
                    dur=float(dat.get("format",{}).get("duration") or 0); w=int(v.get("width") or 0); h=int(v.get("height") or 0)
                    if dur<15 or min(w,h)<720 or any(s.get("codec_type")=="audio" for s in streams):
                        record(game,platform,url,"rejected",f"quality gate: duration={dur:.1f}s resolution={w}x{h} audio_present={any(s.get('codec_type')=='audio' for s in streams)}",creator,lic); continue
                    folder=Path(game.title()+"_Clips"); folder.mkdir(exist_ok=True)
                    dest=folder/(platform.lower().replace(" ","_")+"_"+str(len(ready))+".%(ext)s")
                    saved=run(["yt-dlp","--no-warnings","--no-playlist","-f","bestvideo[height>=720]+bestaudio/best[height>=720]","-o",str(dest),url],180)
                    actual=next(folder.glob(dest.name.split(".%")[0]+".*"),None)
                    if saved.returncode or not actual: record(game,platform,url,"failed",saved.stderr[-500:],creator,lic); continue
                    item={"game":game,"platform":platform,"url":url,"creator":creator,"license":lic,"local_file":str(actual),"credit":f"{creator} — {lic}; {url}","duration":dur,"resolution":f"{w}x{h}"}
                    ready.append(item); record(game,platform,url,"downloaded","",creator,lic)
            except Exception as e: record(game,platform,url,"failed",f"{type(e).__name__}: {e}")
    # Explicit seed pages for platforms without dependable public search. Attempt each as a candidate URL.
    for platform, urls in SEEDS.items():
        for url in urls:
            try:
                p=run(["yt-dlp","--dump-single-json","--no-warnings","--no-playlist",url],60)
                if p.returncode: record(game,platform,url,"failed",p.stderr[-500:])
                else:
                    info=json.loads(p.stdout.splitlines()[-1]); lic=str(info.get("license") or "")
                    record(game,platform,url,"metadata_found","Candidate metadata found; license/download verification required",str(info.get("uploader") or "Unknown"),lic)
            except Exception as e: record(game,platform,url,"failed",f"{type(e).__name__}: {e}")

stats={}
for platform in list(SEARCH)+list(SEEDS):
    subset=[x for x in rows if x["platform"]==platform]
    stats[platform]={"tried":len(subset),"downloaded":sum(x["downloaded"] for x in subset),
                     "failed":sum(x["result"] in ("failed","search_failed","no_results") for x in subset),
                     "rejected":sum(x["result"]=="rejected" for x in subset)}
counts={g:sum(x["game"]==g for x in ready) for g in GAMES}
Path("source_probe_report.json").write_text(json.dumps({"platforms":stats,"games":{g:{"ready":counts[g]} for g in GAMES},"candidates":rows,"ready_pool":ready},indent=2))
Path("probe_attempts.jsonl").write_text("".join(json.dumps(x)+"\n" for x in rows))
lines=["# Runtime-ready source pool (CC/public-domain metadata verified)", "# Static candidate/search entry points are attempted and logged; not assumed licensed.", "Internet Archive | https://archive.org/advancedsearch.php?q=title%3A%28minecraft%29+AND+mediatype%3Amovies&fl%5B%5D=identifier&rows=5&page=1&output=json", "Medal.tv | https://medal.tv/search?q=minecraft%20parkour", "Official press kit | https://www.minecraft.net/en-us", "Pexels | https://www.pexels.com/search/videos/parkour/", "Pixabay | https://pixabay.com/videos/search/parkour/", "Mixkit | https://mixkit.co/free-stock-video/"]
for x in ready: lines.append(" | ".join([x["game"],x["platform"],x["creator"],x["url"],x["license"],x["credit"],x["resolution"],f'{x["duration"]:.1f}s',x["local_file"]]))
Path("sources.txt").write_text("\n".join(lines)+"\n")
print(json.dumps({"games":counts,"platforms":stats,"attempts":len(rows)},indent=2))
