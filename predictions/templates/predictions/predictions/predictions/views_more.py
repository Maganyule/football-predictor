from django.http import Http404
from django.shortcuts import render

from . import extras, services
from .views import _context, _league


def tables(request):
    league = _league(request)
    ctx = _context("tables", league)
    ctx["rows"] = []
    ctx["source"] = ""
    ctx["down"] = extras.RELEGATION.get(league, 3)
    try:
        ctx["rows"], ctx["source"] = extras.get_table(league)
    except services.FootballError as e:
        ctx["error"] = str(e)
    return render(request, "predictions/tables.html", ctx)


def match(request, code, match_id):
    if code not in services.LEAGUES:
        raise Http404()
    ctx = {"page": "upcoming", "league": code, "error": "", "m": None}
    try:
        ctx["m"] = extras.match_detail(code, match_id)
    except services.FootballError as e:
        ctx["error"] = str(e)
    return render(request, "predictions/match.html", ctx)


def top(request):
    picks, missing = extras.top_picks()
    ctx = {"page": "top", "matches": picks, "missing": missing}
    return render(request, "predictions/top.html", ctx)
