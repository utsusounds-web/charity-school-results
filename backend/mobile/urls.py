from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="teacher_home"),
    path("join/", views.register_teacher, name="teacher_join"),
    path("lesson/", views.lesson, name="teacher_lesson"),
    path("setup/", views.teacher_setup, name="teacher_setup"),
    path("sheets/", views.score_sheets, name="teacher_score_sheets"),
    path("sheets/class/<int:pk>/", views.score_sheet_class, name="teacher_score_sheet_class"),
    path("classes/", views.classes_view, name="teacher_classes"),
    path("class/", views.form_class_list, name="teacher_form_classes"),
    path("class/<int:pk>/", views.form_class_folder, name="teacher_class_folder"),
    path("class/<int:pk>/student/<int:student_pk>/", views.form_student_sheet, name="teacher_class_student"),
    path("class/<int:pk>/print/", views.form_class_print, name="teacher_class_print"),
    path("class/<int:pk>/student/<int:student_pk>/print/", views.form_student_print, name="teacher_student_print"),
    path("assistant/", views.assistant, name="teacher_assistant"),
    path("help/", views.help_page, name="teacher_help"),
    path("sheet/<int:pk>/", views.sheet_entry, name="teacher_sheet"),
    path("sheet/<int:pk>/import/", views.sheet_import, name="teacher_sheet_import"),
    path("pending/", views.pending, name="teacher_pending"),
    path("profile/", views.profile, name="teacher_profile"),
    path("offline/", views.offline, name="teacher_offline"),
    path("sw.js", views.service_worker, name="teacher_sw"),
    path("manifest.webmanifest", views.manifest, name="teacher_manifest"),
]
