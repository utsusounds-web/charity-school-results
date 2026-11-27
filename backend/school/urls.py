from django.urls import path

from . import setup_views, views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("setup/", setup_views.setup_wizard, name="setup"),
    path("settings/", views.settings_view, name="settings"),
    path("grading/", views.grading_view, name="grading"),
    path("connect/", views.connect_view, name="connect"),
    path("qr.png", views.qr_png, name="qr"),
    path("health/", views.health, name="health"),
    path("schoolresult-ca.crt", views.ca_certificate, name="ca_certificate"),
    path("activity/", views.activity_view, name="activity"),
    path("help/", views.help_view, name="help"),
    path("branding/logo/", views.school_logo, name="school_logo"),
    path("media/<path:path>", views.media_file, name="media_file"),
    path("search/students/", views.students_quick_search, name="students_quick_search"),
]
