from django.urls import path

from .views import SchoolLoginView, SchoolLogoutView

urlpatterns = [
    path("login/", SchoolLoginView.as_view(), name="login"),
    path("logout/", SchoolLogoutView.as_view(), name="logout"),
]
