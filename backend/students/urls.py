from django.urls import path

from . import views

urlpatterns = [
    path("students/", views.student_list, name="student_list"),
    path("students/add/", views.student_create, name="student_add"),
    path("students/add-many/", views.student_bulk_create, name="student_bulk_create"),
    path("students/add-many/done/", views.student_bulk_done, name="student_bulk_done"),
    path("students/import/", views.import_students, name="student_import"),
    path("students/import/template/", views.import_template, name="student_import_template"),
    path("students/export/", views.export_students, name="student_export"),
    path("students/promote/", views.promote_students, name="student_promote"),
    path("students/<int:pk>/", views.student_detail, name="student_detail"),
    path("students/<int:pk>/edit/", views.student_edit, name="student_edit"),
]
