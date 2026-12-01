from django.urls import path

from .views import DashboardView, HomeView

app_name = "core"

urlpatterns = [
    path("", HomeView.as_view(), name="home"),
    path("tableau-de-bord/", DashboardView.as_view(), name="dashboard"),
]
