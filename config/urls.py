"""Routes principales de Global Service Congo."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("compte/", include("accounts.urls")),
    path("lieux/", include("locations.urls")),
    path("missions/", include("missions.urls")),
    path("prestataires/", include("accounts.urls_public")),
    path("", include("core.urls")),
]

# En local uniquement : Django sert les images envoyées (en production, c'est Cloudinary)
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
