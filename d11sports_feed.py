import re
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

SCOREBOARD_URL = "https://d11sports.com/category/scoreboard/"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; KeystoneSidelineBot/1.0)"}

GAME_CHUNK_RE = re.compile(
    r"([A-Za-z0-9 .&'()/-]+?\s+d\.\s+[A-Za-z0-9 .&'()/-]+?\s+\d+\s*[-–]\s*\d+(?:\s*\([^)]+\))?)",
    re.IGNORECASE,
)

SINGLE_GAME_RE = re.compile(
    r"^(?P<team_a>.+?)\s+d\.\s+(?P<team_b>.+?)\s+(?P<score>\d+\s*[-–]\s*\d+(?:\s*\([^)]+\))?)$",
    re.IGNORECASE,
)


def extract_d11sports_lines(text: str) -> list[str]:
    cleaned = " ".join(str(text or "").split())
    chunks = [m.group(1).strip() for m in GAME_CHUNK_RE.finditer(cleaned)]
    return chunks or [cleaned]


def is_valid_d11sports_game(team_a: str, team_b: str, score: str) -> bool:
    if not team_a or not team_b or not score:
        return False
    if len(team_a) > 65 or len(team_b) > 65:
        return False
    if re.search(r"\bd\.\s", team_a, re.IGNORECASE) or re.search(r"\bd\.\s", team_b, re.IGNORECASE):
        return False
    if re.search(r"\d+\s*[-–]\s*\d+", team_a) or re.search(r"\d+\s*[-–]\s*\d+", team_b):
        return False
    return True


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
            txt = " ".join(el.get_text(" ", strip=True).split())
            if not txt:
                continue

            sm = re.match(r"^([A-Za-z0-9 &/\-()]+):\s*(.+)$", txt)
            if sm and len(sm.group(1)) <= 32:
                current_sport = sm.group(1).strip()
                payload_text = sm.group(2).strip()
            else:
                payload_text = txt

            candidates = []
            for seg in re.split(r"\s*\|\s*|\s*;\s*", payload_text):
                candidates.extend(extract_d11sports_lines(seg))

            for entry in candidates:
                m = SINGLE_GAME_RE.match(entry)
                if not m:
                    continue
                team_a = " ".join(m.group("team_a").split()).strip()
                team_b = " ".join(m.group("team_b").split()).strip()
                score = re.sub(r"\s+", "", m.group("score"))

                if not is_valid_d11sports_game(team_a, team_b, score):
                    continue

                dedup_key = (date_label, current_sport.lower(), team_a.lower(), team_b.lower(), score)
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)

                games.append({
                    "date": date_label,
                    "sport": current_sport,
                    "result": "W",
                    "teamA": team_a,
                    "teamB": team_b,
                    "score": score,
                    "source": "d11sports",
                })
    return games
