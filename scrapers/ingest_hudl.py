#!/usr/bin/env python3
"""Ingest Hudl Fan GraphQL payloads (e.g., teamHeader) into data/hudl_emmaus.json."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
DEFAULT_OUTPUT = DATA_DIR / "hudl_emmaus.json"


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except json.JSONDecodeError:
        return {}


def _parse_mmdd(raw: str) -> str:
    s = str(raw or "").strip()
    m = re.match(r"^\d{4}-(\d{2})-(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = re.match(r"^(\d{2}-\d{2})$", s)
    return m.group(1) if m else s


def extract_team_header(payload: dict[str, Any]) -> dict[str, Any] | None:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    header = data.get("teamHeader") if isinstance(data, dict) else None
    if not isinstance(header, dict):
        return None

    current = header.get("currentSeason") if isinstance(header.get("currentSeason"), dict) else {}
    cur_rec = current.get("seasonRecord") if isinstance(current.get("seasonRecord"), dict) else {}

    seasons: list[dict[str, Any]] = []
    for s in header.get("seasons") or []:
        if not isinstance(s, dict):
            continue
        rec = s.get("seasonRecord") if isinstance(s.get("seasonRecord"), dict) else {}
        seasons.append({
            "seasonId": str(s.get("seasonId") or ""),
            "internalId": str(s.get("internalId") or ""),
            "year": s.get("year"),
            "wins": rec.get("wins"),
            "losses": rec.get("losses"),
            "draws": rec.get("draws"),
        })

    return {
        "currentSeason": {
            "seasonId": str(current.get("seasonId") or ""),
            "internalId": str(current.get("internalId") or ""),
            "year": current.get("year"),
            "wins": cur_rec.get("wins"),
            "losses": cur_rec.get("losses"),
            "draws": cur_rec.get("draws"),
        },
        "seasons": seasons,
    }


def extract_games_if_present(
    payload: dict[str, Any],
    org_id: str,
    sport: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    recent: list[dict[str, Any]] = []
    upcoming: list[dict[str, Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return

        # Heuristic for schedule/game objects if a future GraphQL query includes them.
        if ("opponent" in node or "awayTeam" in node or "homeTeam" in node) and (
            "date" in node or "startDate" in node or "startsAt" in node
        ):
            team_a = str(node.get("awayTeam") or "Emmaus").strip()
            team_b = str(node.get("homeTeam") or node.get("opponent") or "").strip()
            date_str = _parse_mmdd(
                str(node.get("date") or node.get("startDate") or node.get("startsAt") or "")
            )
            score = str(node.get("score") or "").strip()
            entry = {
                "date": date_str,
                "teamA": team_a,
                "teamB": team_b,
                "venue": str(node.get("venue") or node.get("location") or ""),
                "source": "hudl",
                "orgId": org_id,
            }
            if re.search(r"\d+\s*[-–]\s*\d+", score):
                entry["score"] = score
                entry["status"] = str(node.get("status") or "FINAL")
                recent.append(entry)
            elif date_str:
                entry["time"] = str(node.get("time") or "TBD")
                upcoming.append(entry)

        for v in node.values():
            walk(v)

    walk(payload)
    if recent or upcoming:
        _ = sport
    return recent, upcoming


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest Hudl Fan GraphQL JSON into hudl_emmaus.json.")
    parser.add_argument("--input", type=Path, required=True, help="Path to captured Hudl JSON response")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--org-id", default="15851")
    parser.add_argument("--team-id", default="109322")
    parser.add_argument("--sport", default="Basketball - Boys")
    args = parser.parse_args()

    payload = _load_json(args.input)
    existing = _load_json(args.output)

    sports: dict[str, Any] = existing.get("sports") if isinstance(existing.get("sports"), dict) else {}
    bucket = sports.setdefault(args.sport, {"recentGames": [], "upcomingGames": []})

    header = extract_team_header(payload)
    if header:
        bucket["hudlTeamId"] = args.team_id
        bucket["hudlSeasonHeader"] = header

    recent, upcoming = extract_games_if_present(payload, args.org_id, args.sport)
    if recent:
        bucket["recentGames"] = recent
    if upcoming:
        bucket["upcomingGames"] = upcoming

    out = {
        "source": "hudl",
        "orgId": args.org_id,
        "school": "Emmaus High School",
        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "sports": sports,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(_dedupe_same_slot_upcoming(out), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {args.output} (sport={args.sport}, header={bool(header)}, recent={len(recent)}, upcoming={len(upcoming)})")



def _dedupe_same_slot_upcoming(payload: dict) -> dict:
    for bucket in (payload.get("sports") or {}).values():
        if not isinstance(bucket, dict) or not isinstance(bucket.get("upcomingGames"), list):
            continue
        by_slot = {}
        out_list = []
        for g in bucket["upcomingGames"]:
            if not isinstance(g, dict):
                continue
            d = str(g.get("date") or "").strip()
            t = str(g.get("time") or "").strip()
            if d and t and t.upper() != "TBD":
                sk = (d, t)
                prev = by_slot.get(sk)
                if prev is None:
                    by_slot[sk] = g
                    out_list.append(g)
                elif str(g.get("venue") or "").upper() == "VS" and str(prev.get("venue") or "").upper() != "VS":
                    out_list[out_list.index(prev)] = g
                    by_slot[sk] = g
            else:
                out_list.append(g)
        bucket["upcomingGames"] = out_list
    return payload

if __name__ == "__main__":
    main()
