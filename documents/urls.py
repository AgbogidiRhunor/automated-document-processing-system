from django.urls import path

from . import views

app_name = "documents"

urlpatterns = [
    path("", views.LibraryView.as_view(), name="library"),
    path("upload/", views.UploadView.as_view(), name="upload"),
    path("collections/", views.collections, name="collections"),
    path("collections/<int:pk>/delete/", views.collection_delete, name="collection_delete"),
    path("<uuid:pk>/", views.detail, name="detail"),
    path("<uuid:pk>/edit/", views.edit, name="edit"),
    path("<uuid:pk>/download/", views.download, name="download"),
    path("<uuid:pk>/preview/", views.preview, name="preview"),
    path("<uuid:pk>/export/<str:kind>/", views.export, name="export"),
    path("<uuid:pk>/delete/", views.delete, name="delete"),
    path("<uuid:pk>/reprocess/", views.reprocess, name="reprocess"),
]
