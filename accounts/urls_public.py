"""Pages publiques des prestataires (montées sur /prestataires/ dans config/urls.py)."""
from django.urls import path

from . import views

app_name = "profiles"

urlpatterns = [
    path("<int:pk>/", views.PublicProfileView.as_view(), name="detail"),
]
