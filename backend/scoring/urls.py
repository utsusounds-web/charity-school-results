from django.urls import path

from . import views

urlpatterns = [
    path("score-sheets/", views.monitor, name="sheet_monitor"),
    path("score-sheets/generate/", views.generate_sheets, name="sheet_generate"),
    path("score-sheets/<int:pk>/export/", views.export_sheet, name="sheet_export"),
    path("score-sheets/<int:pk>/record-sheet.pdf", views.record_sheet_pdf, name="sheet_record_pdf"),
    path("results/", views.review_list, name="result_review"),
    path("results/publish/", views.publish_results, name="results_publish"),
    path("results/<int:pk>/", views.review_detail, name="result_detail"),
    path("results/<int:pk>/action/", views.sheet_action, name="sheet_action"),
]
