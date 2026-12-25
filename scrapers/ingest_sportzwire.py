#!/usr/bin/env python3
"""Ingest SportzWire Firestore Listen dumps into a provenance-tagged staging JSON."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
DEFAULT_INPUT = DATA_DIR / "sportzwire_channel.txt"
DEFAULT_OUTPUT = DATA_DIR / "sportzwire_staged.json"


def unwrap_listen_chunks(raw_text: str) -> list[Any]:
    text = raw_text.strip()
    if text.startswith("response"):
        text = text[len("response") :].strip()
    if text.startswith('"') and text.endswith('"'):
        try:
            text = json.loads(text)
        except json.JSONDecodeError:
            pass

    decoder = json.JSONDecoder()
    pos = 0
    n = len(text)
    chunks: list[Any] = []

    while pos < n:
        while pos < n and text[pos] in " \r\n\t":
            pos += 1
        if pos >= n:
            break
        m_len = re.match(r"(\d+)\s*", text[pos:])
        if m_len and (pos + m_len.end() < n) and text[pos + m_len.end()] == "[":
            pos += m_len.end()
        try:
            obj, end = decoder.raw_decode(text, pos)
            chunks.append(obj)
            pos = end
        except json.JSONDecodeError:
            nl = text.find("\n", pos)
            if nl == -1:
                break
            pos = nl + 1
    return chunks


def fs_val(field: dict[str, Any] | None) -> Any:
    if not isinstance(field, dict):
        return None
    if "stringValue" in field:
        return field["stringValue"]
    if "booleanValue" in field:
        return field["booleanValue"]
    if "integerValue" in field:
        return int(field["integerValue"])
    if "timestampValue" in field:
        return field["timestampValue"]
    if "arrayValue" in field:
        vals = (field["arrayValue"] or {}).get("values") or []
        return [fs_val(v) for v in vals]
    if "mapValue" in field:
        fmap = (field["mapValue"] or {}).get("fields") or {}
        return {k: fs_val(v) for k, v in fmap.items()}
    return None


def utc_iso_to_et(ts: str) -> tuple[str, str]:
    if not ts:
        return "", ""
    try:
        utc_dt = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        et_dt = utc_dt - dt.timedelta(hours=5)
        fmt = "%I:%M %p" if os.name == "nt" else "%-I:%M %p"
        return et_dt.strftime("%m-%d"), et_dt.strftime(fmt).lstrip("0")
    except ValueError:
        return "", ""


def sport_label(sport_id: str, gender: str) -> str:
    sid = (sport_id or "").strip().lower()
    g = (gender or "").strip().lower()
    if sid == "basketball":
        return "Basketball - Girls" if g == "girls" else "Basketball - Boys"
    if sid == "wrestling":
        return "Wrestling - Girls" if g == "girls" else "Wrestling - Boys"
    if sid == "football":
        return "Football"
    return f"{g.title()} {sid.title()}".strip() or "Other"


def ingest_dump(raw_text: str) -> dict[str, Any]:
    sports: dict[str, dict[str, list[dict[str, Any]]]] = {}
    stats = {"documents": 0, "finals": 0, "upcoming": 0, "skipped": 0}

    for chunk in unwrap_listen_chunks(raw_text):
        if not isinstance(chunk, list):
            continue
        for item in chunk:
            if not (isinstance(item, list) and len(item) >= 2 and isinstance(item[1], list)):
                continue
            for ev in item[1]:
                doc = ((ev or {}).get("documentChange") or {}).get("document")
                if not isinstance(doc, dict):
                    continue
                stats["documents"] += 1
                fields = doc.get("fields") or {}

                if fs_val(fields.get("hidden")) or fs_val(fields.get("unscoredHidden")):
                    stats["skipped"] += 1
                    continue

                away = fs_val(fields.get("away")) or {}
                home = fs_val(fields.get("home")) or {}
                team_a = str(away.get("name") or "").strip()
                team_b = str(home.get("name") or "").strip()
                if not team_a or not team_b or "@ tba" in team_a.lower() or "@ tba" in team_b.lower():
                    stats["skipped"] += 1
                    continue

                doc_name = str(doc.get("name") or "")
                doc_id = doc_name.rsplit("/", 1)[-1] if "/" in doc_name else doc_name
                ts = str(fs_val(fields.get("startsAt")) or fs_val(fields.get("boardAt")) or "")
                mmdd, time_et = utc_iso_to_et(ts)
                sport = sport_label(
                    str(fs_val(fields.get("sportId")) or ""),
                    str(fs_val(fields.get("gender")) or ""),
                )
                status = str(fs_val(fields.get("status")) or "").upper()
                venue = str(fs_val(fields.get("venue")) or fs_val(fields.get("siteVenue")) or "")
                sync_by = str(fs_val(fields.get("syncBy")) or "")
                verified_by = str(fs_val(fields.get("verifiedBy")) or "")
                site_id = str(fs_val(fields.get("siteId")) or "")

                bucket = sports.setdefault(sport, {"recentGames": [], "upcomingGames": []})
                score_a = str(away.get("score") or "").strip()
                score_b = str(home.get("score") or "").strip()

                provenance = {
                    "source": "sportzwire",
                    "sourceDoc": doc_id,
                    "sourceSiteId": site_id,
                    "syncBy": sync_by,
                    "verifiedBy": verified_by,
                    "updatedAt": str(fs_val(fields.get("updatedAt")) or doc.get("updateTime") or ""),
                }

                if "FINAL" in status and score_a.isdigit() and score_b.isdigit():
                    lines_a = away.get("lines") if isinstance(away.get("lines"), list) else []
                    lines_b = home.get("lines") if isinstance(home.get("lines"), list) else []
                    periods = (
                        [[a_p, b_p] for a_p, b_p in zip(lines_a, lines_b)]
                        if lines_a and lines_b and len(lines_a) == len(lines_b)
                        else []
                    )
                    bucket["recentGames"].append({
                        "date": mmdd,
                        "teamA": team_a,
                        "teamB": team_b,
                        "score": f"{score_a}-{score_b}",
                        "periods": periods,
                        "venue": venue,
                        "status": status,
                        **provenance,
                    })
                    stats["finals"] += 1
                else:
                    bucket["upcomingGames"].append({
                        "date": mmdd,
                        "teamA": team_a,
                        "teamB": team_b,
                        "time": time_et or "TBD",
                        "venue": venue,
                        "round": str(fs_val(fields.get("round")) or ""),
                        "status": status or "PREGAME",
                        **provenance,
                    })
                    stats["upcoming"] += 1

    return {
        "source": "sportzwire",
        "ingestedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "stats": stats,
        "sports": sports,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Stage SportzWire Firestore Listen dump.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    if not args.input.exists():
        raise SystemExit(f"Input dump not found: {args.input}")

    raw_text = args.input.read_text(encoding="utf-8", errors="replace")
    staged = ingest_dump(raw_text)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(staged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {args.output}: {staged['stats']}")


if __name__ == "__main__":
    main()
