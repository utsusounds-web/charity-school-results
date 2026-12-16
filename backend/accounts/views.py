from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth import login, logout
from django.shortcuts import redirect, render
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_protect

from audit.services import log

from .forms import LoginForm


def _is_teacher(user):
    return user.role == "TEACHER" or getattr(user, "teacher_profile", None) is not None


def _needs_lesson(user):
    return _is_teacher(user) and not getattr(user, "onboarding_completed_at", None)


def _safe_next(value):
    if value and value.startswith("/") and not value.startswith("//"):
        if not value.startswith("/m/lesson"):
            return value
    return None


@method_decorator(csrf_protect, name="dispatch")
class SchoolLoginView(View):
    template_name = "login.html"

    def get(self, request):
        if request.user.is_authenticated:
            return self._redirect_for(request.user, request.GET.get("next"))
        return render(request, self.template_name, {"form": LoginForm(request=request)})

    def post(self, request):
        form = LoginForm(request.POST, request=request)
        if form.is_valid():
            login(request, form.user)
            log(form.user, "auth.login", detail={"username": form.user.username}, request=request)
            next_url = _safe_next(request.POST.get("next") or request.GET.get("next"))
            if _needs_lesson(form.user):
                target = next_url or "/m/"
                return redirect(f"/m/lesson/?next={quote(target, safe='')}")
            if next_url:
                return redirect(next_url)
            return self._redirect_for(form.user)
        return render(request, self.template_name, {"form": form}, status=400)

    def _redirect_for(self, user, next_url=None):
        if _needs_lesson(user):
            target = _safe_next(next_url) or "/m/"
            return redirect(f"/m/lesson/?next={quote(target, safe='')}")
        safe_next = _safe_next(next_url)
        if safe_next:
            return redirect(safe_next)
        return redirect("/m/" if _is_teacher(user) else "/")


class SchoolLogoutView(View):
    def post(self, request):
        if request.user.is_authenticated:
            log(request.user, "auth.logout", request=request)
        logout(request)
        messages.info(request, "You have been signed out.")
        return redirect("/login/")
