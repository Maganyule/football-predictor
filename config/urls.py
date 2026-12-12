from django.urls import path, include

urlpatterns = [
    path("", include("predictions.urls")),
]
