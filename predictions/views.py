import os
import time

from django.http import HttpResponse, JsonResponse
from django.shortcuts import render

from . import services


def _league(request):
    code = request.GET.get("league", "PL")
    return code if code in services.LEAGUES else "PL"


def _context(page, league):
    return {
        "page": page,
        "league": league,
        "leagues": list(services.LEAGUES.items()),
        "error": "",
    }


def index(request):
    league = _league(request)
    ctx = _context("upcoming", league)
    ctx["matches"] = []
    try:
        ctx["matches"] = services.analyse(league)["upcoming"]
    except services.FootballError as e:
        ctx["error"] = str(e)
    return render(request, "predictions/index.html", ctx)


def results(request):
    league = _league(request)
    ctx = _context("results", league)
    ctx["rows"] = []
    ctx["summary"] = {"total": 0, "correct": 0, "percent": 0}
    try:
        data = services.analyse(league)
        ctx["rows"] = data["results"]
        ctx["summary"] = data["summary"]
    except services.FootballError as e:
        ctx["error"] = str(e)
    return render(request, "predictions/results.html", ctx)


def track(request):
    league = request.GET.get("league", "PL")
    if league != "ALL" and league not in services.LEAGUES:
        league = "PL"
    ctx = {
        "page": "track",
        "league": league,
        "leagues": [("ALL", "All leagues")] + list(services.LEAGUES.items()),
        "multi": league == "ALL",
        "error": "",
        "missing": [],
        "loaded": 0,
        "stats": None,
    }
    codes = list(services.LEAGUES) if league == "ALL" else [league]
    collected = []
    last_error = ""
    started = time.monotonic()
    for code in codes:
        if time.monotonic() - started > 12:
            ctx["missing"].append(services.LEAGUES[code])
            continue
        try:
            collected.extend(services.analyse(code)["all_results"])
            ctx["loaded"] += 1
        except services.FootballError as e:
            ctx["missing"].append(services.LEAGUES[code])
            last_error = str(e)
    if collected:
        ctx["stats"] = services.track_stats(collected)
    elif last_error:
        ctx["error"] = last_error
    return render(request, "predictions/track.html", ctx)


def about(request):
    return render(request, "predictions/about.html", {"page": "about"})


def legal(request):
    ctx = {"page": "legal", "contact": os.environ.get("CONTACT_EMAIL", "")}
    return render(request, "predictions/legal.html", ctx)


def manifest(request):
    data = {
        "name": "Football Predictor",
        "short_name": "Predictor",
        "description": "Football match predictions with an honest track record.",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#0b1220",
        "theme_color": "#0b1220",
        "icons": [
            {
                "src": "/icon.svg",
                "sizes": "192x192 512x512",
                "type": "image/svg+xml",
                "purpose": "any",
            },
            {
                "src": "/icon-maskable.svg",
                "sizes": "192x192 512x512",
                "type": "image/svg+xml",
                "purpose": "maskable",
            },
        ],
        "shortcuts": [
            {"name": "Results", "url": "/results/"},
            {"name": "Track record", "url": "/track/"},
        ],
    }
    return JsonResponse(data, content_type="application/manifest+json")


def service_worker(request):
    js = """
const CACHE = "fp-v1";
self.addEventListener("install", (e) => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(clients.claim()));
self.addEventListener("fetch", (e) => {
  if (e.request.method !== "GET") return;
  e.respondWith(
    fetch(e.request)
      .then((r) => {
        const copy = r.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copy));
        return r;
      })
      .catch(() => caches.match(e.request))
  );
});
"""
    return HttpResponse(js, content_type="application/javascript")


def _logo(radius):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
        '<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#12233f"/><stop offset="1" stop-color="#0b1220"/>'
        "</linearGradient></defs>"
        '<rect width="512" height="512" rx="' + str(radius) + '" fill="url(#bg)"/>'
        '<circle cx="256" cy="256" r="168" fill="none" stroke="#22c55e" stroke-width="14"/>'
        '<circle cx="256" cy="256" r="128" fill="#ffffff"/>'
        '<polygon points="256,208 301.7,241.2 284.2,294.8 227.8,294.8 210.3,241.2" fill="#0b1220"/>'
        '<g stroke="#0b1220" stroke-width="10" stroke-linecap="round">'
        '<line x1="256" y1="208" x2="256" y2="136"/>'
        '<line x1="301.7" y1="241.2" x2="370" y2="219"/>'
        '<line x1="284.2" y1="294.8" x2="326" y2="353"/>'
        '<line x1="227.8" y1="294.8" x2="186" y2="353"/>'
        '<line x1="210.3" y1="241.2" x2="142" y2="219"/>'
        "</g></svg>"
    )
    return HttpResponse(svg, content_type="image/svg+xml")


def icon(request):
    return _logo(112)


def icon_maskable(request):
    return _logo(0)
