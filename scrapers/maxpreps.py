import json
import os
import re
from bs4 import BeautifulSoup
import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def load_manual_maxpreps(path: str = "data/maxpreps_manual.json") -> dict:
    """Optional curated box scores / player stats exported or pasted from MaxPreps."""
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def try_fetch_next_data(url: str) -> dict | None:
    """Best-effort static fetch; returns None if blocked or non-JSON."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            return None
        soup = BeautifulSoup(resp.text, "lxml")
        tag = soup.find("script", id="__NEXT_DATA__")
        if tag and tag.string:
            return json.loads(tag.string)
    except Exception:
        return None
    return None


def scrape_maxpreps_sources(urls_by_sport: dict[str, list[str]]) -> dict:
    """
    Returns normalized overlay records:
      {
        "<Sport>": {
          "games": [...],        # {date, teamA, teamB, score, source: "maxpreps"}
          "playerStats": [...]   # {school, player, statLine, source: "maxpreps"}
        }
      }
    """
    merged = load_manual_maxpreps()
    for sport, urls in urls_by_sport.items():
        bucket = merged.setdefault(sport, {"games": [], "playerStats": []})
        for url in urls:
            payload = try_fetch_next_data(url)
            if not payload:
                print(f"[MAXPREPS] Skipped/blocked (use manual JSON or Playwright): {url}")
                continue
            raw_text = json.dumps(payload)
            # Extract lightweight score pairs if present in hydration payload
            for m in re.finditer(r'"opponentName":"([^"]+)".{0,120}?"teamScore":(\d+).{0,120}?"opponentScore":(\d+)', raw_text):
                bucket["games"].append({
                    "teamB": m.group(1),
                    "score": f"{m.group(2)}-{m.group(3)}",
                    "source": "maxpreps",
                    "sourceUrl": url,
                })
    return merged
