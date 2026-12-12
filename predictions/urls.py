from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("results/", views.results, name="results"),
    path("track/", views.track, name="track"),
    path("about/", views.about, name="about"),
    path("legal/", views.legal, name="legal"),
    path("manifest.json", views.manifest, name="manifest"),
    path("sw.js", views.service_worker, name="sw"),
    path("icon.svg", views.icon, name="icon"),
    path("icon-maskable.svg", views.icon_maskable, name="icon_maskable"),
]
