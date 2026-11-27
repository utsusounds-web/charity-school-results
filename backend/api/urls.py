from django.urls import path

from . import views

urlpatterns = [
    path("session/", views.session_info, name="api_session"),
    path("assignments/", views.assignments, name="api_assignments"),
    path("sheets/<int:pk>/", views.sheet_detail, name="api_sheet"),
    path("sheets/<int:pk>/state/", views.sheet_state, name="api_sheet_state"),
    path("sheets/<int:pk>/save/", views.sheet_save, name="api_sheet_save"),
    path("sheets/<int:pk>/submit/", views.sheet_submit, name="api_sheet_submit"),
]
