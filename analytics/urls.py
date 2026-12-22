from django.urls import path

from . import views

app_name = "analytics"

urlpatterns = [
    path("", views.report, name="report"),
    path("export/<str:fmt>/", views.export, name="export"),
    path("admin/", views.admin_dashboard, name="admin_dashboard"),
    path("admin/export/<str:fmt>/", views.admin_export, name="admin_export"),
]
