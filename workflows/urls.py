from django.urls import path

from . import views

app_name = "workflows"

urlpatterns = [
    path("", views.workflow_list, name="list"),
    path("new/", views.workflow_create, name="create"),
    path("executions/<int:pk>/", views.execution_detail, name="execution"),
    path("<int:pk>/", views.workflow_detail, name="detail"),
    path("<int:pk>/edit/", views.workflow_edit, name="edit"),
    path("<int:pk>/toggle/", views.workflow_toggle, name="toggle"),
    path("<int:pk>/delete/", views.workflow_delete, name="delete"),
    path("<int:pk>/test/", views.workflow_test, name="test"),
]
