from django.urls import path

from . import views

app_name = "processing"

urlpatterns = [
    path("history/", views.HistoryView.as_view(), name="history"),
    path("history/activity/", views.ActivityView.as_view(), name="activity"),
    path("jobs/<int:pk>/", views.job_detail, name="job_detail"),
    path("jobs/<int:pk>/retry/", views.retry, name="retry"),
    path("monitor/", views.MonitorView.as_view(), name="monitor"),
    path("reports/<int:pk>/", views.report_detail, name="report_detail"),
    path("reports/<int:pk>/download/", views.report_download, name="report_download"),
]
