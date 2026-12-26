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
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(5000)

    past_tab = page.get_by_role("button", name=re.compile(r"^past$", re.I))
    if past_tab.count() > 0:
        past_tab.first.click()
        page.wait_for_timeout(2000)

    body_text = page.inner_text("body")
    recent_games = parse_body_games(body_text, org_id)
    header_out = captured_headers[-1] if captured_headers else None
    return recent_games, [], header_out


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
