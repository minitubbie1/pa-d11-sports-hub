import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from bs4 import BeautifulSoup

GIMP_GIRLS_BB_URL = (
    "https://districtxi.gimpsoftware.com/Rankings/"
    "Basketball%20-%20GirlsXIRanking.html"
)
SPORT_KEY = "Basketball - Girls"


def fetch_gimp_html(url: str = GIMP_GIRLS_BB_URL) -> str:
    sep = "&" if "?" in url else "?"
    busted_url = f"{url}{sep}cb={int(time.time())}"
    req = Request(
        busted_url,
        headers={
            "User-Agent": "Mozilla/5.0 (KeystoneSideline-D11-Sync/1.0)",
            "Cache-Control": "no-cache",
        },
    )
    with urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse_gimp_recent_games(raw_html: str) -> list[dict]:
    soup = BeautifulSoup(raw_html, "html.parser")
    games: list[dict] = []

    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if not rows or "Recent Games" not in rows[0].get_text(" ", strip=True):
            continue
        for tr in rows[1:]:
            cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(cells) < 5:
                continue
            date_str, result_flag, team_a, team_b, score = [
                c.strip() for c in cells[:5]
            ]
            if not re.fullmatch(r"\d{2}-\d{2}", date_str):
                continue
            games.append(
                {
                    "date": date_str,
                    "result": result_flag,
                    "teamA": team_a,
                    "teamB": team_b,
                    "score": score,
                    "source": "gimp",
                }
            )
    return games


def _game_key(g: dict) -> tuple[str, str, str, str]:
    teams = sorted(
        [
            str(g.get("teamA", "")).strip().lower(),
            str(g.get("teamB", "")).strip().lower(),
        ]
    )
    return (
        str(g.get("date", "")).strip(),
        teams[0],
        teams[1],
        str(g.get("source", "")).strip().lower(),
    )


def resolve_data_json_path() -> Path:
    repo_root = Path(__file__).resolve().parents[1]
    candidates = [
        repo_root / "data" / "d11_data.json",
        Path.cwd() / "data" / "d11_data.json",
        Path(r"C:\Repos\pa-d11-sports-hub\data\d11_data.json"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def main() -> None:
    json_path = resolve_data_json_path()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    sport_obj = data.setdefault("sports", {}).setdefault(SPORT_KEY, {})
    existing = sport_obj.get("recentGames") or []

    merged_by_key = {_game_key(g): g for g in existing}
    gimp_games = parse_gimp_recent_games(fetch_gimp_html())
    for g in gimp_games:
        merged_by_key[_game_key(g)] = g

    merged = sorted(
        merged_by_key.values(),
        key=lambda g: str(g.get("date", "")),
        reverse=True,
    )
    sport_obj["recentGames"] = merged
    data["updatedAt"] = datetime.now(timezone.utc).isoformat()

    json_path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "json_path": str(json_path),
                "parsed_gimp_count": len(gimp_games),
                "merged_recent_count": len(merged),
                "gimp_12_29_count": sum(
                    1
                    for g in merged
                    if g.get("source") == "gimp" and g.get("date") == "12-29"
                ),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
