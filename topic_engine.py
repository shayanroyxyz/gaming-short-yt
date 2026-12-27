#!/usr/bin/env python3
"""Topic-first selector: weighted game lane, rotating format, concrete topic."""
import json, os, random
from pathlib import Path
STATE_DIR=Path(".format-state")
STATE_FILE=STATE_DIR/"format_history.json"
LANES={"roblox":45,"minecraft":30,"fortnite":15,"facts":10}
FORMATS=("story","ranking_top3","fact","challenge","mistake","versus","pov","99_vs_1")
TOPICS={"roblox":["Brookhaven secret doors","Fisch hidden treasure chests","Adopt Me pet tricks","99 Nights forest campfire","Steal An Egg rare egg"],"minecraft":["ravine jump","secret doors","village blacksmith loot","water bucket clutch","redstone hidden entrance"],"fortnite":["zero build final circle","creative map hidden rooms","storm rotation","shield potion timing","supply drop route"],"facts":["Minecraft redstone doors","Roblox hidden rooms","Fortnite storm rotation"]}
def choose_topic(state=None,forced_lane=None,rng=None):
 state=state if isinstance(state,dict) else {};rng=rng or random
 lane=str(forced_lane or state.get("selected_lane") or "").lower()
 if lane not in LANES:lane=rng.choices(list(LANES),weights=list(LANES.values()),k=1)[0]
 hist=state.get("format_history",[]);hist=hist if isinstance(hist,list) else []
 last=str(hist[-1] if hist else state.get("last_format") or "")
 fmt=rng.choice([x for x in FORMATS if x!=last]);topic=rng.choice(TOPICS[lane]);game=lane
 if lane=="facts":game="minecraft" if topic.lower().startswith("minecraft") else "roblox" if topic.lower().startswith("roblox") else "fortnite"
 return {"lane":lane,"game":game,"format":fmt,"topic":topic,"search_query":f"{game} {topic} gameplay no commentary"}
def make_script(s):
 t=str(s["topic"]);f=s["format"];game=str(s["game"]).title()
 hooks={
  "story":f"{game}: What happened during {t}?",
  "ranking_top3":f"{game}: Which detail makes {t} stand out?",
  "fact":f"{game}: Did you notice this about {t}?",
  "challenge":f"{game}: Can you handle the {t} challenge?",
  "mistake":f"{game}: Are you making this {t} mistake?",
  "versus":f"{game}: Which side wins in {t}?",
  "pov":f"{game}: What if you tried {t} this way?",
  "99_vs_1":f"{game}: Are you doing {t} the wrong way?"
 }
 if f=="99_vs_1":
  lines=[hooks[f],"The first version shows the common mistake.","The second version shows the better choice.",
         "Compare the timing and watch what changes.","One small detail can decide the whole result.",
         "Do not guess what the footage cannot prove.",
         f"Are you in the 1%? Yes or No? {game}."]
 else:
  lines=[hooks[f],f"One small choice can change the whole result.",
         "Watch the exact moment the move begins.",
         "Notice what happens just before the outcome.",
         "The timing matters more than the speed.",
         f"Look closely at the detail most players miss in {t}.",
         "Would you make the same choice after seeing it?",
         f"{game}."]
 return "\n".join(lines)

def main():
 STATE_DIR.mkdir(exist_ok=True)
 try:state=json.loads(STATE_FILE.read_text())
 except Exception:
  try:state=json.loads(Path("agent_state.json").read_text())
  except Exception:state={}
 lane=os.environ.get("BOT_LANE","");s=choose_topic(state,lane if lane in LANES else None);s["script"]=make_script(s)
 state["last_format"]=s["format"];state["format_history"]=(state.get("format_history",[])+[s["format"]])[-20:]
 STATE_FILE.write_text(json.dumps(state,indent=2)+"\n");Path("run_selection.json").write_text(json.dumps(s,indent=2)+"\n")
 Path("topic_script.txt").write_text(s["script"]+"\n");print("TOPIC_FIRST",json.dumps(s))
if __name__=="__main__":main()
