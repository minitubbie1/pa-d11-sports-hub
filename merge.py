import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import quote, urldefrag

import requests
from bs4 import BeautifulSoup

try:
    from d11sports_feed import fetch_d11sports_finals
except Exception as exc:
    fetch_d11sports_finals = None
    print(f"[WARN] d11sports_feed unavailable: {exc}")

OUTPUT_DIR = os.environ.get("OUTPUT_DIR", "data")
OUTPUT_FILE = os.path.join(OUTPUT_DIR, "d11_data.json")
MEDIA_FILE = os.path.join(OUTPUT_DIR, "media_links.json")
HOME_TEAMS_FILE = os.path.join(OUTPUT_DIR, "home_teams.json")
UPCOMING_MANUAL_FILE = os.path.join(OUTPUT_DIR, "upcoming_manual.json")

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

D11SPORTS_SPORT_MAP = {
    "basketball (b)": "Basketball - Boys",
    "basketball (g)": "Basketball - Girls",
    "wrestling (b)": "Wrestling - Boys",
    "wrestling (g)": "Wrestling - Girls",
    "football": "Football",
    "field hockey": "Field Hockey",
    "soccer (b)": "Soccer - Boys",
    "soccer (g)": "Soccer - Girls",
    "volleyball (b)": "Volleyball - Boys",
    "volleyball (g)": "Volleyball - Girls",
    "baseball": "Baseball",
    "softball": "Softball",
    "lacrosse (b)": "Lacrosse - Boys",
    "lacrosse (g)": "Lacrosse - Girls",
    "golf (b)": "Golf - Boys",
    "tennis (b)": "Tennis - Boys",
    "tennis (g)": "Tennis - Girls",
}

SCHOOL_ALIASES = {
    "central catholic": "Allentown Central Catholic",
    "salisbury": "Salisbury Township",
    "notre dame gp": "Notre Dame of Green Pond",
    "lehigh valley academy": "Lehigh Valley Academy Regional Charter School",
    "lincoln leadership academy": "Lincoln Leadership Academy Charter School",
    "quakertown": "Quakertown Community",
    "warren hills": "Warren Hills (NJ)",
}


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
    name = re.sub(r"^(?:OT|2OT|3OT)\s+", "", name, flags=re.IGNORECASE)
    name = re.sub(r"^.*?\s+\d{2,3}\s+(?=[A-Z])", "", name)
    name = re.sub(r"\s*\(11\)\s*", "", name)
    name = re.sub(r"\s+Area(?:\s+School\s+District)?$", "", name, flags=re.IGNORECASE)
    name = name.replace("East Stroudsburg - South", "East Stroudsburg South")
    name = name.replace("East Stroudsburg - North", "East Stroudsburg North")
    name = " ".join(name.split()).strip()
    return SCHOOL_ALIASES.get(name.lower(), name)


def clean_media_url(url: str | None) -> str:
    if not isinstance(url, str):
        return ""
    cleaned, _ = urldefrag(url.strip())
    if not re.match(r"^https?://", cleaned, flags=re.IGNORECASE):
        return ""
    if re.search(r"d11sports\.com", cleaned, flags=re.IGNORECASE):
        return ""
    return cleaned


def game_key(date: str, team_a: str, team_b: str) -> str:
    pair = sorted([clean_school(team_a).lower(), clean_school(team_b).lower()])
    return f"{clean_text(date)}|{pair[0]}|{pair[1]}"


def pair_score_key(team_a: str, team_b: str, score: str) -> str:
    pair = sorted([clean_school(team_a).lower(), clean_school(team_b).lower()])
    norm_score = re.sub(r"\s+", "", clean_text(score))
    return f"{pair[0]}|{pair[1]}|{norm_score}"


def is_corrupt_game_row(game: dict) -> bool:
    team_a = clean_school(str(game.get("teamA", "")))
    team_b = clean_school(str(game.get("teamB", "")))
    score = clean_text(str(game.get("score", "")))
    if not team_a or not team_b or not score:
        return True
    if team_a.lower() == team_b.lower():
        return True
    if len(team_a) > 65 or len(team_b) > 65:
        return True
    if re.search(r"\bd\.\s", team_a, re.IGNORECASE) or re.search(r"\bd\.\s", team_b, re.IGNORECASE):
        return True
    if re.search(r"\d+\s*[-–]\s*\d+", team_a) or re.search(r"\d+\s*[-–]\s*\d+", team_b):
        return True
    return False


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


def parse_upcoming_row(tds: list[str]) -> dict:
    date = clean_text(tds[0])
    rest = [clean_text(c) for c in tds[1:] if clean_text(c)]
    venue = ""
    time_str = ""
    teams = []

    for cell in rest:
        if re.search(r"\b\d{1,2}:\d{2}\s*(?:am|pm)\b", cell, re.IGNORECASE):
            time_str = cell
        elif cell.upper() in ("H", "A", "N", "HOME", "AWAY", "NEUTRAL"):
            venue = cell.upper()
        else:
            teams.append(clean_school(cell))

    team_a = teams[0] if len(teams) > 0 else ""
    team_b = teams[1] if len(teams) > 1 else ""
    if not venue and "@" in " ".join(rest):
        venue = "@"

    return {
        "date": date,
        "teamA": team_a,
        "teamB": team_b,
        "venue": venue,
        "time": time_str,
        "raw": tds[:4],
    }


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
                team_a = clean_school(tds[2])
                team_b = clean_school(tds[3])
                res = tds[1].upper()
                key = (tds[0], res, team_a, team_b, tds[4])
                if key not in seen_recent:
                    seen_recent.add(key)
                    recent_games.append({
                        "date": tds[0],
                        "result": res,
                        "teamA": team_a,
                        "teamB": team_b,
                        "score": tds[4],
                    })
                game_rows_found += 1
            else:
                parsed_up = parse_upcoming_row(tds)
                ukey = (
                    parsed_up["date"],
                    parsed_up["teamA"].lower(),
                    parsed_up["teamB"].lower(),
                    parsed_up["time"].lower(),
                )
                if ukey not in seen_upcoming:
                    seen_upcoming.add(ukey)
                    upcoming_games.append(parsed_up)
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
        + len(upcoming_games)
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
        new_a = clean_school(g["awayTeam"])
        new_b = clean_school(g["homeTeam"])
        if new_a != clean_school(g.get("teamA", "")) and g.get("result") in ("W", "L"):
            g["result"] = "L" if g["result"] == "W" else "W"
        g["teamA"] = new_a
        g["teamB"] = new_b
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


def normalize_media_map(sport_media: dict) -> dict:
    normalized = {}
    for raw_key, links in (sport_media or {}).items():
        if not isinstance(links, dict):
            continue
        parts = str(raw_key).split("|")
        if len(parts) == 3:
            k = game_key(parts[0], parts[1], parts[2])
        else:
            k = str(raw_key).strip().lower()
        cleaned = {}
        for field in ("recapUrl", "galleryUrl"):
            val = clean_media_url(links.get(field))
            if val:
                cleaned[field] = val
        if cleaned:
            normalized[k] = cleaned
    return normalized


def merge_upcoming_games(feed_upcoming: list, manual_upcoming: list) -> list:
    merged = []
    seen = {}
    for item in (feed_upcoming or []):
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        entry["teamA"] = clean_school(entry.get("teamA", ""))
        entry["teamB"] = clean_school(entry.get("teamB", ""))
        entry["date"] = clean_text(entry.get("date", ""))
        entry["time"] = clean_text(entry.get("time", ""))
        entry["venue"] = clean_text(entry.get("venue", ""))
        k = (
            game_key(entry["date"], entry["teamA"], entry["teamB"])
            if (entry["teamA"] and entry["teamB"])
            else f"{entry['date']}|{entry['time']}"
        )
        if k not in seen:
            seen[k] = len(merged)
            merged.append(entry)

    for item in (manual_upcoming or []):
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        entry["teamA"] = clean_school(entry.get("teamA", entry.get("awayTeam", "")))
        entry["teamB"] = clean_school(entry.get("teamB", entry.get("homeTeam", "")))
        entry["date"] = clean_text(entry.get("date", ""))
        entry["time"] = clean_text(entry.get("time", ""))
        entry["venue"] = clean_text(entry.get("venue", ""))
        entry.setdefault("source", "manual")
        k = (
            game_key(entry["date"], entry["teamA"], entry["teamB"])
            if (entry["teamA"] and entry["teamB"])
            else f"{entry['date']}|{entry['time']}"
        )
        if k in seen:
            idx = seen[k]
            existing_entry = dict(merged[idx])
            existing_entry.update({val_k: val_v for val_k, val_v in entry.items() if val_v not in (None, "")})
            merged[idx] = existing_entry
        else:
            seen[k] = len(merged)
            merged.append(entry)
    return merged


def normalize_d11sports_date(date_label: str) -> str:
    txt = clean_text(date_label)
    m = re.fullmatch(r"(\d{2}-\d{2})", txt)
    if m:
        return m.group(1)
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(txt, fmt).strftime("%m-%d")
        except ValueError:
            continue
    return txt


def apply_d11sports_enrichment(sports_data: dict, limit_posts: int = 5) -> None:
    if not fetch_d11sports_finals:
        return
    try:
        items = fetch_d11sports_finals(limit_posts=limit_posts)
    except Exception as exc:
        print(f"[WARN] D11Sports enrichment skipped: {exc}")
        return

    by_sport = {}
    for item in items:
        raw_sport = clean_text(item.get("sport", "")).lower()
        sport_name = D11SPORTS_SPORT_MAP.get(raw_sport, item.get("sport", ""))
        if sport_name in sports_data:
            by_sport.setdefault(sport_name, []).append(item)

    for sport_name, d11_games in by_sport.items():
        recent = sports_data[sport_name].setdefault("recentGames", [])
        date_keys = {
            game_key(g.get("date", ""), g.get("teamA", ""), g.get("teamB", ""))
            for g in recent
            if g.get("teamA") and g.get("teamB")
        }
        pair_score_keys = {
            pair_score_key(g.get("teamA", ""), g.get("teamB", ""), g.get("score", ""))
            for g in recent
            if g.get("teamA") and g.get("teamB") and g.get("score")
        }
        added = 0
        for item in d11_games:
            mmdd = normalize_d11sports_date(item.get("date", ""))
            team_a = clean_school(item.get("teamA", ""))
            team_b = clean_school(item.get("teamB", ""))
            score = clean_text(item.get("score", ""))
            candidate = {
                "date": mmdd,
                "result": item.get("result", "W"),
                "teamA": team_a,
                "teamB": team_b,
                "score": score,
            }
            if is_corrupt_game_row(candidate):
                continue

            dk = game_key(mmdd, team_a, team_b)
            psk = pair_score_key(team_a, team_b, score)
            if dk not in date_keys and psk not in pair_score_keys:
                date_keys.add(dk)
                pair_score_keys.add(psk)
                recent.append(candidate)
                added += 1
        print(f"[D11SPORTS] {sport_name}: added {added} missing finals (no external links attached)")


def build_merged_payload() -> dict:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    existing_feed = load_json_if_exists(OUTPUT_FILE, {})
    existing_sports = existing_feed.get("sports") if isinstance(existing_feed.get("sports"), dict) else {}

    sports_data = {}
    media_links = load_json_if_exists(MEDIA_FILE, {})
    home_teams = load_json_if_exists(HOME_TEAMS_FILE, {})
    upcoming_manual = load_json_if_exists(UPCOMING_MANUAL_FILE, {})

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
                    + len(parsed["upcomingGames"])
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
                    f"{len(parsed.get('upcomingGames', []))} upcoming games, "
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
        + len(s.get("upcomingGames", []))
        + sum(len(v) for v in s.get("leagues", {}).values())
        for s in sports_data.values()
    )
    if total_rows == 0:
        raise RuntimeError("Parsed 0 rows across all sports; aborting write")

    for sport_name, sport_obj in sports_data.items():
        existing = list(sport_obj.get("recentGames", []))
        sport_home_map = home_teams.get(sport_name, {})
        existing = [orient_away_home(apply_home_away_map(g, sport_home_map)) for g in existing]
        existing = [g for g in existing if not is_corrupt_game_row(g)]

        sport_media = normalize_media_map(media_links.get(sport_name, {}))
        for g in existing:
            g["teamA"] = clean_school(g.get("teamA", ""))
            g["teamB"] = clean_school(g.get("teamB", ""))
            k = game_key(g.get("date", ""), g.get("teamA", ""), g.get("teamB", ""))
            if k in sport_media:
                g["media"] = dict(sport_media[k])
            else:
                g.pop("media", None)

        sport_obj["recentGames"] = existing
        sport_obj["upcomingGames"] = merge_upcoming_games(
            sport_obj.get("upcomingGames", []),
            upcoming_manual.get(sport_name, {}).get("games", []),
        )

    apply_d11sports_enrichment(sports_data, limit_posts=5)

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
    os
