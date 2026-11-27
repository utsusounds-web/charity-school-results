from django.urls import path

from . import views

urlpatterns = [
    path("reports/", views.report_index, name="reports"),
    path("reports/remarks/", views.remarks, name="reports_remarks"),
    path("reports/class/<int:classroom_id>/pdf/", views.class_pdf, name="reports_class_pdf"),
    path("reports/<int:pk>/", views.report_preview, name="report_preview"),
    path("reports/<int:pk>/pdf/", views.report_pdf, name="report_pdf"),
]
