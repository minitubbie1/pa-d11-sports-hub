import json
import os
import re
import time
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

INDEX_URL = "https://powerranking.gimpsoftware.com/DistrictXISchedulePage.html"
OUTPUT_DIR = os.environ.get("OUTPUT_DIR", "data")
OUTPUT_FILE = os.path.join(OUTPUT_DIR, "d11_data.json")
HEADERS = {
    "User-Agent": "KeystoneSideline-D11Aggregator/1.0 (+https://keystonesideline.com)"
}

TEAM_ALIASES = {
    "allentown central catholic": "Allentown Central Catholic",
    "central catholic": "Allentown Central Catholic",
    "acchs": "Allentown Central Catholic",
    "cchs": "Allentown Central Catholic",
    "east stroudsburg - south": "East Stroudsburg South",
    "east stroudsburg - north": "East Stroudsburg North",
    "wilson area (11)": "Wilson Area",
    "bethlehem catholic": "Bethlehem Catholic",
    "becahi": "Bethlehem Catholic",
}

LEAGUE_NAMES = {
    "Eastern Pa Conference",
    "Schuylkill League",
    "Colonial League",
    "Independent",
}


def normalize_team(raw: str) -> str:
    cleaned = re.sub(r"\s+", " ", raw or "").strip()
    cleaned = re.sub(r"\s*\(\d+-\d+(?:-\d+)?\)\s*$", "", cleaned)
    return TEAM_ALIASES.get(cleaned.lower(), cleaned)


def _clean_int(text: str) -> int:
    m = re.search(r"-?\d+", text or "")
    return int(m.group(0)) if m else 0


def _clean_float(text: str) -> float:
    m = re.search(r"\d+(?:\.\d+)?", text or "")
    return float(m.group(0)) if m else 0.0


def fetch_html(url: str) -> str:
    resp = requests.get(url, headers=HEADERS, timeout=25)
    resp.raise_for_status()
    return resp.text


def discover_sport_links() -> list[dict]:
    soup = BeautifulSoup(fetch_html(INDEX_URL), "lxml")
    sports, seen = [], set()
    for a in soup.find_all("a", href=True):
        name = re.sub(r"\s+", " ", a.get_text()).strip()
        href = urljoin(INDEX_URL, a["href"])
        if not name or href in seen or href == INDEX_URL:
            continue
        if "powerranking.gimpsoftware.com" not in href:
            continue
        seen.add(href)
        sports.append({"sport": name, "url": href})
    return sports


def parse_district11_html(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")

    h2 = soup.find("h2")
    h3 = soup.find("h3")
    as_of = h2.get_text(" ", strip=True) if h2 else None
    eligibility = h3.get_text(" ", strip=True) if h3 else None

    classifications = {}
    for tbl in soup.find_all("table", attrs={"name": re.compile(r"^a+$")}):
        rows = tbl.find_all("tr", recursive=False)
        if not rows:
            continue
        header_cells = [c.get_text(" ", strip=True) for c in rows[0].find_all(["td", "th"])]
        classification = header_cells[0] if header_cells else tbl.get("name")
        entries = []
        for tr in rows[1:]:
            tds = tr.find_all("td", recursive=False)
            if len(tds) < 9:
                continue
            link = tds[1].find("a")
            raw_school = link.get_text(strip=True) if link else tds[1].get_text(" ", strip=True)
            bg = (tr.get("bgcolor") or "").strip().lower()
            entries.append({
                "rank": _clean_int(tds[0].get_text()),
                "school": normalize_team(raw_school),
                "w": _clean_int(tds[2].get_text()),
                "l": _clean_int(tds[3].get_text()),
                "t": _clean_int(tds[4].get_text()),
                "rating": _clean_float(tds[5].get_text()),
                "twp": _clean_float(tds[6].get_text()),
                "owp": _clean_float(tds[7].get_text()),
                "gamesScheduledLeft": tds[8].get_text(" ", strip=True),
                "playoffCutoff": bg == "#00ff33",
                "scheduleHref": link.get("xhref") if link else None,
            })
        classifications[classification] = entries

    recent_games, upcoming_games, leagues = [], [], {}
    for tbl in soup.find_all("table"):
        banner = tbl.find("td", attrs={"colspan": "5"})
        if not banner:
            continue
        title = banner.get_text(" ", strip=True)
        if title == "Recent Games":
            for tr in tbl.find_all("tr", recursive=False)[1:]:
                tds = [c.get_text(" ", strip=True) for c in tr.find_all("td", recursive=False)]
                if len(tds) == 5:
                    recent_games.append({
                        "date": tds[0],
                        "result": tds[1],
                        "teamA": normalize_team(tds[2]),
                        "teamB": normalize_team(tds[3]),
                        "score": tds[4],
                    })
        elif title.startswith("Upcoming Games"):
            for tr in tbl.find_all("tr", recursive=False)[1:]:
                tds = [c.get_text(" ", strip=True) for c in tr.find_all("td", recursive=False)]
                if len(tds) >= 2:
                    upcoming_games.append({"raw": tds})
        elif title in LEAGUE_NAMES:
            standings = []
            for tr in tbl.find_all("tr", recursive=False)[1:]:
                tds = [c.get_text(" ", strip=True) for c in tr.find_all("td", recursive=False)]
                if len(tds) >= 4:
                    standings.append({
                        "school": normalize_team(tds[0]),
                        "w": _clean_int(tds[1]),
                        "l": _clean_int(tds[2]),
                        "t": _clean_int(tds[3]),
                    })
            leagues[title] = standings

    return {
        "asOf": as_of,
        "eligibility": eligibility,
        "classifications": classifications,
        "recentGames": recent_games,
        "upcomingGames": upcoming_games,
        "leagues": leagues,
    }


def run_sync():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    sports = discover_sport_links()
    print(f"Found {len(sports)} sport links on DistrictXISchedulePage.html")

    data = {}
    for s in sports:
        try:
            parsed = parse_district11_html(fetch_html(s["url"]))
            parsed["sourceUrl"] = s["url"]
            data[s["sport"]] = parsed
            print(f"  - {s['sport']}: {len(parsed['classifications'])} classes, {len(parsed['recentGames'])} recent games")
        except Exception as exc:
            print(f"  [WARN] {s['sport']} ({s['url']}): {exc}")
        time.sleep(0.5)

    payload = {
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "source": INDEX_URL,
        "sports": data,
    }
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    print(f"Saved {OUTPUT_FILE}")


if __name__ == "__main__":
    run_sync()
