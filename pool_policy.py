"""Pool exhaustion recovery and absolute GTA exclusion."""
import re
def is_gta_source(value):
 return bool(re.search(r"(?:\bgta\s*[456]?(?=\b|[_\-.])|\bgtav\b|\bgtavi\b|\bgrand\s+theft\s+auto\b)",str(value or ""),re.I))
def select_reuse_window(duration,window_seconds,used_starts):
 duration=float(duration);window_seconds=float(window_seconds)
 if duration<window_seconds+1.0:return None
 used=[]
 for value in used_starts or []:
  try:used.append(float(value))
  except (TypeError,ValueError):pass
 max_start=duration-window_seconds
 candidates=[round(i*5.0,2) for i in range(int(max_start//5.0)+1)]
 if round(max_start,2) not in candidates:candidates.append(round(max_start,2))
 valid=[x for x in candidates if all(abs(x-old)>=1.0 for old in used)]
 return valid[0] if valid else None
