import re
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

SCOREBOARD_URL = "https://d11sports.com/category/scoreboard/"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; KeystoneSidelineBot/1.0)"}

GAME_MATCH_RE = re.compile(
    r"(?:^|[;,|]|\d+\s*[-–]\s*\d+(?:\s*\([^)]+\))?)\s*"
    r"(?P<team_a>[A-Za-z0-9 .&'()/-]{2,50}?)\s+d\.\s+"
    r"(?P<team_b>[A-Za-z0-9 .&'()/-]{2,50}?)\s+"
    r"(?P<score>\d+\s*[-–]\s*\d+(?:\s*\([^)]+\))?)",
    re.IGNORECASE,
)


def is_valid_d11sports_game(team_a: str, team_b: str, score: str) -> bool:
    if not team_a or not team_b or not score:
        return False
    if len(team_a) > 65 or len(team_b) > 65:
        return False
    if re.search(r"\bd\.\s", team_a, re.IGNORECASE) or re.search(r"\bd\.\s", team_b, re.IGNORECASE):
        return False
    if re.search(r"\d+\s*[-–]\s*\d+", team_a) or re.search(r"\d+\s*[-–]\s*\d+", team_b):
        return False
    if re.search(r"\b(vs\.?|at)\b|@", team_a, re.IGNORECASE) or re.search(r"\b(vs\.?|at)\b|@", team_b, re.IGNORECASE):
        return False
    return True


def extract_d11sports_games(text: str, date_label: str, sport_name: str) -> list[dict]:
    cleaned = " ".join(str(text or "").split())
    if not cleaned or " d. " not in cleaned.lower():
        return []

    found = []
    for m in GAME_MATCH_RE.finditer(cleaned):
        team_a = " ".join(m.group("team_a").split()).strip(" ,;-")
        team_b = " ".join(m.group("team_b").split()).strip(" ,;-")
        score = re.sub(r"\s+", "", m.group("score"))

        if not is_valid_d11sports_game(team_a, team_b, score):
            continue

        found.append({
            "date": date_label,
            "sport": sport_name,
            "result": "W",
            "teamA": team_a,
            "teamB": team_b,
            "score": score,
            "source": "d11sports",
        })
    return found


def fetch_d11sports_finals(limit_posts: int = 5) -> list[dict]:
    resp = requests.get(SCOREBOARD_URL, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    post_links = []
    for a in soup.select("a[href]"):
        href = urljoin(SCOREBOARD_URL, a["href"])
        if "daily-scoreboard-results" in href and href not in post_links:
            post_links.append(href)
        if len(post_links) >= limit_posts:
            break

    games = []
    seen = set()

    for url in post_links:
        p_resp = requests.get(url, headers=HEADERS, timeout=20)
        p_resp.raise_for_status()
        psoup = BeautifulSoup(p_resp.text, "html.parser")

        title = psoup.get_text(" ", strip=True)
        dm = re.search(r"([A-Za-z]+ \d{1,2}, \d{4})", title)
        date_label = dm.group(1) if dm else ""

        current_sport = "General"
        for el in psoup.select("h2, h3, h4, p, li"):
            if el.name == "li" and el.find("p") is not None:
                continue

            txt = " ".join(el.get_text(" ", strip=True).split())
            if not txt:
                continue

            sm = re.match(r"^([A-Za-z0-9 &/\-()]+):\s*(.+)$", txt)
            if sm and len(sm.group(1)) <= 32:
                current_sport = sm.group(1).strip()
                payload_text = sm.group(2).strip()
            else:
                payload_text = txt

            for entry in extract_d11sports_games(payload_text, date_label, current_sport):
                dedup_key = (
                    entry["date"],
                    entry["sport"].lower(),
                    entry["teamA"].lower(),
                    entry["teamB"].lower(),
                    entry["score"],
                )
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)
                games.append(entry)
    return games
