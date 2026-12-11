from django.urls import path, re_path

from api import spa, views

urlpatterns = [
    path("api/health", views.health, name="health"),
    path("api/geocode", views.geocode, name="geocode"),
    path("api/trip-plan", views.trip_plan, name="trip-plan"),
    path("api/heatmap", views.heatmap, name="heatmap"),
    # Everything else is the single-page app (its assets are served by WhiteNoise).
    re_path(r"^(?!api/).*$", spa.index, name="spa"),
]
