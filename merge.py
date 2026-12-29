#!/usr/bin/env python3
"""Merge District 11 power rankings, D11Sports backfills, SportzWire staged data, Hudl master overrides, archive history, manual scores, and media links."""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"

DATA_JSON_PATH = DATA_DIR / "d11_data.json"
ARCHIVE_JSON_PATH = DATA_DIR / "d11_archive.json"
MEDIA_LINKS_PATH = DATA_DIR / "media_links.json"
MANUAL_SCORES_PATH = DATA_DIR / "manual_scores.json"
HUDL_EMMAUS_PATH = Path(
    os.environ.get("HUDL_EMMAUS_FILE", str(DATA_DIR / "hudl_emmaus.json"))
)
SPORTZWIRE_STAGED_PATH = Path(
    os.environ.get("SPORTZWIRE_STAGED_FILE", str(DATA_DIR / "sportzwire_staged.json"))
)

D11SPORTS_LIMIT_POSTS = max(20, int(os.environ.get('D11SPORTS_LIMIT_POSTS', '20')))
MAX_ACTIVE_RECENT_GAMES = int(os.environ.get("MAX_ACTIVE_RECENT_GAMES", "120"))
GITHUB_TOKEN = os.environ.get("KS_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
GITHUB_REPO = os.environ.get("GITHUB_REPO", "minitubbie1/pa-d11-sports-hub")
GITHUB_BRANCH = os.environ.get("GITHUB_BRANCH", "main")
WP_SCORES_URL = os.environ.get("WP_SCORES_URL", "")

D11SPORTS_API_URL = "https://d11sports.com/wp-json/wp/v2/posts"

SCHOOL_ALIASES: dict[str, str] = {
    "east stroudsburg north": "East Stroudsburg North",
    "east stroudsburg - north": "East Stroudsburg North",
    "east stroudsburg south": "East Stroudsburg South",
    "east stroudsburg - south": "East Stroudsburg South",
    "notre dame gp": "Notre Dame-Green Pond",
    "notre dame-gp": "Notre Dame-Green Pond",
    "notre dame green pond": "Notre Dame-Green Pond",
    "allentown central catholic": "Allentown Central Catholic",
    "acchs": "Allentown Central Catholic",
    "emmaus": "Emmaus",
    "daniel boone": "Daniel Boone",
    "hazleton": "Hazleton",
    "hazleton area": "Hazleton",
}

TEAM_SWAP_OVERRIDES: dict[tuple[str, str, str, str], bool] = {
    ("Basketball - Girls", "12-19", "emmaus", "hazleton"): True,
    ("Basketball - Girls", "12-19", "emmaus", "hazleton area"): True,
}


def norm_team(name: str) -> str:
    s = re.sub(r"\s*\([^)]*\)\s*", " ", str(name or ""))
    s = re.sub(r"\s+Area(?:\s+School\s+District)?$", "", s, flags=re.I)
    s = re.sub(r"East Stroudsburg\s*-\s*(North|South)", r"East Stroudsburg \1", s, flags=re.I)
    s = re.sub(r"[^a-z0-9]+", " ", s, flags=re.I).strip().lower()
    return SCHOOL_ALIASES.get(s, s).lower()


def canonical_team_name(name: str) -> str:
    raw = re.sub(r"\s+", " ", str(name or "").strip())
    norm = norm_team(raw)
    if norm in SCHOOL_ALIASES:
        return SCHOOL_ALIASES[norm]
    return raw


def date_rank(date_str: str) -> int:
    m = re.match(r"^(\d{2})-(\d{2})$", str(date_str or "").strip())
    if not m:
        return 0
    mm, dd = int(m.group(1)), int(m.group(2))
    return (mm if mm >= 8 else mm + 12) * 100 + dd


def _flip_score_string(score: str) -> str:
    m = re.match(r"^\s*(\d+)\s*[-–]\s*(\d+)(.*)$", str(score or ""))
    if not m:
        return str(score or "")
    return f"{m.group(2)}-{m.group(1)}{m.group(3)}"


def _canon_dedupe_team(name: str) -> str:
    t = canonical_team_name(norm_team(name)).lower()
    t = re.sub(r"\b(regional charter school|charter school|hs|high school)\b", "", t)
    return re.sub(r"\s+", " ", t).strip()

def pair_score_key(game: dict[str, Any]) -> str:
    d = str(game.get("date") or "").strip()
    a = _canon_dedupe_team(game.get("teamA") or "")
    b = _canon_dedupe_team(game.get("teamB") or "")
    pair = "|".join(sorted([a, b]))
    raw_score = str(game.get("score") or "")
    for dash in ("\u2013", "\u2014", "\u2212"):
        raw_score = raw_score.replace(dash, "-")
    score = re.sub(r"\s+", "", raw_score)
    parts = sorted(int(x) for x in re.findall(r"\d+", score))
    score_sig = "-".join(str(x) for x in parts)
    day_bucket = d
    if len(d) == 5 and d[2] == "-" and d[:2].isdigit() and d[3:].isdigit():
        mm, dd = int(d[:2]), int(d[3:])
        if dd > 1:
            day_bucket = f"{mm:02d}-d{(dd - 1) // 2}"
    return f"{day_bucket}|{pair}|{score_sig}"
def _parse_md_date(val):
    if not val:
        return None
    parts = str(val).strip().split("-")
    if len(parts) == 3 and all(x.isdigit() for x in parts):
        return int(parts[0]), int(parts[1]), int(parts[2])
    if len(parts) == 2 and all(x.isdigit() for x in parts):
        mo, da = int(parts[0]), int(parts[1])
        from datetime import datetime; from zoneinfo import ZoneInfo; today = datetime.now(ZoneInfo('America/New_York')).date(); sy = today.year if today.month >= 7 else today.year - 1; return (sy if mo >= 7 else sy + 1), mo, da
    return None


def _day_ordinal(ymd):
    if not ymd:
        return None
    from datetime import date
    return date(*ymd).toordinal()


def _dedupe_adjacent_hudl_games(games):
    kept = []
    for g in games:
        if not isinstance(g, dict):
            kept.append(g)
            continue
        key = pair_score_key(g)
        src_name = str(g.get("source") or "").strip().lower()
        ord_g = _day_ordinal(_parse_md_date(g.get("date")))
        is_dup = False
        for k in kept:
            if not isinstance(k, dict):
                continue
            if pair_score_key(k) != key:
                continue
            k_src = str(k.get("source") or "").strip().lower()
            if "hudl" not in (src_name, k_src):
                continue
            ord_k = _day_ordinal(_parse_md_date(k.get("date")))
            if ord_g is not None and ord_k is not None and abs(ord_g - ord_k) <= 1:
                is_dup = True
                break
        if not is_dup:
            kept.append(g)
    return kept

def matchup_key(game: dict[str, Any]) -> str:
    d = str(game.get("date") or "").strip()
    pair = "|".join(sorted([norm_team(game.get("teamA") or ""), norm_team(game.get("teamB") or "")]))
    return f"{d}|{pair}"


def fetch_json_url(url: str, timeout: int = 20) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "KeystoneSideline-Merge/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_github_media_links() -> dict[str, Any]:
    local_data: dict[str, Any] = {}
    if MEDIA_LINKS_PATH.exists():
        try:
            local_data = json.loads(MEDIA_LINKS_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            local_data = {}

    if not GITHUB_TOKEN:
        return local_data

    api_url = (
        f"https://api.github.com/repos/{GITHUB_REPO}/contents/data/media_links.json"
        f"?ref={GITHUB_BRANCH}"
    )
    req = urllib.request.Request(
        api_url,
        headers={
            "Authorization": f"Bearer {GITHUB_TOKEN}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "KeystoneSideline-Merge/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        encoded = payload.get("content", "").replace("\n", "")
        if not encoded:
            return local_data
        decoded = json.loads(base64.b64decode(encoded).decode("utf-8"))
        return decoded if isinstance(decoded, dict) else local_data
    except (urllib.error.URLError, json.JSONDecodeError, ValueError):
        return local_data


def strip_html(html_text: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", html_text, flags=re.I)
    text = re.sub(r"</p>|</tr>|</li>|</div>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&#8211;|&ndash;", "-", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text


def infer_sport_from_text(text: str) -> str | None:
    low = text.lower()
    if "girls basketball" in low or "basketball - girls" in low:
        return "Basketball - Girls"
    if "boys basketball" in low or "basketball - boys" in low or "basketball" in low:
        return "Basketball - Boys"
    if "girls wrestling" in low or "wrestling - girls" in low:
        return "Wrestling - Girls"
    if "wrestling" in low:
        return "Wrestling - Boys"
    if "field hockey" in low:
        return "Field Hockey"
    if "football" in low:
        return "Football"
    return None


def parse_d11sports_posts(limit_posts: int) -> list[dict[str, Any]]:
    if limit_posts <= 0:
        return []
    per_page = max(1, min(int(limit_posts), 100))
    sep = "&" if "?" in D11SPORTS_API_URL else "?"
    url = f"{D11SPORTS_API_URL}{sep}per_page={per_page}"
    try:
        data = fetch_json_url(url)
    except (urllib.error.URLError, json.JSONDecodeError, ValueError):
        return []

    posts = data if isinstance(data, list) else (data.get("posts") if isinstance(data, dict) else [])
    if not isinstance(posts, list):
        return []

    month_map = {
        "january": "01", "february": "02", "march": "03", "april": "04",
        "may": "05", "june": "06", "july": "07", "august": "08",
        "september": "09", "october": "10", "november": "11", "december": "12",
    }
    sec_map = {
        "basketball (b)": "Basketball - Boys",
        "boys basketball": "Basketball - Boys",
        "basketball (g)": "Basketball - Girls",
        "girls basketball": "Basketball - Girls",
        "wrestling (b)": "Wrestling - Boys",
        "boys wrestling": "Wrestling - Boys",
        "wrestling (g)": "Wrestling - Girls",
        "girls wrestling": "Wrestling - Girls",
        "football": "Football",
        "field hockey": "Field Hockey",
        "soccer (b)": "Soccer - Boys",
        "boys soccer": "Soccer - Boys",
        "soccer (g)": "Soccer - Girls",
        "girls soccer": "Soccer - Girls",
        "volleyball (g)": "Volleyball - Girls",
        "girls volleyball": "Volleyball - Girls",
        "volleyball (b)": "Volleyball - Boys",
        "boys volleyball": "Volleyball - Boys",
        "baseball": "Baseball",
        "softball": "Softball",
        "lacrosse (b)": "Lacrosse - Boys",
        "lacrosse (g)": "Lacrosse - Girls",
    }
    non_tracked_headers = (
        "swimming", "diving", "cross country", "golf", "tennis", "track", "bowling", "rifle", "competitive spirit"
    )
    title_dt_re = re.compile(
        r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),?\s+(20\d{2})",
        re.I,
    )
    def_re = re.compile(
        r"^\s*([A-Za-z0-9&.'\- ()/]+?)\s+(?:d\.|def\.)\s+([A-Za-z0-9&.'\- ()/]+?)\s+(\d{1,3})\s*[-\u2013]\s*(\d{1,3})(?:\s*\(?\d*\s*OT\)?)?\.?\s*$",
        re.I,
    )
    comma_re = re.compile(
        r"^\s*([A-Za-z0-9&.'\- ()/]+?)\s+(\d{1,3})\s*,\s*([A-Za-z0-9&.'\- ()/]+?)\s+(\d{1,3})(?:\s*\(?\d*\s*OT\)?)?\.?\s*$"
    )

    extracted: list[dict[str, Any]] = []
    for post in posts[:limit_posts]:
        if not isinstance(post, dict):
            continue
        raw_title = post.get("title")
        if isinstance(raw_title, dict):
            raw_title = raw_title.get("rendered") or ""
        title = strip_html(str(raw_title or "")).strip()

        raw_content = post.get("content")
        if isinstance(raw_content, dict):
            raw_content = raw_content.get("rendered") or ""
        content = strip_html(str(raw_content or ""))

        mmdd = ""
        season_yr = ""
        tm = title_dt_re.search(title)
        if tm:
            mm_str = month_map[tm.group(1).lower()]
            mmdd = f"{mm_str}-{int(tm.group(2)):02d}"
            season_yr = tm.group(3)
        else:
            date_raw = str(post.get("date") or "")
            m_date = re.match(r"^(\d{4})-(\d{2})-(\d{2})", date_raw)
            if m_date:
                season_yr = m_date.group(1)
                mmdd = f"{m_date.group(2)}-{m_date.group(3)}"
        if not mmdd:
            continue

        is_roundup = "daily scoreboard" in title.lower() or "scoreboard results" in title.lower()
        current_sport = None if is_roundup else infer_sport_from_text(f"{title}\n{content[:300]}")

        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            hdr = line.rstrip(":").strip().lower()
            if line.endswith(":") and len(hdr) <= 40:
                if hdr in sec_map:
                    current_sport = sec_map[hdr]
                    continue
                if any(h in hdr for h in non_tracked_headers):
                    current_sport = None
                    continue

            if not current_sport:
                continue

            m = def_re.match(line)
            if m:
                team_a = canonical_team_name(m.group(1))
                team_b = canonical_team_name(m.group(2))
                score_a, score_b = int(m.group(3)), int(m.group(4))
            else:
                m = comma_re.match(line)
                if not m:
                    continue
                team_a = canonical_team_name(m.group(1))
                score_a = int(m.group(2))
                team_b = canonical_team_name(m.group(3))
                score_b = int(m.group(4))

            if not team_a or not team_b or team_a == team_b:
                continue
            extracted.append(
                {
                    "sport": current_sport,
                    "date": mmdd,
                    "season": season_yr,
                    "teamA": team_a,
                    "teamB": team_b,
                    "score": f"{score_a}-{score_b}",
                    "source": "d11sports",
                }
            )
    return extracted



def load_existing_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except json.JSONDecodeError:
        return {}


def apply_d11sports_enrichment(sports_data: dict[str, Any], limit_posts: int = 5) -> None:
    posts_games = parse_d11sports_posts(limit_posts=limit_posts)
    for item in posts_games:
        sport = item["sport"]
        sports_data.setdefault(
            sport,
            {"recentGames": [], "upcomingGames": [], "classifications": {}, "leagues": {}},
        )
        recent = sports_data[sport].setdefault("recentGames", [])
        game = {
            "date": item["date"],
            "season": item.get("season") or "",
            "teamA": item["teamA"],
            "teamB": item["teamB"],
            "score": item["score"],
            "source": item["source"],
        }
        seen_pair_scores = {pair_score_key(g) for g in recent if isinstance(g, dict)}
        if pair_score_key(game) not in seen_pair_scores:
            recent.append(game)


def apply_sportzwire_staged_enrichment(sports_data: dict[str, Any], staged_path: Path) -> None:
    staged = load_existing_json(staged_path)
    staged_sports = staged.get("sports")
    if not isinstance(staged_sports, dict):
        return

    for sport_name, bucket in staged_sports.items():
        if not isinstance(bucket, dict):
            continue
        sp = sports_data.setdefault(
            sport_name,
            {"recentGames": [], "upcomingGames": [], "classifications": {}, "leagues": {}},
        )

        recent = sp.setdefault("recentGames", [])
        by_key: dict[str, dict[str, Any]] = {
            pair_score_key(g): g for g in recent if isinstance(g, dict)
        }
        for g in bucket.get("recentGames") or []:
            if not isinstance(g, dict) or not g.get("teamA") or not g.get("teamB") or not g.get("score"):
                continue
            item = dict(g)
            item["teamA"] = canonical_team_name(item["teamA"])
            item["teamB"] = canonical_team_name(item["teamB"])
            item["source"] = str(item.get("source") or "sportzwire").strip()
            k = pair_score_key(item)
            existing_game = by_key.get(k)
            if existing_game is None:
                recent.append(item)
                by_key[k] = item
            else:
                for meta_key in ("sourceDoc", "sourceSiteId", "syncBy", "verifiedBy", "status"):
                    if item.get(meta_key) and not existing_game.get(meta_key):
                        existing_game[meta_key] = item[meta_key]
                if item.get("venue") and not existing_game.get("venue"):
                    existing_game["venue"] = item["venue"]
                if item.get("periods") and not existing_game.get("periods"):
                    existing_game["periods"] = item["periods"]

        upcoming = sp.setdefault("upcomingGames", [])
        existing_matchups = {matchup_key(g) for g in upcoming if isinstance(g, dict)}
        for g in bucket.get("upcomingGames") or []:
            if not isinstance(g, dict) or not g.get("teamA") or not g.get("teamB"):
                continue
            item = dict(g)
            item["teamA"] = canonical_team_name(item["teamA"])
            item["teamB"] = canonical_team_name(item["teamB"])
            item["source"] = str(item.get("source") or "sportzwire").strip()
            mk = matchup_key(item)
            if item.get("date") and mk not in existing_matchups:
                upcoming.append(item)
                existing_matchups.add(mk)


def apply_team_swap_overrides(sports_data: dict[str, Any]) -> None:
    for sport_name, sp in sports_data.items():
        if not isinstance(sp, dict):
            continue
        for bucket in ("recentGames", "upcomingGames"):
            games = sp.get(bucket)
            if not isinstance(games, list):
                continue
            for g in games:
                if not isinstance(g, dict):
                    continue
                d = str(g.get("date") or "").strip()
                a_norm = norm_team(g.get("teamA") or "")
                b_norm = norm_team(g.get("teamB") or "")
                flip_score = TEAM_SWAP_OVERRIDES.get((sport_name, d, a_norm, b_norm))
                if flip_score is None:
                    continue

                g["teamA"], g["teamB"] = g.get("teamB"), g.get("teamA")
                if flip_score and g.get("score"):
                    g["score"] = _flip_score_string(g["score"])
                if isinstance(g.get("periods"), list):
                    g["periods"] = [
                        [p[1], p[0]] if isinstance(p, list) and len(p) >= 2 else p
                        for p in g["periods"]
                    ]
                res = str(g.get("result") or "").strip().upper()
                if res == "W":
                    g["result"] = "L"
                elif res == "L":
                    g["result"] = "W"


def apply_hudl_master_override(sports_data: dict[str, Any], hudl_path: Path = HUDL_EMMAUS_PATH) -> None:
    hudl = load_existing_json(hudl_path)
    hudl_sports = hudl.get("sports")
    if not isinstance(hudl_sports, dict):
        return

    org_id = str(hudl.get("orgId") or "15851").strip()

    for sport_name, bucket in hudl_sports.items():
        if not isinstance(bucket, dict):
            continue
        sp = sports_data.setdefault(
            sport_name,
            {"recentGames": [], "upcomingGames": [], "classifications": {}, "leagues": {}},
        )
        recent = sp.setdefault("recentGames", [])
        by_matchup = {
            matchup_key(g): idx for idx, g in enumerate(recent) if isinstance(g, dict)
        }

        for g in bucket.get("recentGames") or []:
            if not isinstance(g, dict):
                continue
            team_a = canonical_team_name(g.get("teamA") or "")
            team_b = canonical_team_name(g.get("teamB") or "")
            date_str = str(g.get("date") or "").strip()
            score = str(g.get("score") or "").strip()
            if not (date_str and team_a and team_b):
                continue

            item = dict(g)
            item["teamA"] = team_a
            item["teamB"] = team_b
            item["source"] = "hudl"
            item["orgId"] = str(item.get("orgId") or org_id)

            mk = matchup_key(item)
            if mk in by_matchup:
                existing = recent[by_matchup[mk]]
                if str(existing.get("source") or "").lower() == "manual":
                    continue
                merged = dict(existing)
                for k, v in item.items():
                    if v not in ("", None, []):
                        merged[k] = v
                if not re.search(r"\d+\s*[-–]\s*\d+", score) and existing.get("score"):
                    merged["score"] = existing["score"]
                    merged["source"] = existing.get("source") or "hudl"
                recent[by_matchup[mk]] = merged
            elif re.search(r"\d+\s*[-–]\s*\d+", score):
                recent.append(item)
                by_matchup[mk] = len(recent) - 1

        upcoming = sp.setdefault("upcomingGames", [])
        if bucket.get("upcomingGames"):
            upcoming[:] = [
                ug for ug in upcoming
                if not (
                    isinstance(ug, dict)
                    and str(ug.get("source") or "").lower() not in ("hudl", "manual")
                    and "Emmaus" in (
                        canonical_team_name(str(ug.get("teamA") or "")),
                        canonical_team_name(str(ug.get("teamB") or "")),
                    )
                )
            ]
        up_by_matchup = {
            matchup_key(g): idx for idx, g in enumerate(upcoming) if isinstance(g, dict)
        }
        for g in bucket.get("upcomingGames") or []:
            if not isinstance(g, dict) or not g.get("date") or not g.get("teamA") or not g.get("teamB"):
                continue
            item = dict(g)
            item["teamA"] = canonical_team_name(item["teamA"])
            item["teamB"] = canonical_team_name(item["teamB"])
            item["source"] = "hudl"
            item["orgId"] = str(item.get("orgId") or org_id)
            mk = matchup_key(item)
            if mk in up_by_matchup:
                upcoming[up_by_matchup[mk]] = item
            else:
                up_by_matchup[mk] = len(upcoming)
                upcoming.append(item)


def load_manual_scores() -> dict[str, Any]:
    merged: dict[str, Any] = {}
    if MANUAL_SCORES_PATH.exists():
        loaded = load_existing_json(MANUAL_SCORES_PATH)
        raw_scores = loaded.get("scores") if isinstance(loaded.get("scores"), dict) else loaded
        if isinstance(raw_scores, dict):
            for sport, entries in raw_scores.items():
                if isinstance(entries, dict):
                    merged.setdefault(sport, {}).update(entries)
    if WP_SCORES_URL:
        try:
            remote = fetch_json_url(WP_SCORES_URL, timeout=15)
            remote_scores = remote.get("scores") if isinstance(remote, dict) else remote
            if isinstance(remote_scores, dict):
                for sport, entries in remote_scores.items():
                    if isinstance(entries, dict):
                        merged.setdefault(sport, {}).update(entries)
        except (urllib.error.URLError, json.JSONDecodeError, ValueError):
            pass
    return merged


def apply_manual_score_overrides(sports_data: dict[str, Any]) -> None:
    scores_by_sport = load_manual_scores()
    if not isinstance(scores_by_sport, dict):
        return

    for sport_name, entries in scores_by_sport.items():
        if not isinstance(entries, dict):
            continue
        sp = sports_data.setdefault(
            sport_name,
            {"recentGames": [], "upcomingGames": [], "classifications": {}, "leagues": {}},
        )
        recent = sp.setdefault("recentGames", [])

        for raw_key, override in entries.items():
            if not isinstance(override, dict):
                continue
            parts = [p.strip() for p in re.sub(r"\s*\|\s*", "|", str(raw_key)).split("|")]
            date_str = str(override.get("date") or (parts[0] if len(parts) >= 1 else "")).strip()
            team_a = canonical_team_name(override.get("teamA") or (parts[1] if len(parts) >= 2 else ""))
            team_b = canonical_team_name(override.get("teamB") or (parts[2] if len(parts) >= 3 else ""))
            score = str(override.get("score") or "").strip()
            if not (date_str and team_a and team_b and score):
                continue

            target_mk = f"{date_str}|{'|'.join(sorted([norm_team(team_a), norm_team(team_b)]))}"
            updated = False
            for g in recent:
                if isinstance(g, dict) and matchup_key(g) == target_mk:
                    g["date"] = date_str
                    g["teamA"] = team_a
                    g["teamB"] = team_b
                    g["score"] = score
                    g["status"] = override.get("status") or "FINAL"
                    if override.get("venue"):
                        g["venue"] = override["venue"]
                    if override.get("periods"):
                        g["periods"] = override["periods"]
                    g["source"] = "manual"
                    g["updatedBy"] = override.get("updatedBy") or ""
                    updated = True
                    break

            if not updated:
                recent.append({
                    "date": date_str,
                    "teamA": team_a,
                    "teamB": team_b,
                    "score": score,
                    "status": override.get("status") or "FINAL",
                    "venue": override.get("venue") or "",
                    "periods": override.get("periods") or [],
                    "source": "manual",
                    "updatedBy": override.get("updatedBy") or "",
                })


def attach_media_overrides(sports_data: dict[str, Any], media_links: dict[str, Any]) -> None:
    for sport_name, sp in sports_data.items():
        sport_media = media_links.get(sport_name)
        if not isinstance(sport_media, dict):
            continue
        by_matchup: dict[str, Any] = {}
        for k, v in sport_media.items():
            clean_k = re.sub(r"\s*\|\s*", "|", str(k).strip())
            parts = clean_k.split("|")
            if len(parts) == 3:
                mk = f"{parts[0].strip()}|{'|'.join(sorted([norm_team(parts[1]), norm_team(parts[2])]))}"
                by_matchup[mk] = v
        for g in sp.get("recentGames", []):
            if not isinstance(g, dict):
                continue
            exact_k = f"{g.get('date','')}|{g.get('teamA','')}|{g.get('teamB','')}"
            if exact_k in sport_media:
                g["media"] = sport_media[exact_k]
            elif matchup_key(g) in by_matchup:
                g["media"] = by_matchup[matchup_key(g)]


def _is_active_season_game(game, ref_today):
    if not isinstance(game, dict): return False
    from datetime import date, timedelta
    if hasattr(ref_today, 'date'): ref_today = ref_today.date()
    raw_d = str(game.get('date') or '').strip()
    raw_s = str(game.get('season') or '').strip()
    parts = raw_d.split('-')
    ymd = None
    if len(parts) == 3 and all(x.isdigit() for x in parts):
        ymd = (int(parts[0]), int(parts[1]), int(parts[2]))
    elif len(parts) == 2 and all(x.isdigit() for x in parts):
        mo, da = int(parts[0]), int(parts[1])
        if len(raw_s) == 4 and raw_s.isdigit():
            ymd = (int(raw_s), mo, da)
        else:
            ymd = _parse_md_date(raw_d)
    if not ymd: return True
    try:
        game_dt = date(*ymd)
    except ValueError:
        return False
    start = date(ref_today.year if ref_today.month >= 7 else ref_today.year - 1, 7, 1)
    end = date(start.year + 1, 6, 30)
    if not (start <= game_dt <= end): return False
    has_score = bool(str(game.get('score') or '').strip()) or str(game.get('status') or '').upper() == 'FINAL'
    if has_score and game_dt > (ref_today + timedelta(days=1)): return False
    return True


def clean_hudl_sports(sports):
    import datetime as _d, zoneinfo as _z
    ny = _d.datetime.now(_z.ZoneInfo('America/New_York')).date()
    for v in (sports or {}).values():
        if isinstance(v, dict) and isinstance(v.get('recentGames'), list):
            g = [x for x in v['recentGames'] if _is_active_season_game(x, ny)]
            g.sort(key=lambda x: date_rank(str(x.get('date') or '')), reverse=True)
            v['recentGames'] = _dedupe_adjacent_hudl_games(g)
    return sports


def build_merged_payload() -> tuple[dict[str, Any], dict[str, Any]]:
    existing = load_existing_json(DATA_JSON_PATH)
    existing_archive = load_existing_json(ARCHIVE_JSON_PATH)
    media_links = fetch_github_media_links()

    sports_data: dict[str, Any] = existing.get("sports") if isinstance(existing.get("sports"), dict) else {}
    archive_sports: dict[str, Any] = (
        existing_archive.get("sports") if isinstance(existing_archive.get("sports"), dict) else {}
    )

    apply_d11sports_enrichment(sports_data, limit_posts=D11SPORTS_LIMIT_POSTS)
    apply_sportzwire_staged_enrichment(sports_data, SPORTZWIRE_STAGED_PATH)
    apply_team_swap_overrides(sports_data)
    apply_hudl_master_override(sports_data, HUDL_EMMAUS_PATH)
    apply_manual_score_overrides(sports_data)

    next_archive_sports: dict[str, Any] = {}
    for sport_name, sp in sports_data.items():
        if not isinstance(sp, dict):
            continue
        combined: list[dict[str, Any]] = []
        arch_games = (archive_sports.get(sport_name) or {}).get("recentGames", [])
        for g in list(sp.get("recentGames") or []) + list(arch_games or []):
            if not isinstance(g, dict) or not g.get("teamA") or not g.get("teamB") or not g.get("score"):
                continue
            g_copy = dict(g)
            g_copy["teamA"] = canonical_team_name(g_copy["teamA"])
            g_copy["teamB"] = canonical_team_name(g_copy["teamB"])
            g_copy["source"] = str(g_copy.get("source") or "").strip()
            combined.append(g_copy)

        ref_today = dt.datetime.now(dt.timezone.utc).date()
        combined = [g for g in combined if _is_active_season_game(g, ref_today)]
        deduped: dict[str, dict[str, Any]] = {}
        for g in combined:
            key = pair_score_key(g)
            prev = deduped.get(key)
            if prev is None:
                deduped[key] = g
            else:
                prev_src = str(prev.get("source") or "")
                cur_src = str(g.get("source") or "")
                if prev_src == "d11sports" and cur_src != "d11sports":
                    merged = dict(g)
                    for k, v in prev.items():
                        merged.setdefault(k, v)
                    deduped[key] = merged
                else:
                    for meta_key in ("sourceDoc", "sourceSiteId", "syncBy", "verifiedBy", "orgId", "venue", "periods", "status"):
                        if g.get(meta_key) and not prev.get(meta_key):
                            prev[meta_key] = g[meta_key]

        ordered = sorted(deduped.values(), key=lambda x: date_rank(str(x.get("date") or "")), reverse=True)
        ordered = _dedupe_adjacent_hudl_games(ordered)
        sp["recentGames"] = ordered[:MAX_ACTIVE_RECENT_GAMES]
        overflow = ordered[MAX_ACTIVE_RECENT_GAMES:]
        if overflow:
            next_archive_sports[sport_name] = {"recentGames": overflow}

        recent_keys = {matchup_key(rg) for rg in sp.get("recentGames") or [] if isinstance(rg, dict)}
        try:
            from zoneinfo import ZoneInfo
            ny_today = dt.datetime.now(ZoneInfo("America/New_York")).date()
        except Exception:
            ny_today = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)).date()
        cleaned_up = []
        for up in sp.get("upcomingGames") or []:
            if not isinstance(up, dict):
                continue
            up["source"] = str(up.get("source") or "").strip()
            if matchup_key(up) in recent_keys:
                continue
            mmdd = str(up.get("date") or "").strip()
            m_dt = re.match(r"^(\d{1,2})-(\d{1,2})$", mmdd)
            if m_dt:
                mo, da = int(m_dt.group(1)), int(m_dt.group(2))
                yr_raw = str(up.get("season") or "").strip()
                yr = int(yr_raw) if yr_raw.isdigit() else (ny_today.year + 1 if (ny_today.month >= 11 and mo <= 4) else ny_today.year)
                try:
                    if dt.date(yr, mo, da) < ny_today:
                        continue
                except ValueError:
                    pass
            cleaned_up.append(up)
        cleaned_up.sort(key=lambda g: (
            str(g.get("season") or ("2027" if str(g.get("date") or "").startswith(("01-","02-","03-")) else "2026")),
            str(g.get("date") or "")
        ))
        by_emmaus_slot: dict[tuple[str, str], dict[str, Any]] = {}
        deduped_up: list[dict[str, Any]] = []
        for up in cleaned_up:
            t_str = str(up.get("time") or "").strip()
            has_em = "Emmaus" in (up.get("teamA"), up.get("teamB"))
            if has_em and t_str and t_str.upper() != "TBD":
                sk = (str(up.get("date") or ""), t_str)
                prev_up = by_emmaus_slot.get(sk)
                if prev_up is None:
                    by_emmaus_slot[sk] = up
                    deduped_up.append(up)
                else:
                    if str(up.get("venue") or "").upper() == "VS" and str(prev_up.get("venue") or "").upper() != "VS":
                        idx = deduped_up.index(prev_up)
                        deduped_up[idx] = up
                        by_emmaus_slot[sk] = up
            else:
                deduped_up.append(up)
        cleaned_up = deduped_up
        sp["upcomingGames"] = cleaned_up

    attach_media_overrides(sports_data, media_links)
    attach_media_overrides(next_archive_sports, media_links)

    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    payload = {
        "updatedAt": now_iso,
        "d11sportsLimitPosts": D11SPORTS_LIMIT_POSTS,
        "sportzwireStagedFile": str(SPORTZWIRE_STAGED_PATH.relative_to(REPO_ROOT))
        if SPORTZWIRE_STAGED_PATH.is_relative_to(REPO_ROOT)
        else str(SPORTZWIRE_STAGED_PATH),
        "hudlEmmausFile": str(HUDL_EMMAUS_PATH.relative_to(REPO_ROOT))
        if HUDL_EMMAUS_PATH.is_relative_to(REPO_ROOT)
        else str(HUDL_EMMAUS_PATH),
        "sports": sports_data,
    }
    archive_payload = {
        "updatedAt": now_iso,
        "sports": next_archive_sports,
    }
    return payload, archive_payload


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload, archive_payload = build_merged_payload()
    DATA_JSON_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    ARCHIVE_JSON_PATH.write_text(json.dumps(archive_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {DATA_JSON_PATH} and {ARCHIVE_JSON_PATH} (D11SPORTS_LIMIT_POSTS={D11SPORTS_LIMIT_POSTS})")


if __name__ == "__main__":
    main()
