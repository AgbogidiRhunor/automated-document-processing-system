from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from accounts.views import home
from analytics import views as analytics_views
from core.views import healthz

urlpatterns = [
    path("healthz/", healthz, name="healthz"),
    path(settings.ADMIN_URL, admin.site.urls),
    path("", home, name="home"),
    path("dashboard/", analytics_views.dashboard, name="dashboard"),
    path("", include("accounts.urls")),
    path("audit/", include("audit.urls")),
    path("documents/", include("documents.urls")),
    path("documents/", include("extraction.review_urls")),
    path("processing/", include("processing.urls")),
    path("classification/", include("classification.urls")),
    path("extraction/", include("extraction.urls")),
    path("workflows/", include("workflows.urls")),
    path("notifications/", include("notifications.urls")),
    path("analytics/", include("analytics.urls")),
]

handler403 = "core.views.permission_denied"
