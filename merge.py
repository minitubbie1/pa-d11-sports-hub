#!/usr/bin/env python3
"""Merge District 11 power rankings, D11Sports backfills, SportzWire staged data, archive history, and media links."""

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
SPORTZWIRE_STAGED_PATH = Path(
    os.environ.get("SPORTZWIRE_STAGED_FILE", str(DATA_DIR / "sportzwire_staged.json"))
)

D11SPORTS_LIMIT_POSTS = int(os.environ.get("D11SPORTS_LIMIT_POSTS", "5"))
MAX_ACTIVE_RECENT_GAMES = int(os.environ.get("MAX_ACTIVE_RECENT_GAMES", "120"))
GITHUB_TOKEN = os.environ.get("KS_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
GITHUB_REPO = os.environ.get("GITHUB_REPO", "minitubbie1/pa-d11-sports-hub")
GITHUB_BRANCH = os.environ.get("GITHUB_BRANCH", "main")

D11SPORTS_API_URL = (
    f"https://public-api.wordpress.com/rest/v1.1/sites/d11sports.com/posts/"
    f"?number={max(1, min(D11SPORTS_LIMIT_POSTS, 100))}"
)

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

# Format: (sport, date_mmdd, norm_team_a, norm_team_b): flip_score_too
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


def pair_score_key(game: dict[str, Any]) -> str:
    d = str(game.get("date") or "").strip()
    a = norm_team(game.get("teamA") or "")
    b = norm_team(game.get("teamB") or "")
    pair = "|".join(sorted([a, b]))
    score = re.sub(r"\s+", "", str(game.get("score") or "").replace("–", "-"))
    parts = sorted(int(x) for x in re.findall(r"\d+", score))
    score_sig = "-".join(str(x) for x in parts)
    return f"{d}|{pair}|{score_sig}"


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
    try:
        data = fetch_json_url(D11SPORTS_API_URL)
    except (urllib.error.URLError, json.JSONDecodeError, ValueError):
        return []

    posts = data.get("posts") if isinstance(data, dict) else []
    if not isinstance(posts, list):
        return []

    extracted: list[dict[str, Any]] = []
    line_re = re.compile(
        r"^\s*([A-Za-z0-9&.'\- ()/]+?)\s+(\d{1,3})\s*,\s*([A-Za-z0-9&.'\- ()/]+?)\s+(\d{1,3})\s*$"
    )

    for post in posts[:limit_posts]:
        date_raw = str(post.get("date") or "")
        m_date = re.match(r"^\d{4}-(\d{2})-(\d{2})", date_raw)
        mmdd = f"{m_date.group(1)}-{m_date.group(2)}" if m_date else ""
        title = strip_html(str(post.get("title") or ""))
        content = strip_html(str(post.get("content") or ""))
        sport = infer_sport_from_text(f"{title}\n{content[:400]}")
        if not sport or not mmdd:
            continue

        for raw_line in content.splitlines():
            line = raw_line.strip()
            m = line_re.match(line)
            if not m:
                continue
            team_a = canonical_team_name(m.group(1))
            score_a = int(m.group(2))
            team_b = canonical_team_name(m.group(3))
            score_b = int(m.group(4))
            extracted.append(
                {
                    "sport": sport,
                    "date": mmdd,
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

        # Merge recent finals while preserving provenance metadata and enriching missing periods/venue.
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

        # Merge upcoming schedule entries without duplicating existing matchups.
        upcoming = sp.setdefault("upcomingGames", [])
        existing_matchups = {
            matchup_key(g) for g in upcoming if isinstance(g, dict)
        }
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
                    for meta_key in ("sourceDoc", "sourceSiteId", "syncBy", "verifiedBy", "venue", "periods", "status"):
                        if g.get(meta_key) and not prev.get(meta_key):
                            prev[meta_key] = g[meta_key]

        ordered = sorted(deduped.values(), key=lambda x: date_rank(str(x.get("date") or "")), reverse=True)
        sp["recentGames"] = ordered[:MAX_ACTIVE_RECENT_GAMES]
        overflow = ordered[MAX_ACTIVE_RECENT_GAMES:]
        if overflow:
            next_archive_sports[sport_name] = {"recentGames": overflow}

        for up in sp.get("upcomingGames") or []:
            if isinstance(up, dict):
                up["source"] = str(up.get("source") or "").strip()

    attach_media_overrides(sports_data, media_links)
    attach_media_overrides(next_archive_sports, media_links)

    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    payload = {
        "updatedAt": now_iso,
        "d11sportsLimitPosts": D11SPORTS_LIMIT_POSTS,
        "sportzwireStagedFile": str(SPORTZWIRE_STAGED_PATH.relative_to(REPO_ROOT))
        if SPORTZWIRE_STAGED_PATH.is_relative_to(REPO_ROOT)
        else str(SPORTZWIRE_STAGED_PATH),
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
