import json
import os
from datetime import datetime, timezone

import scraper

OUTPUT_DIR = os.environ.get("OUTPUT_DIR", "data")
OUTPUT_FILE = os.path.join(OUTPUT_DIR, "d11_data.json")
MEDIA_FILE = os.path.join(OUTPUT_DIR, "media_links.json")


def game_key(date: str, team_a: str, team_b: str) -> str:
    pair = sorted([team_a.strip().lower(), team_b.strip().lower()])
    return f"{date}|{pair[0]}|{pair[1]}"


def load_media_links(path: str = MEDIA_FILE) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_merged_payload() -> dict:
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # Run GIMP discovery + parsing into the same payload shape scraper.py produces
    sports_data = {}
    for s in scraper.discover_sport_links():
        try:
            parsed = scraper.parse_district11_html(scraper.fetch_html(s["url"]))
            parsed["sourceUrl"] = s["url"]
            sports_data[s["sport"]] = parsed
        except Exception as exc:
            print(f"[WARN] {s['sport']} ({s['url']}): {exc}")

    media_links = load_media_links()

    for sport_name, sport_obj in sports_data.items():
        sport_media = media_links.get(sport_name, {})
        for g in sport_obj.get("recentGames", []):
            k = game_key(g.get("date", ""), g.get("teamA", ""), g.get("teamB", ""))
            if k in sport_media:
                g["media"] = sport_media[k]
        sport_obj.setdefault("playerStats", [])

    return {
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "source": scraper.INDEX_URL,
        "sources": [scraper.INDEX_URL],
        "sports": sports_data,
    }


def main() -> None:
    payload = build_merged_payload()
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    print(f"Merged feed written to {OUTPUT_FILE} ({len(payload['sports'])} sports)")


if __name__ == "__main__":
    main()
