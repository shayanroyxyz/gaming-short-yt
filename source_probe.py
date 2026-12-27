#!/usr/bin/env python3
"""Topic-first, auditable public gameplay source probe. Metadata and download are tested per candidate."""
import json,re,subprocess,tempfile,html,urllib.parse
from pathlib import Path
import requests
PLATFORMS=[
 ("YouTube","ytsearch10:{q}","youtube.com"),
 ("Dailymotion","https://www.dailymotion.com/search/{q}/videos","dailymotion.com"),
 ("Vimeo","https://vimeo.com/search?q={q}","vimeo.com"),
 ("Rumble","https://rumble.com/search/video?q={q}","rumble.com"),
 ("Bilibili","https://search.bilibili.com/all?keyword={q}","bilibili.com"),
 ("Twitch clips","https://www.twitch.tv/search?term={q}","twitch.tv"),
 ("Reddit","https://www.reddit.com/search/?q={q}&type=video","reddit.com"),
 ("Streamable","https://streamable.com/search?q={q}","streamable.com")]
GAMES={"roblox":"Brookhaven secret doors","minecraft":"ravine jump","fortnite":"zero build final circle"}
TARGET=10
S=requests.Session();S.headers["User-Agent"]="Mozilla/5.0 (compatible; PublicGameplayProbe/2.0)"
ROWS=[];READY=[]
def run(cmd,timeout=90):
 try:return subprocess.run(cmd,text=True,capture_output=True,timeout=timeout)
 except Exception as e:return subprocess.CompletedProcess(cmd,1,"",f"{type(e).__name__}: {e}")
def log(game,fmt,topic,platform,title,url,result,error="",creator="",lic=""):
 x={"game":game,"format":fmt,"topic":topic,"platform":platform,"title":title,"link":url,"result":result,"error":str(error)[:500],"creator":creator,"license":lic}
 ROWS.append(x);print("PROBE "+json.dumps(x,ensure_ascii=False),flush=True)
def links_for(platform,template,query,domain):
 target=template.format(q=urllib.parse.quote(query));links=[];error=""
 expr=template.format(q=query)
 p=run(["yt-dlp","--flat-playlist","--dump-single-json","--no-warnings","--no-playlist",expr],60)
 if p.returncode==0:
  try:
   d=json.loads(p.stdout.splitlines()[-1])
   for row in d.get("entries") or [d]:
    u=row.get("webpage_url") or row.get("original_url") or row.get("url")
    # Flat YouTube search entries frequently expose only an 11-character video ID.
    if not (u and str(u).startswith("http")) and platform=="YouTube":
     ident=str(row.get("id") or u or "").strip()
     extractor=str(row.get("extractor_key") or row.get("ie_key") or row.get("extractor") or "").lower()
     if ident and ("youtube" in extractor or re.fullmatch(r"[A-Za-z0-9_-]{11}",ident)):
      u="https://www.youtube.com/watch?v="+ident
    if u and str(u).startswith("http"):links.append(str(u))
  except Exception as e:error=f"yt-dlp parse: {type(e).__name__}: {e}"
 else:error=(p.stderr or p.stdout or "yt-dlp search unavailable")[-400:]
 if not links:
  try:
   r=S.get(target,timeout=20);r.raise_for_status()
   for raw in re.findall("href=[\"']([^\"']+)[\"']",r.text):
    raw=html.unescape(raw)
    if raw.startswith("//"):raw="https:"+raw
    elif raw.startswith("/"):raw="https://"+domain+raw
    u=urllib.parse.urlparse(raw)
    if u.scheme in ("http","https") and domain in u.netloc and not any(t in u.path.lower() for t in (".js",".css",".png",".jpg","/login","/privacy")):links.append(raw)
  except Exception as e:error+=f"; page search: {type(e).__name__}: {e}"
 return list(dict.fromkeys(links))[:10],error
def probe_candidate(game,fmt,topic,platform,url,index):
 p=run(["yt-dlp","--dump-single-json","--no-warnings","--no-playlist",url],60)
 if p.returncode:log(game,fmt,topic,platform,"",url,"failed",p.stderr or p.stdout or "metadata failed");return False
 try:info=json.loads(p.stdout.splitlines()[-1])
 except Exception as e:log(game,fmt,topic,platform,"",url,"failed",f"metadata parse: {e}");return False
 title=str(info.get("title") or "");desc=str(info.get("description") or "")
 lic=str(info.get("license") or info.get("license_name") or info.get("licenseurl") or "")
 creator=str(info.get("uploader") or info.get("channel") or "Unknown")
 if re.search(r"\b(?:gta\s*[456]?|gtav|gtavi|grand theft auto)\b",title+" "+url,re.I):
  log(game,fmt,topic,platform,title,url,"rejected","GTA content prohibited",creator,lic);return False
 if game not in title.lower():log(game,fmt,topic,platform,title,url,"rejected","Title game mismatch",creator,lic);return False
 def norm_token(value):
  value=value.lower()
  return value[:-1] if len(value)>4 and value.endswith("s") else value
 tokens=[norm_token(x) for x in re.findall(r"[a-z0-9]+",topic) if len(x)>2]
 title_tokens={norm_token(x) for x in re.findall(r"[a-z0-9]+",title)}
 if not all(x in title_tokens for x in tokens):log(game,fmt,topic,platform,title,url,"rejected","Title does not contain topic tokens",creator,lic);return False
 if re.search(r"face\s?cam|webcam|reaction|react|watermark|subscribe",title+" "+desc,re.I):
  log(game,fmt,topic,platform,title,url,"rejected","Facecam/reaction/watermark metadata",creator,lic);return False
 if not any(x in lic.lower() for x in ("creative commons","cc-by","cc by","public domain","cc0","pdm")):
  log(game,fmt,topic,platform,title,url,"rejected","No verifiable CC/public-domain license metadata",creator,lic);return False
 if float(info.get("duration") or 0)<15:log(game,fmt,topic,platform,title,url,"rejected","Duration under 15 seconds",creator,lic);return False
 with tempfile.TemporaryDirectory() as td:
  out=str(Path(td)/"clip.%(ext)s")
  dl=run(["yt-dlp","--no-warnings","--no-playlist","--max-filesize","250M","-f","bestvideo[height>=720]+bestaudio/best[height>=720]/best","-o",out,url],180)
  media=next(Path(td).glob("clip.*"),None)
  if dl.returncode or not media or media.stat().st_size<10000:
   log(game,fmt,topic,platform,title,url,"failed",dl.stderr or dl.stdout or "download failed",creator,lic);return False
  pp=run(["ffprobe","-v","error","-show_entries","format=duration:stream=codec_type,width,height","-of","json",str(media)],30)
  if pp.returncode:log(game,fmt,topic,platform,title,url,"failed",pp.stderr or "ffprobe failed",creator,lic);return False
  meta=json.loads(pp.stdout);v=next((x for x in meta.get("streams",[]) if x.get("codec_type")=="video"),{})
  width=int(v.get("width") or 0);height=int(v.get("height") or 0);duration=float(meta.get("format",{}).get("duration") or 0)
  if duration<15 or min(width,height)<720:
   log(game,fmt,topic,platform,title,url,"rejected",f"Quality gate {width}x{height} {duration:.1f}s",creator,lic);return False
  folder=Path(game.title()+"_Clips");folder.mkdir(exist_ok=True);dest=folder/f"topic_pool_{index:02d}.mp4"
  cv=run(["ffmpeg","-y","-loglevel","error","-i",str(media),"-c:v","libx264","-preset","veryfast","-crf","23","-pix_fmt","yuv420p","-an",str(dest)],240)
  if cv.returncode or not dest.exists() or dest.stat().st_size<10000:
   log(game,fmt,topic,platform,title,url,"failed","ffmpeg conversion: "+cv.stderr,creator,lic);return False
  item={"game":game,"format":fmt,"topic":topic,"platform":platform,"creator":creator,"link":url,"license":lic,"credit":f"{creator} — {lic}; {url}","local_file":str(dest),"duration":duration,"resolution":f"{width}x{height}","size_bytes":dest.stat().st_size,"title":title}
  READY.append(item);dest.with_suffix(".json").write_text(json.dumps(item,indent=2)+"\n")
  log(game,fmt,topic,platform,title,url,"downloaded","",creator,lic);return True
def main():
 try:sel=json.loads(Path("run_selection.json").read_text())
 except Exception:sel={"lane":"minecraft","game":"minecraft","format":"fact","topic":"ravine jump"}
 active=str(sel.get("game","minecraft")).lower()
 topics={g:(str(sel.get("topic")) if g==active else t) for g,t in GAMES.items()}
 for game,base_topic in topics.items():
  fmt=sel.get("format","fact") if game==active else "fact";seen=set();index=0
  alternates=[]
  if game==active:
   pool_topics=["secret doors","village blacksmith loot"] if game=="minecraft" else ["Brookhaven secret doors","Adopt Me pet tricks"] if game=="roblox" else ["storm rotation","creative map hidden rooms"]
   alternates=[x for x in pool_topics if x!=base_topic][:2]
  for topic_attempt,topic in enumerate([base_topic]+alternates,1):
   before=sum(x["game"]==game for x in READY);query=f"{game} {topic} gameplay no commentary"
   for platform,template,domain in PLATFORMS:
    if sum(x["game"]==game for x in READY)>=TARGET:break
    candidates,error=links_for(platform,template,query,domain)
    if error:log(game,fmt,topic,platform,"","search:"+query,"search_failed",error)
    for url in candidates[:10]:
     if url in seen:continue
     seen.add(url);index+=1;probe_candidate(game,fmt,topic,platform,url,index)
     if sum(x["game"]==game for x in READY)>=TARGET:break
   after=sum(x["game"]==game for x in READY)
   if game==active and before==0 and after>0 and topic!=base_topic:
    sel["topic"]=topic;sel["search_query"]=query
    from topic_engine import make_script
    sel["script"]=make_script(sel)
    Path("run_selection.json").write_text(json.dumps(sel,indent=2)+"\n")
    Path("topic_script.txt").write_text(sel["script"]+"\n")
    print("TOPIC_CHANGED_AFTER_NO_MATCH",json.dumps(sel),flush=True)
   if after>before or after>=TARGET:break
 # If the selected topic has no usable source, retarget only to a game that has a
 # verified, downloaded candidate; regenerate the script before rendering it.
 selected_game=str(sel.get("game") or active).lower()
 if not any(x.get("game")==selected_game for x in READY):
  fallback=next((x for x in READY if x.get("game") in ("minecraft","roblox","fortnite")),None)
  if fallback:
   game=fallback["game"];topic=str(fallback.get("topic") or fallback.get("title") or "")
   sel.update(lane=game,game=game,topic=topic,
              search_query=f"{game} {topic} gameplay no commentary")
   from topic_engine import make_script
   sel["script"]=make_script(sel)
   Path("run_selection.json").write_text(json.dumps(sel,indent=2)+"\\n")
   Path("topic_script.txt").write_text(sel["script"]+"\\n")
   print("TOPIC_RETARGETED_TO_VERIFIED_POOL",json.dumps(sel,ensure_ascii=False),flush=True)
 for game in GAMES:
  folder=Path(game.title()+"_Clips");folder.mkdir(exist_ok=True)
  for side in folder.glob("*.json"):
   try:
    item=json.loads(side.read_text())
    if item.get("game")==game and item.get("topic") and item.get("license") and not re.search(r"\b(?:gta\s*[456]?|gtav|gtavi|grand theft auto)\b",item.get("title",""),re.I):
     if not any(x.get("local_file")==item.get("local_file") for x in READY):READY.append(item)
   except Exception:pass
 counts={g:sum(x["game"]==g for x in READY) for g in GAMES};platforms={}
 for platform,_,_ in PLATFORMS:
  rows=[x for x in ROWS if x["platform"]==platform]
  platforms[platform]={"tried":len(rows),"downloaded":sum(x["result"]=="downloaded" for x in rows),"failed":sum(x["result"] in ("failed","search_failed") for x in rows),"rejected":sum(x["result"]=="rejected" for x in rows)}
 Path("probe_attempts.jsonl").write_text("".join(json.dumps(x,ensure_ascii=False)+"\n" for x in ROWS))
 Path("source_probe_report.json").write_text(json.dumps({"platforms":platforms,"games":{g:{"ready":counts[g],"target":TARGET} for g in GAMES},"candidates":ROWS,"ready_pool":READY},indent=2,ensure_ascii=False))
 lines=["# URL | game: format: topic: title | license | credit"]
 for x in READY:lines.append(" | ".join([x["link"],f'{x["game"]}: {x["format"]}: {x["topic"]}: {x["title"]}',x["license"],x["credit"]]))
 Path("sources.txt").write_text("\n".join(lines)+"\n")
 print(json.dumps({"games":counts,"platforms":platforms,"attempts":len(ROWS)},indent=2))
if __name__=="__main__":main()
