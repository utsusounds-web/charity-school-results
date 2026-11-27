from django.conf import settings
from django.shortcuts import redirect


SETUP_EXEMPT_PREFIXES = ("/setup/", "/static/", "/media/", "/health/", "/login/", "/logout/")


class SetupWizardMiddleware:
    """Force first-run configuration before the rest of the application is usable."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .models import SchoolSettings

        if not request.path.startswith(SETUP_EXEMPT_PREFIXES):
            try:
                if not SchoolSettings.get().is_configured:
                    return redirect("/setup/")
            except Exception:
                pass
        return self.get_response(request)


class NoCacheForAuthenticatedMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.user.is_authenticated and not request.path.startswith(
            (settings.STATIC_URL, settings.MEDIA_URL)
        ):
            response["Cache-Control"] = "no-store"
        return response
