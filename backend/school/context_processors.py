from django.conf import settings

from config.branding import PRODUCT_MARK as APP_MARK
from config.branding import PRODUCT_NAME as APP_NAME
from config.branding import PRODUCT_SHORT as APP_SHORT

from .models import SchoolSettings


def school_context(request):
    from academics.models import AcademicSession, Term

    try:
        school = SchoolSettings.get()
    except Exception:
        school = None
    active_session = AcademicSession.objects.filter(is_active=True).first()
    active_term = Term.objects.filter(is_active=True).select_related("session").first()
    return {
        "school": school,
        "active_session": active_session,
        "active_term": active_term,
        "app_version": settings.APP_VERSION,
        "app_name": APP_NAME,
        "app_short": APP_SHORT,
        "app_mark": APP_MARK,
    }
