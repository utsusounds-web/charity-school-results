from django.contrib import messages
from django.contrib.auth import login, logout
from django.shortcuts import redirect, render
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_protect

from audit.services import log

from .forms import LoginForm


@method_decorator(csrf_protect, name="dispatch")
class SchoolLoginView(View):
    template_name = "login.html"

    def get(self, request):
        if request.user.is_authenticated:
            return self._redirect_for(request.user)
        return render(request, self.template_name, {"form": LoginForm(request=request)})

    def post(self, request):
        form = LoginForm(request.POST, request=request)
        if form.is_valid():
            login(request, form.user)
            log(form.user, "auth.login", detail={"username": form.user.username}, request=request)
            next_url = request.POST.get("next") or request.GET.get("next")
            if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return self._redirect_for(form.user)
        return render(request, self.template_name, {"form": form}, status=400)

    def _redirect_for(self, user):
        return redirect("/m/" if user.role == "TEACHER" else "/")


class SchoolLogoutView(View):
    def post(self, request):
        if request.user.is_authenticated:
            log(request.user, "auth.logout", request=request)
        logout(request)
        messages.info(request, "You have been signed out.")
        return redirect("/login/")
