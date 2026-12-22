from django.urls import path

from . import review_views as views

app_name = "review"

urlpatterns = [
    path("<uuid:pk>/results/", views.results, name="results"),
    path("<uuid:pk>/results/save/", views.save, name="save"),
    path("<uuid:pk>/results/confirm/", views.confirm, name="confirm"),
    path("<uuid:pk>/results/reextract/", views.reextract, name="reextract"),
]
