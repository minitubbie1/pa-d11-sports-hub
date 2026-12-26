HUDL_EMMAUS_PATH = DATA_DIR / "hudl_emmaus.json"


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
                # Only overwrite score if Hudl actually has one; otherwise keep fallback score.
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

        # Hudl upcoming games replace conflicting non-manual entries for the same matchup.
        upcoming = sp.setdefault("upcomingGames", [])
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
