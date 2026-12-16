from django.urls import path

from . import views

urlpatterns = [
    path("academics/sessions/", views.sessions_view, name="academic_sessions"),
    path("academics/classes/", views.classes_view, name="academic_classes"),
    path("academics/subjects/", views.subjects_view, name="academic_subjects"),
    path("academics/houses/", views.houses_view, name="academic_houses"),
    path("academics/assignments/", views.assignments_view, name="teacher_assignments"),
]
