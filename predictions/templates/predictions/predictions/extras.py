import time
from datetime import datetime, timedelta, timezone

import requests
from django.conf import settings
from django.core.cache import cache

from . import services
from .services import FootballError

RELEGATION = {"PL": 3, "PD": 3, "SA": 3, "BL1": 2, "FL1": 2}


# ---------- League tables ----------

def fetch_standings(code):
    cache_key = "standings_" + code
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    key = settings.FOOTBALL_DATA_KEY
    if not key:
        raise FootballError(
            "API key is missing. Add FOOTBALL_DATA_KEY on your hosting site."
        )
    try:
        r = requests.get(
            services.API + "/competitions/" + code + "/standings",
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
    table = []
    for s in r.json().get("standings", []):
        if s.get("type") == "TOTAL":
            table = s.get("table", [])
            break
    rows = []
    for t in table:
        tm = t.get("team") or {}
        rows.append(
            {
                "pos": t.get("position"),
                "team": services.name_of(tm),
                "crest": tm.get("crest") or "",
                "played": t.get("playedGames") or 0,
                "won": t.get("won") or 0,
                "draw": t.get("draw") or 0,
                "lost": t.get("lost") or 0,
                "gf": t.get("goalsFor") or 0,
                "ga": t.get("goalsAgainst") or 0,
                "gd": t.get("goalDifference") or 0,
                "pts": t.get("points") or 0,
            }
        )
    cache.set(cache_key, rows, 3600)
    return rows


def table_from_matches(matches):
    finished, _ = services.split(matches)
    finished.sort(key=lambda m: m["utcDate"])
    teams = {}

    def row(tm):
        r = teams.get(tm["id"])
        if r is None:
            r = {
                "team": services.name_of(tm),
                "crest": tm.get("crest") or "",
                "played": 0, "won": 0, "draw": 0, "lost": 0,
                "gf": 0, "ga": 0, "pts": 0,
            }
            teams[tm["id"]] = r
        return r

    for m in finished:
        h = row(m["homeTeam"])
        a = row(m["awayTeam"])
        hg = m["score"]["fullTime"]["home"]
        ag = m["score"]["fullTime"]["away"]
        for r, gf, ga in ((h, hg, ag), (a, ag, hg)):
            r["played"] += 1
            r["gf"] += gf
            r["ga"] += ga
            if gf > ga:
                r["won"] += 1
                r["pts"] += 3
            elif gf == ga:
                r["draw"] += 1
                r["pts"] += 1
            else:
                r["lost"] += 1
    rows = list(teams.values())
    for r in rows:
        r["gd"] = r["gf"] - r["ga"]
    rows.sort(key=lambda r: (-r["pts"], -r["gd"], -r["gf"], r["team"]))
    for i, r in enumerate(rows, 1):
        r["pos"] = i
    return rows


def mark_zones(rows, code):
    n = len(rows)
    down = RELEGATION.get(code, 3)
    for r in rows:
        if r["pos"] <= 4:
            r["zone"] = "top"
        elif r["pos"] > n - down:
            r["zone"] = "down"
        else:
            r["zone"] = ""
    return rows


def get_table(code):
    try:
        rows = fetch_standings(code)
        if rows:
            return mark_zones(rows, code), "official"
    except FootballError:
        pass
    rows = table_from_matches(services.fetch_matches(code))
    return mark_zones(rows, code), "calculated"


# ---------- Match details ----------

def build(code):
    cached = cache.get("build_" + code)
    if cached is not None:
        return cached
    matches = services.fetch_matches(code)
    prev = services.previous_season(code, matches)
    cur_finished, upcoming = services.split(matches)
    prev_finished, _ = services.split(prev)
    finished = sorted(prev_finished + cur_finished, key=lambda m: m["utcDate"])
    model = services.new_model()
    for m in finished:
        services.update(
            model,
            m["homeTeam"]["id"],
            m["awayTeam"]["id"],
            m["score"]["fullTime"]["home"],
            m["score"]["fullTime"]["away"],
            services.when(m["utcDate"]),
        )
    out = {"model": model, "finished": finished, "upcoming": upcoming}
    cache.set("build_" + code, out, 1800)
    return out


def recent(finished, tid, n):
    out = []
    for m in reversed(finished):
        hid = m["homeTeam"]["id"]
        aid = m["awayTeam"]["id"]
        if tid not in (hid, aid):
            continue
        hg = m["score"]["fullTime"]["home"]
        ag = m["score"]["fullTime"]["away"]
        home = tid == hid
        gf, ga = (hg, ag) if home else (ag, hg)
        opp = m["awayTeam"] if home else m["homeTeam"]
        out.append(
            {
                "date": m["utcDate"],
                "opp": services.name_of(opp),
                "venue": "H" if home else "A",
                "score": str(gf) + "-" + str(ga),
                "res": "W" if gf > ga else ("D" if gf == ga else "L"),
                "gf": gf,
                "ga": ga,
            }
        )
        if len(out) >= n:
            break
    return out


def head_to_head(finished, hid, aid, n=5):
    rows = []
    won = drawn = lost = 0
    for m in reversed(finished):
        ids = {m["homeTeam"]["id"], m["awayTeam"]["id"]}
        if ids != {hid, aid}:
            continue
        hg = m["score"]["fullTime"]["home"]
        ag = m["score"]["fullTime"]["away"]
        mine = hg if m["homeTeam"]["id"] == hid else ag
        theirs = ag if m["homeTeam"]["id"] == hid else hg
        if mine > theirs:
            won += 1
        elif mine == theirs:
            drawn += 1
        else:
            lost += 1
        rows.append(
            {
                "date": m["utcDate"],
                "home": services.name_of(m["homeTeam"]),
                "away": services.name_of(m["awayTeam"]),
                "score": str(hg) + "-" + str(ag),
            }
        )
    return {"rows": rows[:n], "won": won, "drawn": drawn, "lost": lost, "total": len(rows)}


def _avg(rows, key):
    return round(sum(r[key] for r in rows) / len(rows), 1) if rows else 0


def match_detail(code, match_id):
    b = build(code)
    m = None
    for x in b["upcoming"]:
        if x.get("id") == match_id:
            m = x
            break
    if m is None:
        return None
    model = b["model"]
    finished = b["finished"]
    now = datetime.now(timezone.utc)
    hid = m["homeTeam"]["id"]
    aid = m["awayTeam"]["id"]
    probs = services.predict(model, hid, aid, now)
    lam_h, lam_a = probs[3], probs[4]

    ph = services.pmf(lam_h)
    pa = services.pmf(lam_a)
    cells = []
    total = 0.0
    for i in range(10):
        for j in range(10):
            p = ph[i] * pa[j] * services.tau(i, j, lam_h, lam_a)
            cells.append((p, i, j))
            total += p
    cells.sort(reverse=True)
    top_scores = [
        {"score": str(i) + "-" + str(j), "pct": round(100 * p / total, 1)}
        for p, i, j in cells[:6]
    ]
    over25 = sum(p for p, i, j in cells if i + j >= 3) / total
    btts = sum(p for p, i, j in cells if i >= 1 and j >= 1) / total

    code_pick, conf = services.best(probs)
    s_label, s_pct = services.safer(probs)
    home_recent = recent(finished, hid, 10)
    away_recent = recent(finished, aid, 10)
    return {
        "id": m.get("id"),
        "league": services.LEAGUES.get(code, code),
        "date": m["utcDate"],
        "home": services.name_of(m["homeTeam"]),
        "away": services.name_of(m["awayTeam"]),
        "home_crest": m["homeTeam"].get("crest") or "",
        "away_crest": m["awayTeam"].get("crest") or "",
        "p_home": round(probs[0] * 100),
        "p_draw": round(probs[1] * 100),
        "p_away": round(probs[2] * 100),
        "xg_home": round(lam_h, 1),
        "xg_away": round(lam_a, 1),
        "pick": services.LABELS[code_pick],
        "confidence": conf,
        "level": services.level_of(conf),
        "safer": s_label,
        "safer_pct": s_pct,
        "top_scores": top_scores,
        "over25": round(over25 * 100),
        "btts": round(btts * 100),
        "home_recent": home_recent[:5],
        "away_recent": away_recent[:5],
        "home_for": _avg(home_recent, "gf"),
        "home_against": _avg(home_recent, "ga"),
        "away_for": _avg(away_recent, "gf"),
        "away_against": _avg(away_recent, "ga"),
        "h2h": head_to_head(finished, hid, aid),
    }


# ---------- Top picks ----------

def top_picks(days=7, limit=40):
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=days)
    picks = []
    missing = []
    started = time.monotonic()
    for code, name in services.LEAGUES.items():
        if time.monotonic() - started > 12:
            missing.append(name)
            continue
        try:
            data = services.analyse(code)
        except FootballError:
            missing.append(name)
            continue
        for m in data["upcoming"]:
            if services.when(m["date"]) <= end:
                item = dict(m)
                item["league"] = name
                item["code"] = code
                picks.append(item)
    picks.sort(key=lambda m: (-m["confidence"], m["date"]))
    return picks[:limit], missing
