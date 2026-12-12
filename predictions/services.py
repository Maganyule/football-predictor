import math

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

K = 4  # smoothing: how much we trust the league average early on
MIN_MATCHES = 30  # matches needed before we start predicting
LABELS = {"H": "Home win", "D": "Draw", "A": "Away win"}


class FootballError(Exception):
    pass


def fetch_matches(code):
    key = settings.FOOTBALL_DATA_KEY
    if not key:
        raise FootballError(
            "API key is missing. Add FOOTBALL_DATA_KEY on your hosting site."
        )
    cache_key = "matches_" + code
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    try:
        r = requests.get(
            API + "/competitions/" + code + "/matches",
            headers={"X-Auth-Token": key},
            timeout=20,
        )
    except requests.RequestException:
        raise FootballError("Could not reach football-data.org. Try again soon.")
    if r.status_code == 429:
        raise FootballError("Too many requests. Wait one minute and refresh.")
    if r.status_code != 200:
        raise FootballError(
            "football-data.org returned error " + str(r.status_code) + "."
        )
    matches = r.json().get("matches", [])
    cache.set(cache_key, matches, 3600)
    return matches


def new_model():
    return {"n": 0, "hg": 0, "ag": 0, "teams": {}}


def team(model, tid):
    return model["teams"].setdefault(
        tid, {"hs": 0, "hc": 0, "hn": 0, "as": 0, "ac": 0, "an": 0}
    )


def update(model, hid, aid, hg, ag):
    h = team(model, hid)
    a = team(model, aid)
    h["hs"] += hg
    h["hc"] += ag
    h["hn"] += 1
    a["as"] += ag
    a["ac"] += hg
    a["an"] += 1
    model["n"] += 1
    model["hg"] += hg
    model["ag"] += ag


def poisson(k, lam):
    return math.exp(-lam) * lam ** k / math.factorial(k)


def predict(model, hid, aid):
    n = model["n"]
    if n == 0:
        return (1 / 3, 1 / 3, 1 / 3)
    avg_h = max(model["hg"] / n, 0.1)
    avg_a = max(model["ag"] / n, 0.1)
    h = team(model, hid)
    a = team(model, aid)
    h_scored = (h["hs"] + K * avg_h) / (h["hn"] + K)
    h_conc = (h["hc"] + K * avg_a) / (h["hn"] + K)
    a_scored = (a["as"] + K * avg_a) / (a["an"] + K)
    a_conc = (a["ac"] + K * avg_h) / (a["an"] + K)
    lam_h = h_scored * a_conc / avg_h
    lam_a = a_scored * h_conc / avg_a
    home = draw = away = 0.0
    for i in range(9):
        for j in range(9):
            p = poisson(i, lam_h) * poisson(j, lam_a)
            if i > j:
                home += p
            elif i == j:
                draw += p
            else:
                away += p
    total = home + draw + away
    return (home / total, draw / total, away / total)


def best(probs):
    idx = probs.index(max(probs))
    return "HDA"[idx], round(max(probs) * 100)


def name_of(t):
    return t.get("shortName") or t.get("name") or "TBD"


def analyse(code):
    matches = fetch_matches(code)
    finished, upcoming = [], []
    for m in matches:
        if m["homeTeam"].get("id") is None or m["awayTeam"].get("id") is None:
            continue
        ft = m["score"]["fullTime"]
        if m["status"] == "FINISHED" and ft["home"] is not None and ft["away"] is not None:
            finished.append(m)
        elif m["status"] in ("SCHEDULED", "TIMED"):
            upcoming.append(m)

    finished.sort(key=lambda m: m["utcDate"])
    upcoming.sort(key=lambda m: m["utcDate"])

    model = new_model()
    results = []
    for m in finished:
        hid = m["homeTeam"]["id"]
        aid = m["awayTeam"]["id"]
        hg = m["score"]["fullTime"]["home"]
        ag = m["score"]["fullTime"]["away"]
        if model["n"] >= MIN_MATCHES:
            probs = predict(model, hid, aid)
            code_pick, conf = best(probs)
            actual = "H" if hg > ag else ("A" if ag > hg else "D")
            results.append(
                {
                    "date": m["utcDate"],
                    "home": name_of(m["homeTeam"]),
                    "away": name_of(m["awayTeam"]),
                    "score": str(hg) + "-" + str(ag),
                    "pick": LABELS[code_pick],
                    "confidence": conf,
                    "correct": code_pick == actual,
                }
            )
        update(model, hid, aid, hg, ag)

    total = len(results)
    correct = sum(1 for r in results if r["correct"])
    summary = {
        "total": total,
        "correct": correct,
        "percent": round(100 * correct / total) if total else 0,
    }

    upcoming_out = []
    for m in upcoming[:20]:
        probs = predict(model, m["homeTeam"]["id"], m["awayTeam"]["id"])
        code_pick, conf = best(probs)
        upcoming_out.append(
            {
                "date": m["utcDate"],
                "home": name_of(m["homeTeam"]),
                "away": name_of(m["awayTeam"]),
                "p_home": round(probs[0] * 100),
                "p_draw": round(probs[1] * 100),
                "p_away": round(probs[2] * 100),
                "pick": LABELS[code_pick],
                "confidence": conf,
            }
        )

    return {
        "upcoming": upcoming_out,
        "results": list(reversed(results))[:40],
        "summary": summary,
  }
