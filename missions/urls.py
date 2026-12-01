from django.urls import path

from . import views

app_name = "missions"

urlpatterns = [
    path("", views.MissionListView.as_view(), name="list"),
    path("<int:pk>/", views.MissionDetailView.as_view(), name="detail"),
    path("publier/", views.MissionCreateView.as_view(), name="create"),
    path("mes-missions/", views.MyMissionsView.as_view(), name="mine"),
    path("<int:pk>/modifier/", views.MissionUpdateView.as_view(), name="update"),
    path("<int:pk>/annuler/", views.MissionCancelView.as_view(), name="cancel"),
    path("<int:pk>/candidater/", views.ApplicationCreateView.as_view(), name="apply"),
    path("mes-candidatures/", views.MyApplicationsView.as_view(), name="my_applications"),
    path("candidatures/<int:pk>/retirer/", views.ApplicationWithdrawView.as_view(), name="withdraw"),
]