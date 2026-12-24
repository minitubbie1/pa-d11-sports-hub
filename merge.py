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
HOME_TEAMS_FILE = os.path.join(OUTPUT_DIR, "home_teams.json")

INDEX_URL = "https://powerranking.gimpsoftware.com/DistrictXISchedulePage.html"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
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


def make_soup(html: str) -> BeautifulSoup:
    for parser in ("lxml", "html.parser"):
        try:
            return BeautifulSoup(html, parser)
        except Exception:
            continue
    return BeautifulSoup(html, "html.parser")


def fetch_html(url: str, session: requests.Session | None = None) -> str:
    safe_url = quote(url, safe=":/?&=%#")
    client = session or requests
    resp = client.get(safe_url, headers=HEADERS, timeout=25)
    if resp.status_code >= 400:
        raise RuntimeError(f"HTTP {resp.status_code} for {safe_url}")
    return resp.text


def clean_text(val: str) -> str:
    return " ".join(val.replace("\xa0", " ").split()).strip()


def clean_school(name: str) -> str:
    name = clean_text(name)
    name = re.sub(r"\s*\(11\)\s*", "", name)
    name = name.replace("East Stroudsburg - South", "East Stroudsburg South")
    name = name.replace("East Stroudsburg - North", "East Stroudsburg North")
    return " ".join(name.split()).strip()


def game_key(date: str, team_a: str, team_b: str) -> str:
    pair = sorted([clean_school(team_a).lower(), clean_school(team_b).lower()])
    return f"{clean_text(date)}|{pair[0]}|{pair[1]}"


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


def find_context_label(table) -> str:
    parts = []
    cur = table
    for _ in range(8):
        prev = cur.find_previous(["h1", "h2", "h3", "h4", "p", "div", "b", "strong"])
        if not prev:
            break
        txt = clean_text(prev.get_text(" ", strip=True))
        if txt and len(txt) < 120:
            parts.append(txt)
        cur = prev
    return " | ".join(parts)


def parse_record(cells: list[str]) -> tuple[int, int, int] | None:
    joined = " ".join(cells)
    m = re.search(r"\b(\d+)\s*[-–]\s*(\d+)(?:\s*[-–]\s*(\d+))?\b", joined)
    if m:
        return int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    nums = [int(c) for c in cells if re.fullmatch(r"\d+", c)]
    if len(nums) >= 3:
        return nums[0], nums[1], nums[2]
    if len(nums) == 2:
        return nums[0], nums[1], 0
    return None


def is_leaf_table(table) -> bool:
    return table.find("table") is None


def parse_district11_html(html: str, sport_name: str = "") -> dict:
    soup = make_soup(html)
    full_text = clean_text(soup.get_text(" ", strip=True))

    as_of_match = re.search(
        r"([A-Za-z \-]+ as of \d{4}-\d{2}-\d{2} \d{1,2}:\d{2} [ap]m)",
        full_text,
        re.IGNORECASE,
    )
    as_of = as_of_match.group(1).strip() if as_of_match else None

    elig_match = re.search(r"(Must have \d+ contests to be eligible)", full_text, re.IGNORECASE)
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
    seen_recent = set()
    seen_upcoming = set()

    all_tables = soup.find_all("table")

    for table in all_tables:
        if not is_leaf_table(table):
            continue

        rows = table.find_all("tr")
        if len(rows) < 2:
            continue

        first_row_txt = clean_text(rows[0].get_text(" ", strip=True)).lower()
        table_text = clean_text(table.get_text(" ", strip=True)).lower()
        ctx = find_context_label(table).lower()
        header_ctx = (first_row_txt + " " + ctx).lower()

        has_ranking_headers = (
            ("rating" in table_text or "rating" in header_ctx)
            and ("twp" in table_text or "owp" in table_text or "twp" in header_ctx or "owp" in header_ctx)
        )
        if has_ranking_headers:
            cls_match = re.search(r"\b([1-6]A)\b", (first_row_txt + " " + ctx).upper())
            cls_key = cls_match.group(1) if cls_match else "Open"
            entries = []
            for tr in rows:
                tds = [clean_text(td.get_text(" ", strip=True)) for td in tr.find_all(["td", "th"])]
                if len(tds) < 6 or not re.fullmatch(r"\d{1,2}", tds[0]):
                    continue
                rank = int(tds[0])
                school = clean_school(tds[1])
                if not school or school.lower() in ("school", "team", "1a", "2a", "3a", "4a", "5a", "6a"):
                    continue

                floats = [
                    float(cell)
                    for cell in tds[2:]
                    if re.fullmatch(r"(?:0|1)\.\d+", cell) and 0.0 <= float(cell) <= 1.0
                ]
                rec = parse_record(tds[2:6]) or (0, 0, 0)
                games_left = next((c for c in tds[2:] if re.search(r"\d+\(\d+\)", c)), "")
                link_tag = tr.find("a", href=True)

                entries.append({
                    "rank": rank,
                    "school": school,
                    "w": rec[0],
                    "l": rec[1],
                    "t": rec[2],
                    "rating": floats[0] if len(floats) > 0 else 0.0,
                    "twp": floats[1] if len(floats) > 1 else 0.0,
                    "owp": floats[2] if len(floats) > 2 else 0.0,
                    "gamesScheduledLeft": games_left,
                    "playoffCutoff": False,
                    "scheduleHref": link_tag["href"] if link_tag else None,
                })
            if entries:
                classifications[cls_key] = entries
            continue

        game_rows_found = 0
        for tr in rows:
            tds = [clean_text(td.get_text(" ", strip=True)) for td in tr.find_all("td")]
            if len(tds) < 3 or not re.fullmatch(r"\d{2}-\d{2}", tds[0]):
                continue
            if len(tds) >= 5 and tds[1].upper() in ("W", "L", "T"):
                key = (tds[0], tds[1].upper(), clean_school(tds[2]), clean_school(tds[3]), tds[4])
                if key not in seen_recent:
                    seen_recent.add(key)
                    recent_games.append({
                        "date": tds[0],
                        "result": tds[1].upper(),
                        "teamA": clean_school(tds[2]),
                        "teamB": clean_school(tds[3]),
                        "score": tds[4],
                    })
                game_rows_found += 1
            else:
                ukey = tuple(tds[:4])
                if ukey not in seen_upcoming:
                    seen_upcoming.add(ukey)
                    upcoming_games.append({"raw": tds[:4]})
                game_rows_found += 1
        if game_rows_found:
            continue

        league_name = None
        if "eastern pa" in header_ctx or "epc" in header_ctx:
            league_name = "Eastern Pa Conference"
        elif "schuylkill" in header_ctx:
            league_name = "Schuylkill League"
        elif "colonial" in header_ctx:
            league_name = "Colonial League"
        elif "independent" in header_ctx:
            league_name = "Independent"

        if league_name:
            seen_league = set()
            for tr in rows:
                tds = [clean_text(td.get_text(" ", strip=True)) for td in tr.find_all("td")]
                if len(tds) < 2:
                    continue
                school = clean_school(tds[0])
                if not school or school.lower() in ("school", "team", league_name.lower()):
                    continue
                rec = parse_record(tds[1:])
                if rec and school not in seen_league:
                    seen_league.add(school)
                    leagues[league_name].append({
                        "school": school,
                        "w": rec[0],
                        "l": rec[1],
                        "t": rec[2],
                    })

    parsed_rows = (
        sum(len(v) for v in classifications.values())
        + len(recent_games)
        + sum(len(v) for v in leagues.values())
    )
    if parsed_rows == 0:
        print(
            f"[DIAG] {sport_name}: tables={len(all_tables)}, text_len={len(full_text)}, "
            f"preview={full_text[:300]!r}"
        )

    return {
        "asOf": as_of,
        "eligibility": eligibility,
        "classifications": classifications,
        "recentGames": recent_games,
        "upcomingGames": upcoming_games,
        "leagues": leagues,
    }


def apply_home_away_map(game: dict, sport_home_map: dict) -> dict:
    g = dict(game)
    if g.get("awayTeam") and g.get("homeTeam"):
        return g
    a = clean_school(g.get("teamA", "")).lower()
    b = clean_school(g.get("teamB", "")).lower()
    date = clean_text(g.get("date", ""))
    for item in sport_home_map.get("games", []):
        if clean_text(item.get("date", "")) != date:
            continue
        away_raw = item.get("away", "")
        home_raw = item.get("home", "")
        pair = {clean_school(away_raw).lower(), clean_school(home_raw).lower()}
        if {a, b} == pair and len(pair) == 2:
            g["awayTeam"] = clean_school(away_raw)
            g["homeTeam"] = clean_school(home_raw)
            if item.get("winner"):
                g["winner"] = item["winner"]
            return g
    return g


def orient_away_home(game: dict) -> dict:
    g = dict(game)
    if g.get("awayTeam") and g.get("homeTeam"):
        g["teamA"] = clean_school(g["awayTeam"])
        g["teamB"] = clean_school(g["homeTeam"])
        return g
    if g.get("homeFirst") or g.get("swapSides"):
        g["teamA"], g["teamB"] = clean_school(g.get("teamB", "")), clean_school(g.get("teamA", ""))
        if g.get("result") in ("W", "L"):
            g["result"] = "L" if g["result"] == "W" else "W"
        m = re.match(r"^\s*(\d+)\s*[-–]\s*(\d+)\s*$", str(g.get("score", "")))
        if m:
            g["score"] = f"{m.group(2)}-{m.group(1)}"
        if isinstance(g.get("periods"), list):
            g["periods"] = [
                [p[1], p[0]] if isinstance(p, list) and len(p) >= 2 else p
                for p in g["periods"]
            ]
    return g


def merge_manual_game(existing_game: dict, manual_game: dict) -> dict:
    merged = dict(existing_game)
    for field in (
        "teamA", "teamB", "awayTeam", "homeTeam", "homeFirst",
        "swapSides", "score", "result", "winner", "periods", "boxScoreUrl",
    ):
        if manual_game.get(field) not in (None, ""):
            merged[field] = manual_game[field]
    if manual_game.get("media"):
        merged_media = dict(merged.get("media") or {})
        merged_media.update(manual_game["media"])
        merged["media"] = merged_media
    merged["source"] = manual_game.get("source", "maxpreps_manual")
    return merged


def build_merged_payload() -> dict:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    existing_feed = load_json_if_exists(OUTPUT_FILE, {})
    existing_sports = existing_feed.get("sports") if isinstance(existing_feed.get("sports"), dict) else {}

    sports_data = {}
    media_links = load_json_if_exists(MEDIA_FILE, {})
    maxpreps_manual = load_json_if_exists(MAXPREPS_MANUAL_FILE, {})
    home_teams = load_json_if_exists(HOME_TEAMS_FILE, {})

    with requests.Session() as session:
        for s in SPORT_LINKS:
            sport_name = s["sport"]
            try:
                html = fetch_html(s["url"], session=session)
                parsed = parse_district11_html(html, sport_name=sport_name)
                parsed["sourceUrl"] = s["url"]
                row_count = (
                    sum(len(v) for v in parsed["classifications"].values())
                    + len(parsed["recentGames"])
                    + sum(len(v) for v in parsed["leagues"].values())
                )
                if row_count == 0 and sport_name in existing_sports:
                    print(f"[WARN] {sport_name}: 0 rows parsed; keeping previous snapshot")
                    parsed = dict(existing_sports[sport_name])
                    parsed["sourceUrl"] = s["url"]
                sports_data[sport_name] = parsed
                print(
                    f"[OK] {sport_name}: {len(parsed.get('classifications', {}))} classes, "
                    f"{len(parsed.get('recentGames', []))} recent games, "
                    f"{sum(len(v) for v in parsed.get('leagues', {}).values())} league rows"
                )
            except Exception as exc:
                if sport_name in existing_sports:
                    print(f"[WARN] {sport_name} ({s['url']}): {exc}; keeping previous snapshot")
                    sports_data[sport_name] = existing_sports[sport_name]
                else:
                    print(f"[WARN] {sport_name} ({s['url']}): {exc}")

    if not sports_data:
        raise RuntimeError("No sports were parsed or recovered; aborting write")

    total_rows = sum(
        sum(len(v) for v in s.get("classifications", {}).values())
        + len(s.get("recentGames", []))
        + sum(len(v) for v in s.get("leagues", {}).values())
        for s in sports_data.values()
    )
    if total_rows == 0:
        raise RuntimeError("Parsed 0 rows across all sports; aborting write")

    for sport_name, sport_obj in sports_data.items():
        existing = list(sport_obj.get("recentGames", []))
        index_by_key = {
            game_key(g.get("date", ""), g.get("teamA", ""), g.get("teamB", "")): idx
            for idx, g in enumerate(existing)
            if g.get("teamA") and g.get("teamB")
        }

        mp_sport = maxpreps_manual.get(sport_name, {})
        for g in mp_sport.get("games", []):
            if not (g.get("date") and g.get("teamA") and g.get("teamB")):
                continue
            k = game_key(g["date"], g["teamA"], g["teamB"])
            if k in index_by_key:
                idx = index_by_key[k]
                existing[idx] = merge_manual_game(existing[idx], g)
            else:
                entry = dict(g)
                entry.setdefault("source", "maxpreps_manual")
                index_by_key[k] = len(existing)
                existing.append(entry)

        sport_home_map = home_teams.get(sport_name, {})
        existing = [orient_away_home(apply_home_away_map(g, sport_home_map)) for g in existing]

        sport_media = media_links.get(sport_name, {})
        for g in existing:
            k = game_key(g.get("date", ""), g.get("teamA", ""), g.get("teamB", ""))
            if k in sport_media:
                merged_media = dict(g.get("media") or {})
                merged_media.update(sport_media[k])
                g["media"] = merged_media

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
