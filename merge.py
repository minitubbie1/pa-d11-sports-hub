import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

OUTPUT_DIR = os.environ.get("OUTPUT_DIR", "data")
OUTPUT_FILE = os.path.join(OUTPUT_DIR, "d11_data.json")
MEDIA_FILE = os.path.join(OUTPUT_DIR, "media_links.json")
MAXPREPS_MANUAL_FILE = os.path.join(OUTPUT_DIR, "maxpreps_manual.json")

INDEX_URL = "https://powerranking.gimpsoftware.com/DistrictXISchedulePage.html"
BASE_URL = "https://powerranking.gimpsoftware.com/"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
}

SPORT_LINKS = [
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


def fetch_html(url: str) -> str:
    safe_url = quote(url, safe=":/?&=%#")
    resp = requests.get(safe_url, headers=HEADERS, timeout=25)
    resp.raise_for_status()
    return resp.text


def clean_school(name: str) -> str:
    name = re.sub(r"\s*\(11\)\s*", "", name)
    name = name.replace("East Stroudsburg - South", "East Stroudsburg South")
    name = name.replace("East Stroudsburg - North", "East Stroudsburg North")
    return " ".join(name.split()).strip()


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


def parse_district11_html(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    text = soup.get_text(" ", strip=True)

    as_of_match = re.search(r"([A-Za-z \-]+ as of \d{4}-\d{2}-\d{2} \d{1,2}:\d{2} [ap]m)", text)
    as_of = as_of_match.group(1).strip() if as_of_match else None

    elig_match = re.search(r"(Must have \d+ contests to be eligible)", text, re.IGNORECASE)
    eligibility = elig_match.group(1).strip() if elig_match else None

    classifications = {}
    recent_games = []
    upcoming_games = []
    leagues = {
        "Eastern Pa Conference": [],
        "Schuylkill League": [],
        "Colonial League": [],
        "Independent": [],
    }

    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if not rows:
            continue
        header_text = " ".join(rows[0].get_text(" ", strip=True).split()).lower()

        # Power rankings table
        if "rating" in header_text and "twp" in header_text:
            prev_heading = table.find_previous(["h1", "h2", "h3", "h4", "b", "strong"])
            heading_txt = prev_heading.get_text(" ", strip=True) if prev_heading else ""
            cls_match = re.search(r"\b([1-6]A)\b", heading_txt)
            cls_key = cls_match.group(1) if cls_match else "Open"
            entries = []
            for tr in rows[1:]:
                tds = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
                if len(tds) < 6:
                    continue
                try:
                    rank = int(re.sub(r"\D", "", tds[0]))
                    school = clean_school(tds[1])
                    w, l, t = int(tds[2]), int(tds[3]), int(tds[4])
                    rating = float(tds[5])
                    twp = float(tds[6]) if len(tds) > 6 and tds[6] else 0.0
                    owp = float(tds[7]) if len(tds) > 7 and tds[7] else 0.0
                    games_left = tds[8] if len(tds) > 8 else ""
                    link_tag = tr.find("a", href=True)
                    schedule_href = link_tag["href"] if link_tag else None
                    entries.append({
                        "rank": rank,
                        "school": school,
                        "w": w,
                        "l": l,
                        "t": t,
                        "rating": rating,
                        "twp": twp,
                        "owp": owp,
                        "gamesScheduledLeft": games_left,
                        "playoffCutoff": False,
                        "scheduleHref": schedule_href,
                    })
                except Exception:
                    continue
            if entries:
                classifications[cls_key] = entries

        # Recent / upcoming games tables
        elif "date" in header_text and ("score" in header_text or "opponent" in header_text):
            for tr in rows[1:]:
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) < 3:
                    continue
                if len(tds) >= 5 and re.match(r"^\d{2}-\d{2}$", tds[0]) and tds[1] in ("W", "L", "T"):
                    recent_games.append({
                        "date": tds[0],
                        "result": tds[1],
                        "teamA": clean_school(tds[2]),
                        "teamB": clean_school(tds[3]),
                        "score": tds[4],
                    })
                elif re.match(r"^\d{2}-\d{2}$", tds[0]):
                    upcoming_games.append({"raw": tds[:4]})

        # League standings tables
        elif "school" in header_text and "w" in header_text and "l" in header_text:
            prev_heading = table.find_previous(["h1", "h2", "h3", "h4", "b", "strong"])
            heading_txt = (prev_heading.get_text(" ", strip=True) if prev_heading else "").lower()
            league_name = None
            if "eastern pa" in heading_txt or "epc" in heading_txt:
                league_name = "Eastern Pa Conference"
            elif "schuylkill" in heading_txt:
                league_name = "Schuylkill League"
            elif "colonial" in heading_txt:
                league_name = "Colonial League"
            elif "independent" in heading_txt:
                league_name = "Independent"

            if league_name:
                for tr in rows[1:]:
                    tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                    if len(tds) < 3:
                        continue
                    try:
                        leagues[league_name].append({
                            "school": clean_school(tds[0]),
                            "w": int(tds[1]),
                            "l": int(tds[2]),
                            "t": int(tds[3]) if len(tds) > 3 and tds[3].isdigit() else 0,
                        })
                    except Exception:
                        continue

    return {
        "asOf": as_of,
        "eligibility": eligibility,
        "classifications": classifications,
        "recentGames": recent_games,
        "upcomingGames": upcoming_games,
        "leagues": leagues,
    }


def build_merged_payload() -> dict:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    sports_data = {}

    for s in SPORT_LINKS:
        try:
            html = fetch_html(s["url"])
            parsed = parse_district11_html(html)
            parsed["sourceUrl"] = s["url"]
            sports_data[s["sport"]] = parsed
            print(
                f"[OK] {s['sport']}: {len(parsed['classifications'])} classes, "
                f"{len(parsed['recentGames'])} recent games"
            )
        except Exception as exc:
            print(f"[WARN] {s['sport']} ({s['url']}): {exc}")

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
        "source": INDEX_URL,
        "sources": [INDEX_URL],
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
