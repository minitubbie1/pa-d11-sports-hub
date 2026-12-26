def _parse_md_date(val):
    if not val:
        return None
    parts = str(val).strip().split("-")
    if len(parts) == 3 and all(x.isdigit() for x in parts):
        return int(parts[0]), int(parts[1]), int(parts[2])
    if len(parts) == 2 and all(x.isdigit() for x in parts):
        mo, da = int(parts[0]), int(parts[1])
        return (2025 if mo >= 8 else 2026), mo, da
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
