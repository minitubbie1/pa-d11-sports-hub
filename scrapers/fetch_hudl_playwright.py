#!/usr/bin/env python3
"""Browser-assisted Hudl Fan fetcher for Emmaus High School (org 15851)."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
DEFAULT_OUTPUT = DATA_DIR / "hudl_emmaus.json"

DEFAULT_TEAMS: dict[str, dict[str, str]] = {
    "Basketball - Boys": {
        "teamId": "109322",
        "url": "https://fan.hudl.com/usa/pa/emmaus/organization/15851/emmaus-high-school/team/109322/boys-varsity-basketball",
    }
}

DATE_LINE_RE = re.compile(
    r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})(?:,\s*(\d{4}))?(?:,\s*\d{1,2}:\d{2}(?:am|pm))?$",
    re.I,
)
RESULT_LINE_RE = re.compile(r"^([WL])\s*(\d+)\s*$", re.I)
SCORE_TAIL_RE = re.compile(r"^-\s*(\d+)\s*$")
INLINE_SCORE_RE = re.compile(r"^([WL])\s*(\d+)\s*[-–]\s*(\d+)\s*$", re.I)

MONTHS = {
    "jan": "01", "feb": "02", "mar": "03", "apr": "04",
    "may": "05", "jun": "06", "jul": "07", "aug": "08",
    "sep": "09", "oct": "10", "nov": "11", "dec": "12",
}


def load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def clean_team_label(name: str) -> str:
    s = re.sub(r"\s+(?:Mens|Men's|Boys|Boys'|Girls|Girls')\s+Varsity\s+.*$", "", name, flags=re.I)
    s = re.sub(r"\s+High\s+School(?:\s+South|\s+North)?$", lambda m: m.group(0).replace(" High School", ""), s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()


def split_matchup(line: str) -> tuple[str, str]:
    parts = re.split(r"\s+(?:vs\.?|@|at)\s+", line, maxsplit=1, flags=re.I)
    if len(parts) != 2:
        return "", ""
    return clean_team_label(parts[0]), clean_team_label(parts[1])


def parse_body_games(body_text: str, org_id: str) -> list[dict[str, Any]]:
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in body_text.splitlines() if ln.strip()]
    games: list[dict[str, Any]] = []
    seen: set[str] = set()

    i = 0
    while i < len(lines):
        dm = DATE_LINE_RE.match(lines[i])
        if not dm:
            i += 1
            continue

        mmdd = f"{MONTHS[dm.group(1).lower()]}-{int(dm.group(2)):02d}"
        season_year = dm.group(3) or "2026"

        result = ""
        score = ""
        matchup = ""
        j = i + 1
        while j < min(i + 6, len(lines)):
            cur = lines[j]
            if DATE_LINE_RE.match(cur):
                break
            im = INLINE_SCORE_RE.match(cur)
            if im:
                result = im.group(1).upper()
                score = f"{im.group(2)}-{im.group(3)}"
                j += 1
                continue
            rm = RESULT_LINE_RE.match(cur)
            if rm and j + 1 < len(lines) and SCORE_TAIL_RE.match(lines[j + 1]):
                result = rm.group(1).upper()
                score = f"{rm.group(2)}-{SCORE_TAIL_RE.match(lines[j + 1]).group(1)}"
                j += 2
                continue
            if re.search(r"\s+(?:vs\.?|@|at)\s+", cur, flags=re.I) and not matchup:
                matchup = cur
            j += 1

        team_a, team_b = split_matchup(matchup)
        if score and team_a and team_b:
            key = f"{mmdd}|{team_a.lower()}|{team_b.lower()}|{score}"
            if key not in seen:
                seen.add(key)
                games.append({
                    "date": mmdd,
                    "season": season_year,
                    "teamA": team_a,
                    "teamB": team_b,
                    "score": score,
                    "status": "FINAL",
                    "result": result,
                    "venue": "VS",
                    "source": "hudl",
                    "orgId": org_id,
                })
        i = max(i + 1, j)

    return games


MONTH_NUM = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

DOW_TOKENS = {"mon", "tue", "tues", "wed", "thu", "thur", "thurs", "fri", "sat", "sun", "today", "tomorrow"}

EXACT_TEAM_ALIASES = {
    "allen": "William Allen",
    "william allen": "William Allen",
    "allentown central": "Allentown Central Catholic",
    "allentown central catholic": "Allentown Central Catholic",
    "central catholic": "Allentown Central Catholic",
    "east stroudsburg": "East Stroudsburg South",
    "east stroudsburg south": "East Stroudsburg South",
    "east stroudsburg north": "East Stroudsburg North",
    "wilkes-barre": "Wilkes-Barre Area",
    "wilkes barre": "Wilkes-Barre Area",
    "wilkes-barre area": "Wilkes-Barre Area",
    "louis e. dieruff": "Dieruff",
    "dieruff": "Dieruff",
    "pocono mountain": "Pocono Mountain East",
}

MASCOT_PATTERNS = [
    r"\s+Vikings/Vikettes$",
    r"\s+The\s+Wolfpack$",
    r"\s+Konkrete\s+Kids$",
    r"\s+Red\s+Rovers$",
    r"\s+Blue\s+Eagles$",
    r"\s+Golden\s+Hawks$",
    r"\s+Green\s+Hornets$",
    r"\s+Fighting\s+Irish$",
    r"\s+Little\s+Lions$",
    r"\s+Mountain\s+Lions$",
    r"\s+Crimson\s+Tide$",
    r"\s+Rough\s+Riders$",
    r"\s+Black\s+Knights$",
    r"\s+Silver\s+Knights$",
    r"\s+zephyrs$",
    r"\s+(?:Trojans|Royals|Wolfpack|Bears|Canaries|Cavaliers|Blazers|Huskies|Panthers|Patriots|Bears|Eagles|Hawks|Falcons|Hornets|Tigers|Lions|Bulldogs|Wildcats|Warriors|Indians|Raiders|Crusaders|Spartans|Titans|Knights|Cougars|Mountaineers|Cardinals|Hurricanes|Zephyrs|Rovers|astres|Colonials|Ghosts|Pioneers|Rams|Bucks|Vikings|Vikettes|Saints|Devils|Dragons|Comets|Bullets|Terriers|Owls|hornets)$",
]

def clean_hudl_opponent(raw: str) -> str:
    s = re.sub(r"\s+", " ", (raw or "").strip())
    if not s:
        return ""
    for pat in MASCOT_PATTERNS:
        s = re.sub(pat, "", s, flags=re.I).strip()
    s = re.sub(r"\s+(?:Area\s+)?(?:Senior\s+)?High(?:\s+School)?\b", "", s, flags=re.I).strip()
    for pat in MASCOT_PATTERNS:
        s = re.sub(pat, "", s, flags=re.I).strip()
    low = s.lower()
    if low in EXACT_TEAM_ALIASES:
        return EXACT_TEAM_ALIASES[low]
    return s

def is_non_game_opponent(raw: str) -> bool:
    low = (raw or "").lower()
    return any(tok in low for tok in ("film", "scrimmage", "practice", "workout", "open gym", "test", "jh ", "jv ", "jh/", "jv/", "freshman", "middle school", "middle scool"))

def active_season_bounds() -> tuple[dt.date, dt.date, dt.date]:
    try:
        from zoneinfo import ZoneInfo
        today = dt.datetime.now(ZoneInfo("America/New_York")).date()
    except Exception:
        today = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)).date()
    m = today.month
    if m in (11, 12):
        return dt.date(today.year, 11, 1), dt.date(today.year + 1, 3, 31), today
    if m in (1, 2):
        return dt.date(today.year - 1, 11, 1), dt.date(today.year, 3, 31), today
    if m in (3, 4, 5, 6):
        return dt.date(today.year, 3, 1), dt.date(today.year, 6, 30), today
    return dt.date(today.year, 8, 1), dt.date(today.year, 11, 30), today

def parse_schedule_lines(lines: list[str], org_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    win_start, win_end, today = active_season_bounds()
    hdr_re = re.compile(r"^(January|February|March|April|May|June|July|August|September|October|November|December),\s*(20\d{2})$", re.I)
    time_re = re.compile(r"^(\d{1,2}:\d{2}\s*(?:AM|PM)|TBD|TBA)$", re.I)
    score_re = re.compile(r"^(\d+)\s*[-?]\s*(\d+)$")

    cur_year = today.year
    recent_by_key: dict[str, dict[str, Any]] = {}
    upcoming_by_key: dict[str, dict[str, Any]] = {}

    start_idx = next((idx for idx, x in enumerate(lines) if x == "Month"), 0)
    i = start_idx
    n = len(lines)

    while i < n:
        tok = lines[i].strip()
        if tok in ("Context Team", "Privacy Policy", "Game Highlights"):
            break
        hm = hdr_re.match(tok)
        if hm:
            cur_year = int(hm.group(2))
            i += 1
            continue

        if (
            tok.lower().rstrip(".") in DOW_TOKENS
            and i + 4 < n
            and re.match(r"^\d{1,2}$", lines[i + 1])
            and lines[i + 2].lower().rstrip(".") in MONTH_NUM
            and lines[i + 3].upper() in ("VS", "AT")
        ):
            day_num = int(lines[i + 1])
            mon_num = MONTH_NUM[lines[i + 2].lower().rstrip(".")]
            venue = lines[i + 3].upper()
            raw_opp = lines[i + 4].strip()

            yr = cur_year
            try:
                gdate = dt.date(yr, mon_num, day_num)
            except ValueError:
                i += 1
                continue
            if not (win_start <= gdate <= win_end):
                for cand_yr in (win_start.year, win_end.year):
                    try:
                        cand = dt.date(cand_yr, mon_num, day_num)
                        if win_start <= cand <= win_end:
                            gdate = cand
                            break
                    except ValueError:
                        pass
            if not (win_start <= gdate <= win_end):
                i += 5
                continue

            j = i + 5
            wl = ""
            raw_score = ""
            game_time = ""
            no_score = False

            while j < min(n, i + 10):
                nxt = lines[j].strip()
                if nxt.lower().rstrip(".") in DOW_TOKENS or hdr_re.match(nxt) or nxt in ("Context Team", "Privacy Policy"):
                    break
                if nxt.upper() in ("W", "L", "T") and j + 1 < n and score_re.match(lines[j + 1].strip()):
                    wl = nxt.upper()
                    raw_score = lines[j + 1].strip()
                    j += 2
                    continue
                if score_re.match(nxt) and not raw_score:
                    raw_score = nxt
                    j += 1
                    continue
                if time_re.match(nxt) and not game_time:
                    game_time = nxt.upper()
                    j += 1
                    continue
                if "no score reported" in nxt.lower():
                    no_score = True
                    j += 1
                    continue
                if nxt in ("Watch", "Preview", "Share", "Highlights", "Tickets", "Recap"):
                    j += 1
                    continue
                break

            if is_non_game_opponent(raw_opp):
                i = max(i + 5, j)
                continue

            opp = clean_hudl_opponent(raw_opp)
            if not opp or opp.lower() == "emmaus":
                i = max(i + 5, j)
                continue

            mmdd = f"{gdate.month:02d}-{gdate.day:02d}"
            season_str = str(gdate.year)
            if venue == "AT":
                team_a, team_b = "Emmaus", opp
            else:
                team_a, team_b = opp, "Emmaus"

            if raw_score:
                sm = score_re.match(raw_score)
                em_pts, opp_pts = int(sm.group(1)), int(sm.group(2))
                # Hudl lists Emmaus's score first after W/L; align score order with teamA - teamB
                if venue == "AT":
                    aligned_score = f"{em_pts}-{opp_pts}"
                else:
                    aligned_score = f"{opp_pts}-{em_pts}"
                key = f"{gdate.isoformat()}|{opp.lower()}"
                recent_by_key[key] = {
                    "date": mmdd,
                    "season": season_str,
                    "teamA": team_a,
                    "teamB": team_b,
                    "score": aligned_score,
                    "status": "FINAL",
                    "result": wl,
                    "venue": venue,
                    "source": "hudl",
                    "orgId": org_id,
                }
            elif gdate >= today and (game_time or not no_score):
                key = f"{gdate.isoformat()}|{opp.lower()}"
                if key not in recent_by_key:
                    upcoming_by_key[key] = {
                        "date": mmdd,
                        "season": season_str,
                        "teamA": team_a,
                        "teamB": team_b,
                        "time": game_time or "TBD",
                        "status": "UPCOMING",
                        "venue": venue,
                        "source": "hudl",
                        "orgId": org_id,
                    }
            i = max(i + 5, j)
            continue
        i += 1

    for k in list(upcoming_by_key.keys()):
        if k in recent_by_key:
            del upcoming_by_key[k]

    recent_sorted = [recent_by_key[k] for k in sorted(recent_by_key.keys(), reverse=True)]
    upcoming_sorted = [upcoming_by_key[k] for k in sorted(upcoming_by_key.keys())]
    return recent_sorted, upcoming_sorted


def scrape_team_page(page: Any, url: str, org_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any] | None]:
    captured_headers: list[dict[str, Any]] = []

    def on_response(response: Any) -> None:
        if "graphql" not in response.url and "query" not in response.url:
            return
        try:
            body = response.json()
        except Exception:
            return
        if isinstance(body, dict):
            header = (body.get("data") or {}).get("teamHeader")
            if isinstance(header, dict):
                captured_headers.append(header)

    page.on("response", on_response)
    base_team_url = re.sub(r"/(?:home|video|schedule|roster)/?(?:\?.*)?$", "", url.rstrip("/"))
    win_start, win_end, today = active_season_bounds()
    sched_url = f"{base_team_url}/schedule?range=Month&date={today.strftime('%Y-%m-01')}"

    page.goto(sched_url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(4500)

    m_btn = page.get_by_text("Month", exact=True)
    if m_btn.count() > 0:
        try:
            m_btn.first.click()
            page.wait_for_timeout(1500)
        except Exception:
            pass

    # Expand all collapsed month accordions within the active season window
    cur = dt.date(win_start.year, win_start.month, 1)
    month_headers: list[str] = []
    while cur <= win_end:
        month_headers.append(f"{cur.strftime('%B')}, {cur.year}")
        if cur.month == 12:
            cur = dt.date(cur.year + 1, 1, 1)
        else:
            cur = dt.date(cur.year, cur.month + 1, 1)

    for hdr in month_headers:
        # Skip clicking the anchor month if it's already open by default; inspect first
        body_now = page.inner_text("body")
        el = page.get_by_text(hdr, exact=True)
        if el.count() > 0:
            # Check if the very next non-empty line after hdr is another month header or footer (collapsed)
            blines = [x.strip() for x in body_now.splitlines() if x.strip()]
            if hdr in blines:
                idx = blines.index(hdr)
                nxt = blines[idx + 1] if idx + 1 < len(blines) else ""
                if nxt.lower().rstrip(".") not in DOW_TOKENS:
                    try:
                        el.first.click()
                        page.wait_for_timeout(1200)
                    except Exception:
                        pass

    body_text = page.inner_text("body")
    lines = [ln.strip() for ln in body_text.splitlines() if ln.strip()]
    recent_games, upcoming_games = parse_schedule_lines(lines, org_id)

    if not recent_games and not upcoming_games:
        # Fallback to legacy body parser if team lacks a /schedule tab
        recent_games = parse_body_games(body_text, org_id)

    header_out = captured_headers[-1] if captured_headers else None
    return recent_games, upcoming_games, header_out


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch Emmaus Hudl games using Playwright.")
    parser.add_argument("--teams-file", type=Path, help="Optional JSON mapping sport -> {teamId, url}")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--org-id", default="15851")
    parser.add_argument("--storage-state", type=Path, help="Optional Playwright storage_state JSON for authenticated sessions")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()

    teams = dict(DEFAULT_TEAMS)
    if args.teams_file:
        teams.update(load_json(args.teams_file))

    existing = load_json(args.output)
    sports: dict[str, Any] = existing.get("sports") if isinstance(existing.get("sports"), dict) else {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=args.headless)
        context = browser.new_context(storage_state=str(args.storage_state), timezone_id="America/New_York") if args.storage_state else browser.new_context(timezone_id="America/New_York")
        page = context.new_page()

        for sport_name, cfg in teams.items():
            url = str((cfg or {}).get("url") or "").strip()
            if not url:
                continue
            bucket = sports.setdefault(sport_name, {"recentGames": [], "upcomingGames": []})
            recent, upcoming, header = scrape_team_page(page, url, args.org_id)
            if recent:
                bucket["recentGames"] = recent
            if upcoming:
                bucket["upcomingGames"] = upcoming
            if cfg.get("teamId"):
                bucket["hudlTeamId"] = str(cfg["teamId"])
            if header:
                bucket["hudlSeasonHeader"] = header

        browser.close()

    import sys as _s; _s.path.insert(0, str(Path(__file__).resolve().parents[1])); import merge as _m; from zoneinfo import ZoneInfo as _Z; _ny = dt.datetime.now(_Z('America/New_York')).date()
    for _v in sports.values():
        if isinstance(_v, dict) and isinstance(_v.get('recentGames'), list):
            _g = [_x for _x in _v['recentGames'] if _m._is_active_season_game(_x, _ny)]
            _g.sort(key=lambda _x: _m.date_rank(str(_x.get('date') or '')), reverse=True)
            _v['recentGames'] = _m._dedupe_adjacent_hudl_games(_g)
    payload = {
        "source": "hudl",
        "orgId": args.org_id,
        "school": "Emmaus High School",
        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "sports": sports,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Updated {args.output}")


if __name__ == "__main__":
    main()
