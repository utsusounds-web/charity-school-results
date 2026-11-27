from django.urls import path

from . import views

urlpatterns = [
    path("teachers/", views.teacher_list, name="teacher_list"),
    path("teachers/add/", views.teacher_create, name="teacher_add"),
    path("teachers/add-many/", views.teacher_bulk_create, name="teacher_bulk_create"),
    path("teachers/add-many/done/", views.teacher_bulk_done, name="teacher_bulk_done"),
    path("teachers/add-many/credentials.xlsx", views.teacher_credentials_file, name="teacher_credentials_file"),
    path("teachers/import/", views.teacher_import, name="teacher_import"),
    path("teachers/import/template/", views.teacher_import_template, name="teacher_import_template"),
    path("teachers/<int:pk>/edit/", views.teacher_edit, name="teacher_edit"),
    path("teachers/<int:pk>/password/", views.teacher_reset_password, name="teacher_password"),
]
