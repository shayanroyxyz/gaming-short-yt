"""Weekly Roblox subgame trend refresh; writes only a replaceable trend catalog."""
import datetime as dt
import json
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "trend_catalog.json"
CANDIDATES = [
    "Grow a Garden 2", "Grow a Garden", "99 Nights in the Forest",
    "Steal a Brainrot", "Adopt Me", "Brookhaven RP", "Fisch", "Dress To Impress",
]
MIN_PLAYERS = 25000
HEADERS = {"User-Agent": "JUST-A-STRANGER-TrendBot/1.0 (weekly Roblox trend refresh)"}


def get_json(url, params):
    delays = (5, 15, 45)
    for attempt in range(4):
        response = requests.get(url, params=params, headers=HEADERS, timeout=20)
        if response.status_code != 429:
            response.raise_for_status()
            return response.json()
        response.close()
        if attempt < 3:
            time.sleep(delays[attempt])
    raise RuntimeError("Roblox trend API remained rate-limited after 5/15/45-second backoff.")


def main():
    games = []
    for query in CANDIDATES:
        data = get_json("https://apis.roblox.com/search-api/omni-search",
                        {"searchQuery": query, "sessionId": "0", "pageType": "Game"})
        rows = []
        for group in data.get("searchResults", []):
            if isinstance(group, dict):
                rows.extend(row for row in group.get("contents", []) if isinstance(row, dict))
        normalized = "".join(ch.lower() for ch in query if ch.isalnum())
        matches = [row for row in rows if normalized and normalized in
                   "".join(ch.lower() for ch in str(row.get("name", "")) if ch.isalnum())]
        if not matches:
            continue
        best = max(matches, key=lambda row: int(row.get("playerCount") or 0))
        players = int(best.get("playerCount") or 0)
        if players >= MIN_PLAYERS:
            games.append({"name": str(best.get("name") or query), "query": query,
                          "playing": players, "place_id": best.get("rootPlaceId") or best.get("id")})
    games.sort(key=lambda row: row["playing"], reverse=True)
    if not games:
        raise RuntimeError("No Roblox subgames cleared the live-player floor; previous catalog preserved.")
    payload = {"refreshed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
               "source": "Roblox public omni-search playerCount",
               "minimum_live_players": MIN_PLAYERS, "games": games[:8]}
    OUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
