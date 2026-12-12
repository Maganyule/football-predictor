import math
from collections import deque
from datetime import datetime, timezone

import requests
from django.conf import settings
from django.core.cache import cache

API = "https://api.football-data.org/v4"

LEAGUES = {
    "PL": "Premier League",
    "PD": "La Liga",
    "SA": "Serie A",
    "BL1": "Bundesliga",
    "FL1": "Ligue 1",
}

K = 5  # smoothing: how much we trust the league average early on
HALF_LIFE = 90.0  # days: a match this old counts half as much
RHO = -0.10  # draw fix: makes 0-0 and 1-1 a bit more likely
MIN_MATCHES = 30  # matches needed before we start predicting
LABELS = {"H": "Home win", "D": "Draw", "A": "Away win"}


class FootballError(Exception):
    pass


def fetch_matches(code, season=None):
    key = settings.FOOTBALL_DATA_KEY
    if not key:
        raise FootballError(
            "API key is missing. Add FOOTBALL_DATA_KEY on your hosting site."
        )
    cache_key = "matches_" + code + "_" + str(season)
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    url = API + "/competitions/" + code + "/matches"
    if season:
        url += "?season=" + str(season)
    try:
        r = requests.get(url, headers={"X-Auth-Token": key}, timeout=20)
    except requests.RequestException:
        raise FootballError("Could not reach football-data.org. Try again soon.")
    if r.status_code == 429:
        raise FootballError("Too many requests. Wait one minute and refresh.")
    if r.status_code != 200:
        raise FootballError(
            "football-data.org returned error " + str(r.status_code) + "."
        )
    matches = r.json().get("matches", [])
    cache.set(cache_key, matches, 86400 if season else 3600)
    return matches


def when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def new_model():
    return {"n": 0, "hg": 0, "ag": 0, "teams": {}}


def team(model, tid, now):
    t = model["teams"].get(tid)
    if t is None:
        t = {"gf": 0.0, "ga": 0.0, "gn": 0.0, "t": now, "form": deque(maxlen=5)}
        model["teams"][tid] = t
    days = (now - t["t"]).total_seconds() / 86400
    if days > 0:
        f = 0.5 ** (days / HALF_LIFE)
        t["gf"] *= f
        t["ga"] *= f
        t["gn"] *= f
        t["t"] = now
    return t


def update(model, hid, aid, hg, ag, now):
    h = team(model, hid, now)
    a = team(model, aid, now)
    h["gf"] += hg
    h["ga"] += ag
    h["gn"] += 1
    a["gf"] += ag
    a["ga"] += hg
    a["gn"] += 1
    h["form"].append("W" if hg > ag else ("D" if hg == ag else "L"))
    a["form"].append("W" if ag > hg else ("D" if hg == ag else "L"))
    model["n"] += 1
    model["hg"] += hg
    model["ag"] += ag


def pmf(lam, size=10):
    out = [math.exp(-lam)]
    for k in range(1, size):
        out.append(out[-1] * lam / k)
    return out


def tau(i, j, lh, la):
    if i == 0 and j == 0:
        return 1 - lh * la * RHO
    if i == 0 and j == 1:
        return 1 + lh * RHO
    if i == 1 and j == 0:
        return 1 + la * RHO
    if i == 1 and j == 1:
        return 1 - RHO
    return 1.0


def predict(model, hid, aid, now):
    n = model["n"]
    if n == 0:
        return (1 / 3, 1 / 3, 1 / 3, 1.3, 1.1)
    avg_h = max(model["hg"] / n, 0.2)
    avg_a = max(model["ag"] / n, 0.2)
    mu = (avg_h + avg_a) / 2
    h = team(model, hid, now)
    a = team(model, aid, now)

    def strength(t):
        att = ((t["gf"] + K * mu) / (t["gn"] + K)) / mu
        dfn = ((t["ga"] + K * mu) / (t["gn"] + K)) / mu
        return att, dfn

    h_att, h_def = strength(h)
    a_att, a_def = strength(a)
    lam_h = min(max(avg_h * h_att * a_def, 0.2), 4.5)
    lam_a = min(max(avg_a * a_att * h_def, 0.2), 4.5)

    ph = pmf(lam_h)
    pa = pmf(lam_a)
    home = draw = away = 0.0
    for i in range(10):
        for j in range(10):
            p = ph[i] * pa[j] * tau(i, j, lam_h, lam_a)
            if i > j:
                home += p
            elif i == j:
                draw += p
            else:
                away += p
    total = home + draw + away
    return (home / total, draw / total, away / total, lam_h, lam_a)


def best(probs):
    three = probs[:3]
    idx = three.index(max(three))
    return "HDA"[idx], round(max(three) * 100)


def level_of(conf):
    if conf >= 55:
        return "high"
    if conf >= 45:
        return "mid"
    return "low"


def safer(probs):
    if probs[0] >= probs[2]:
        return "Home or Draw", round((probs[0] + probs[1]) * 100)
    return "Draw or Away", round((probs[1] + probs[2]) * 100)


def name_of(t):
    return t.get("shortName") or t.get("name") or "TBD"


def split(matches):
    finished, upcoming = [], []
    for m in matches:
        if m["homeTeam"].get("id") is None or m["awayTeam"].get("id") is None:
            continue
        ft = m["score"]["fullTime"]
        if m["status"] == "FINISHED" and ft["home"] is not None and ft["away"] is not None:
            finished.append(m)
        elif m["status"] in ("SCHEDULED", "TIMED"):
            upcoming.append(m)
    return finished, upcoming


def previous_season(code, matches):
    year = None
    for m in matches:
        start = (m.get("season") or {}).get("startDate")
        if start:
            year = int(start[:4]) - 1
            break
    if year is None:
        return []
    try:
        return fetch_matches(code, year)
    except FootballError:
        # Not allowed or busy: skip last season and try again in 10 minutes
        cache.set("matches_" + code + "_" + str(year), [], 600)
        return []


def analyse(code):
    cached = cache.get("analysis_" + code)
    if cached is not None:
        return cached
    data = _analyse(code)
    cache.set("analysis_" + code, data, 1800)
    return data


def _analyse(code):
    matches = fetch_matches(code)
    prev = previous_season(code, matches)

    cur_finished, upcoming = split(matches)
    prev_finished, _ = split(prev)

    rows = [(m, False) for m in prev_finished] + [(m, True) for m in cur_finished]
    rows.sort(key=lambda r: r[0]["utcDate"])
    upcoming.sort(key=lambda m: m["utcDate"])

    model = new_model()
    results = []
    home_wins = 0
    for m, is_current in rows:
        t = when(m["utcDate"])
        hid = m["homeTeam"]["id"]
        aid = m["awayTeam"]["id"]
        hg = m["score"]["fullTime"]["home"]
        ag = m["score"]["fullTime"]["away"]
        if is_current and model["n"] >= MIN_MATCHES:
            probs = predict(model, hid, aid, t)
            code_pick, conf = best(probs)
            actual = "H" if hg > ag else ("A" if ag > hg else "D")
            if actual == "H":
                home_wins += 1
            results.append(
                {
                    "date": m["utcDate"],
                    "home": name_of(m["homeTeam"]),
                    "away": name_of(m["awayTeam"]),
                    "score": str(hg) + "-" + str(ag),
                    "pick": LABELS[code_pick],
                    "pick_code": code_pick,
                    "actual": actual,
                    "confidence": conf,
                    "level": level_of(conf),
                    "correct": code_pick == actual,
                }
            )
        update(model, hid, aid, hg, ag, t)

    total = len(results)
    correct = sum(1 for r in results if r["correct"])
    summary = {
        "total": total,
        "correct": correct,
        "percent": round(100 * correct / total) if total else 0,
        "baseline": round(100 * home_wins / total) if total else 0,
        "last_season": len(prev_finished) > 0,
    }

    now = datetime.now(timezone.utc)
    upcoming_out = []
    for m in upcoming[:40]:
        hid = m["homeTeam"]["id"]
        aid = m["awayTeam"]["id"]
        probs = predict(model, hid, aid, now)
        code_pick, conf = best(probs)
        s_label, s_pct = safer(probs)
        upcoming_out.append(
            {
                "id": m.get("id"),
                "date": m["utcDate"],
                "home": name_of(m["homeTeam"]),
                "away": name_of(m["awayTeam"]),
                "home_crest": m["homeTeam"].get("crest") or "",
                "away_crest": m["awayTeam"].get("crest") or "",
                "home_form": "".join(team(model, hid, now)["form"]),
                "away_form": "".join(team(model, aid, now)["form"]),
                "p_home": round(probs[0] * 100),
                "p_draw": round(probs[1] * 100),
                "p_away": round(probs[2] * 100),
                "xg_home": round(probs[3], 1),
                "xg_away": round(probs[4], 1),
                "pick": LABELS[code_pick],
                "confidence": conf,
                "level": level_of(conf),
                "safer": s_label,
                "safer_pct": s_pct,
            }
        )

    return {
        "upcoming": upcoming_out,
        "results": list(reversed(results))[:150],
        "all_results": results,
        "summary": summary,
    }


def _group(rows):
    n = len(rows)
    c = sum(1 for r in rows if r["correct"])
    return {
        "n": n,
        "correct": c,
        "percent": round(100 * c / n) if n else 0,
        "avg_conf": round(sum(r["confidence"] for r in rows) / n) if n else 0,
    }


def track_stats(results):
    total = len(results)
    correct = sum(1 for r in results if r["correct"])
    home_wins = sum(1 for r in results if r["actual"] == "H")
    levels = [("Strong", "high"), ("Medium", "mid"), ("Close call", "low")]
    picks = [("Home win", "H"), ("Draw", "D"), ("Away win", "A")]
    return {
        "total": total,
        "correct": correct,
        "percent": round(100 * correct / total) if total else 0,
        "baseline": round(100 * home_wins / total) if total else 0,
        "by_level": [
            dict(_group([r for r in results if r["level"] == key]), label=label)
            for label, key in levels
        ],
        "by_pick": [
            dict(_group([r for r in results if r["pick_code"] == key]), label=label)
            for label, key in picks
        ],
    }
