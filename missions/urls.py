from django.urls import path

from . import views

app_name = "missions"

urlpatterns = [
    path("publier/", views.MissionCreateView.as_view(), name="create"),
    path("mes-missions/", views.MyMissionsView.as_view(), name="mine"),
    path("<int:pk>/modifier/", views.MissionUpdateView.as_view(), name="update"),
    path("<int:pk>/annuler/", views.MissionCancelView.as_view(), name="cancel"),
]