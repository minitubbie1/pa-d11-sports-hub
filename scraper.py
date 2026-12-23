import json
import os
from datetime import datetime, timezone

import scraper

OUTPUT_DIR = os.environ.get("OUTPUT_DIR", "data")
OUTPUT_FILE = os.path.join(OUTPUT_DIR, "d11_data.json")
MEDIA_FILE = os.path.join(OUTPUT_DIR, "media_links.json")
MAXPREPS_MANUAL_FILE = os.path.join(OUTPUT_DIR, "maxpreps_manual.json")

FALLBACK_SPORT_LINKS = [
    {"sport": "Field Hockey", "url": "https://powerranking.gimpsoftware.com/Rankings/Field HockeyXIRanking.html"},
    {"sport": "Football", "url": "https://powerranking.gimpsoftware.com/Rankings/FootballXIRanking.html"},
    {"sport": "Golf - Boys", "url": "https://powerranking.gimpsoftware.com/Rankings/Golf - BoysXIRanking.html"},
    {"sport": "Soccer - Boys", "url": "https://powerranking.gimpsoftware.com/Rankings/Soccer - BoysXIRanking.html"},
    {"sport": "Soccer - Girls", "url": "https://powerranking.gimpsoftware.com/Rankings/Soccer - GirlsXIRanking.html"},
    {"sport": "Tennis - Girls", "url": "https://powerranking.gimpsoftware.com/Rankings/Tennis - GirlsXIRanking.html"},
    {"sport": "Volleyball - Girls", "url": "https://powerranking.gimpsoftware.com/Rankings/Volleyball - GirlsXIRanking.html"},
    {"sport": "Wrestling - Boys", "url": "https://powerranking.gimpsoftware.com/Rankings/Wrestling - BoysXIRanking.html"},
    {"sport": "Wrestling - Girls", "url": "https://powerranking.gimpsoftware.com/Rankings/Wrestling - GirlsXIRanking.html"},
    {"sport": "Basketball - Boys", "url": "https://powerranking.gimpsoftware.com/Rankings/Basketball - BoysXIRanking.html"},
    {"sport": "Basketball - Girls", "url": "https://powerranking.gimpsoftware.com/Rankings/Basketball - GirlsXIRanking.html"},
    {"sport": "Baseball", "url": "https://powerranking.gimpsoftware.com/Rankings/BaseballXIRanking.html"},
    {"sport": "Lacrosse - Boys", "url": "https://powerranking.gimpsoftware.com/Rankings/Lacrosse - BoysXIRanking.html"},
    {"sport": "Lacrosse - Girls", "url": "https://powerranking.gimpsoftware.com/Rankings/Lacrosse - GirlsXIRanking.html"},
    {"sport": "Softball", "url": "https://powerranking.gimpsoftware.com/Rankings/SoftballXIRanking.html"},
    {"sport": "Tennis - Boys", "url": "https://powerranking.gimpsoftware.com/Rankings/Tennis - BoysXIRanking.html"},
    {"sport": "Volleyball - Boys", "url": "https://powerranking.gimpsoftware.com/Rankings/Volleyball - BoysXIRanking.html"},
]


def game_key(date: str, team_a: str, team_b: str) -> str:
    pair = sorted([team_a.strip().lower(), team_b.strip().lower()])
    return f"{date}|{pair[0]}|{pair[1]}"


def load_json_if_exists(path: str, default: dict) -> dict:
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else default
    except Exception as exc:
        print(f"[WARN] Failed to parse {path}, using default: {exc}")
        return default


def scrape_sports_from_gimp() -> tuple[str, dict]:
    index_url = getattr(
        scraper,
        "INDEX_URL",
        "https://powerranking.gimpsoftware.com/DistrictXISchedulePage.html",
    )
    has_modular_api = all(
        hasattr(scraper, fn)
        for fn in ("discover_sport_links", "fetch_html", "parse_district11_html")
    )

    if has_modular_api:
        links = scraper.discover_sport_links()
        print(f"[INFO] Discovered {len(links)} sport links from {index_url}")
        if not links:
            links = FALLBACK_SPORT_LINKS
            print(f"[WARN] Falling back to {len(links)} static District 11 sport URLs")

        sports_data = {}
        for s in links:
            try:
                html = scraper.fetch_html(s["url"])
                parsed = scraper.parse_district11_html(html)
                parsed["sourceUrl"] = s["url"]
                sports_data[s["sport"]] = parsed
                print(
                    f"[OK] {s['sport']}: {len(parsed.get('classifications', {}))} classes, "
                    f"{len(parsed.get('recentGames', []))} recent games"
                )
            except Exception as exc:
                print(f"[WARN] {s['sport']} ({s['url']}): {exc}")
        return index_url, sports_data

    print("[INFO] Modular scraper API not found; invoking scraper.main() fallback")
    if hasattr(scraper, "main"):
        scraper.main()
    existing = load_json_if_exists(OUTPUT_FILE, {})
    return existing.get("source", index_url), existing.get("sports", {})


def build_merged_payload() -> dict:
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    index_url, sports_data = scrape_sports_from_gimp()

    if not sports_data:
        raise RuntimeError(
            "No sports were parsed from GIMP Software; aborting write to protect existing d11_data.json"
        )

    media_links = load_json_if_exists(MEDIA_FILE, {})
    maxpreps_manual = load_json_if_exists(MAXPREPS_MANUAL_FILE, {})

    for sport_name, sport_obj in sports_data.items():
        existing = list(sport_obj.get("recentGames", []))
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
        "source": index_url,
        "sources": [index_url],
        "sports": sports_data,
    }


def main() -> None:
    payload = build_merged_payload()
    tmp_file = f"{OUTPUT_FILE}.tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    os.replace(tmp_file, OUTPUT_FILE)
    print(f"[DONE] Merged feed written to {OUTPUT_FILE} ({len(payload['sports'])} sports)")


if __name__ == "__main__":
    main()
