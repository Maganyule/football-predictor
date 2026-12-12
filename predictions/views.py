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


def manifest(request):
    data = {
        "name": "Football Predictor",
        "short_name": "Predictor",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#0b1220",
        "theme_color": "#0b1220",
        "icons": [
            {
                "src": "/icon.svg",
                "sizes": "192x192 512x512",
                "type": "image/svg+xml",
                "purpose": "any",
            }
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


def icon(request):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
        '<rect width="512" height="512" rx="96" fill="#0b1220"/>'
        '<circle cx="256" cy="256" r="170" fill="#16a34a"/>'
        '<text x="256" y="300" font-size="140" font-family="Arial" '
        'font-weight="bold" text-anchor="middle" fill="#ffffff">FP</text>'
        "</svg>"
    )
    return HttpResponse(svg, content_type="image/svg+xml")
