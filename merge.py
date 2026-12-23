import json
import os
from datetime import datetime, timezone

import scraper

OUTPUT_DIR = os.environ.get("OUTPUT_DIR", "data")
OUTPUT_FILE = os.path.join(OUTPUT_DIR, "d11_data.json")
MEDIA_FILE = os.path.join(OUTPUT_DIR, "media_links.json")
MAXPREPS_MANUAL_FILE = os.path.join(OUTPUT_DIR, "maxpreps_manual.json")


def game_key(date: str, team_a: str, team_b: str) -> str:
    pair = sorted([team_a.strip().lower(), team_b.strip().lower()])
    return f"{date}|{pair[0]}|{pair[1]}"


def load_json_if_exists(path: str, default: dict) -> dict:
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_merged_payload() -> dict:
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    links = scraper.discover_sport_links()
    print(f"[INFO] Discovered {len(links)} sport links from {scraper.INDEX_URL}")

    sports_data = {}
    for s in links:
        try:
            html = scraper.fetch_html(s["url"])
            parsed = scraper.parse_district11_html(html)
            parsed["sourceUrl"] = s["url"]
            sports_data[s["sport"]] = parsed
            print(f"[OK] {s['sport']}: {len(parsed.get('classifications', {}))} classes, "
                  f"{len(parsed.get('recentGames', []))} recent games")
        except Exception as exc:
            print(f"[WARN] {s['sport']} ({s['url']}): {exc}")

    if not sports_data:
        raise RuntimeError(
            "No sports were parsed from GIMP Software; aborting write to protect existing d11_data.json"
        )

    media_links = load_json_if_exists(MEDIA_FILE, {})
    maxpreps_manual = load_json_if_exists(MAXPREPS_MANUAL_FILE, {})

    for sport_name, sport_obj in sports_data.items():
        existing = sport_obj.get("recentGames", [])
        seen = {
            game_key(g.get("date", ""), g.get("teamA", ""), g.get("teamB", ""))
            for g in existing
            if g.get("teamA") and g.get("teamB")
        }

        mp_sport = maxpreps_manual.get(sport_name, {})
        for g in mp_sport.get("games", []):
            if not (g.get("teamA") and g.get("teamB")):
                continue
            k = game_key(g.get("date", ""), g["teamA"], g["teamB"])
            if k not in seen:
                entry = dict(g)
                entry.setdefault("source", "maxpreps_manual")
                existing.append(entry)
                seen.add(k)

        sport_media = media_links.get(sport_name, {})
        for g in existing:
            k = game_key(g.get("date", ""), g.get("teamA", ""), g.get("teamB", ""))
            if k in sport_media:
                g["media"] = sport_media[k]

        sport_obj["recentGames"] = existing
        sport_obj["playerStats"] = mp_sport.get("playerStats", [])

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
    print(f"[DONE] Merged feed written to {OUTPUT_FILE} ({len(payload['sports'])} sports)")


if __name__ == "__main__":
    main()
