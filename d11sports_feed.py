import re
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

SCOREBOARD_URL = "https://d11sports.com/category/scoreboard/"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; KeystoneSidelineBot/1.0)"}

LINE_RE = re.compile(
    r"^(?P<team_a>.+?)\s+d\.\s+(?P<team_b>.+?)\s+(?P<score>\d+\s*[-–]\s*\d+(?:\s*\([^)]+\))?)$",
    re.IGNORECASE,
)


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
                entries = [sm.group(2).strip()]
            else:
                entries = [part.strip() for part in re.split(r"\s{2,}|\s*\|\s*", txt)]

            for entry in entries:
                m = LINE_RE.match(entry)
                if m:
                    games.append({
                        "date": date_label,
                        "sport": current_sport,
                        "result": "W",
                        "teamA": m.group("team_a").strip(),
                        "teamB": m.group("team_b").strip(),
                        "score": re.sub(r"\s+", "", m.group("score")),
                        "source": "d11sports",
                        "recapUrl": url,
                    })
    return games
