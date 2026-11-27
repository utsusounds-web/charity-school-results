from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("school.urls")),
    path("", include("accounts.urls")),
    path("", include("students.urls")),
    path("", include("teachers.urls")),
    path("", include("academics.urls")),
    path("", include("assessments.urls")),
    path("", include("scoring.urls")),
    path("", include("reports.urls")),
    path("", include("analytics.urls")),
    path("", include("backups.urls")),
    path("", include("audit.urls")),
    path("api/", include("api.urls")),
    path("m/", include("mobile.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
