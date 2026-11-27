"""Teacher-facing JSON API used by the offline-capable mobile portal.

Authentication is the normal Django session cookie. Every write is CSRF protected,
ownership checked, validated server-side and recorded in the audit trail by the
shared scoring services.
"""
import json
from functools import wraps

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie

from academics.models import AcademicSession, Term
from config.branding import PRODUCT_NAME
from school.models import SchoolSettings
from scoring.models import ScoreSheet
from scoring.services import save_entries, submit_sheet

from . import serializers


def api_login_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"error": "Sign in required."}, status=401)
        return view(request, *args, **kwargs)

    return wrapper


def _json_error(message, status=400, **extra):
    payload = {"error": message}
    payload.update(extra)
    return JsonResponse(payload, status=status)


def _read_json(request):
    if not request.content_type or "application/json" not in request.content_type:
        raise ValueError("Send the request as JSON.")
    try:
        data = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("The JSON body could not be parsed.")
    if not isinstance(data, dict):
        raise ValueError("The JSON body must be an object.")
    return data


def _teacher_sheet(request, pk):
    return get_object_or_404(
        ScoreSheet.objects.select_related(
            "assignment__classroom__school_class",
            "assignment__subject",
            "assignment__teacher__user",
            "session",
            "term",
        ),
        pk=pk,
        assignment__teacher__user=request.user,
    )


def _active_term():
    session = AcademicSession.objects.filter(is_active=True).first()
    if session:
        term = session.terms.filter(is_active=True).first()
        if term:
            return session, term
    term = Term.objects.select_related("session").filter(is_active=True).first()
    return (term.session, term) if term else (session, None)


@api_login_required
@ensure_csrf_cookie
def session_info(request):
    session, term = _active_term()
    school = SchoolSettings.get()
    teacher = getattr(request.user, "teacher_profile", None)
    return JsonResponse(
        {
            "app": PRODUCT_NAME,
            "version": settings.APP_VERSION,
            "user": {
                "id": request.user.pk,
                "name": request.user.display_name,
                "username": request.user.username,
                "role": request.user.role,
                "is_teacher": teacher is not None,
                "staff_id": teacher.staff_id if teacher else "",
            },
            "school": {
                "name": school.name,
                "logo": school.logo.url if school.logo else "",
            },
            "session": {"id": session.pk, "name": session.name} if session else None,
            "term": {"id": term.pk, "name": term.name, "number": term.number} if term else None,
            "server_time": timezone.localtime().isoformat(),
        }
    )


@api_login_required
def assignments(request):
    session, term = _active_term()
    if term is None:
        return JsonResponse({"sheets": [], "term": None, "session": None})
    sheets = (
        ScoreSheet.objects.filter(assignment__teacher__user=request.user, term=term)
        .select_related(
            "assignment__classroom__school_class",
            "assignment__subject",
            "assignment__teacher__user",
            "session",
            "term",
        )
        .order_by("assignment__classroom__school_class__sort_order", "assignment__subject__name")
    )
    return JsonResponse(
        {
            "session": {"id": session.pk, "name": session.name} if session else None,
            "term": {"id": term.pk, "name": term.name},
            "sheets": [serializers.sheet_summary(sheet) for sheet in sheets],
            "server_time": timezone.localtime().isoformat(),
        }
    )


@api_login_required
@ensure_csrf_cookie
def sheet_detail(request, pk):
    sheet = _teacher_sheet(request, pk)
    payload = serializers.sheet_detail(sheet)
    payload["server_time"] = timezone.localtime().isoformat()
    return JsonResponse(payload)


@api_login_required
def sheet_state(request, pk):
    sheet = _teacher_sheet(request, pk)
    payload = serializers.sheet_state(sheet)
    payload["server_time"] = timezone.localtime().isoformat()
    return JsonResponse(payload)


@api_login_required
def sheet_save(request, pk):
    if request.method != "POST":
        return _json_error("Use POST to save scores.", status=405)
    sheet = _teacher_sheet(request, pk)
    try:
        data = _read_json(request)
    except ValueError as exc:
        return _json_error(str(exc))
    items = data.get("items")
    if not isinstance(items, list) or not items:
        return _json_error("No score changes were supplied.")
    allowed = {"student", "category", "score", "status", "version", "client_uuid"}
    clean_items = [
        {key: item.get(key) for key in allowed if isinstance(item, dict)}
        for item in items
        if isinstance(item, dict)
    ]
    if len(clean_items) != len(items):
        return _json_error("Every item must be an object.")
    try:
        saved, conflicts, errors = save_entries(sheet, request.user, clean_items)
    except ValidationError as exc:
        message = exc.messages[0]
        closed = "closed" in message.lower() or "no longer" in message.lower()
        return _json_error(message, status=409 if closed else 400)
    sheet.refresh_from_db()
    return JsonResponse(
        {
            "saved": saved,
            "conflicts": conflicts,
            "errors": errors,
            "sheet": {
                "id": sheet.pk,
                "status": sheet.status,
                "status_label": sheet.get_status_display(),
                "editable": sheet.teacher_can_edit,
            },
            "server_time": timezone.localtime().isoformat(),
        }
    )


@api_login_required
def sheet_submit(request, pk):
    if request.method != "POST":
        return _json_error("Use POST to submit a sheet.", status=405)
    sheet = _teacher_sheet(request, pk)
    try:
        submit_sheet(sheet, request.user)
    except ValidationError as exc:
        return _json_error(exc.messages[0])
    sheet.refresh_from_db()
    return JsonResponse(
        {
            "sheet": {
                "id": sheet.pk,
                "status": sheet.status,
                "status_label": sheet.get_status_display(),
                "editable": sheet.teacher_can_edit,
            },
            "server_time": timezone.localtime().isoformat(),
        }
    )
