from django.urls import path

from . import views

urlpatterns = [
    path("assessments/", views.assessment_list, name="assessment_list"),
]
