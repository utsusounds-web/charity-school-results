import mimetypes
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.sessions.models import Session
from django.db.models import Count, F, Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from academics.models import AcademicSession, Classroom, Subject
from accounts.decorators import admin_required, staff_required
from audit.models import AuditLog
from audit.services import log
from results.models import ResultSummary
from school.forms import GradeBandForm, GradeScaleForm, SchoolSettingsForm
from school.models import GradeBand, GradeScale, SchoolEvent, SchoolLogo, SchoolSettings
from scoring.models import ScoreSheet
from students.models import Student
from teachers.models import Teacher

from .services import (
    ip_base_url, mobile_ip_url, mobile_join_ip_url, mobile_join_url, mobile_url,
    qr_png_bytes, server_base_url, teacher_share_text, teacher_share_url,
    valid_media_path,
)


@staff_required
def dashboard(request):
    school = SchoolSettings.get()
    active_session = AcademicSession.objects.filter(is_active=True).first()
    active_term = active_session.terms.filter(is_active=True).first() if active_session else None
    sheet_qs = ScoreSheet.objects.filter(session=active_session) if active_session else ScoreSheet.objects.none()
    if active_term:
        sheet_qs = sheet_qs.filter(term=active_term)
    status_counts = {row["status"]: row["total"] for row in sheet_qs.values("status").annotate(total=Count("id"))}
    incomplete_results = (
        ResultSummary.objects.filter(term=active_term, subjects_complete__lt=F("subjects_offered")).count()
        if active_term
        else 0
    )
    stats = {
        "students": Student.objects.filter(status=Student.Status.ACTIVE).count(),
        "teachers": Teacher.objects.filter(is_active=True).count(),
        "classes": Classroom.objects.filter(is_active=True).count(),
        "subjects": Subject.objects.filter(is_active=True).count(),
        "sheets_total": sheet_qs.count(),
        "submitted": status_counts.get(ScoreSheet.Status.SUBMITTED, 0)
        + status_counts.get(ScoreSheet.Status.UNDER_REVIEW, 0),
        "pending": status_counts.get(ScoreSheet.Status.DRAFT, 0)
        + status_counts.get(ScoreSheet.Status.RETURNED, 0),
        "approved": status_counts.get(ScoreSheet.Status.APPROVED, 0)
        + status_counts.get(ScoreSheet.Status.PUBLISHED, 0)
        + status_counts.get(ScoreSheet.Status.LOCKED, 0),
        "incomplete": incomplete_results,
    }
    completion = 0
    if stats["sheets_total"]:
        completion = round((stats["approved"] + stats["submitted"]) / stats["sheets_total"] * 100)
    pending_sheets = (
        sheet_qs.exclude(
            status__in=[ScoreSheet.Status.APPROVED, ScoreSheet.Status.PUBLISHED, ScoreSheet.Status.LOCKED]
        )
        .select_related("assignment__classroom__school_class", "assignment__subject", "assignment__teacher__user")
        .order_by("-updated_at")[:6]
    )
    recent = SchoolEvent.objects.all()[:8]
    setup_steps = _setup_steps(request.user, school, active_term)
    setup_done = sum(1 for step in setup_steps if step["done"])
    setup_total = len(setup_steps)
    return render(
        request,
        "dashboard.html",
        {
            "stats": stats,
            "completion": completion,
            "pending_sheets": pending_sheets,
            "recent": recent,
            "active_session": active_session,
            "active_term": active_term,
            "is_configured": school.is_configured,
            "teacher_url": mobile_url(request),
            "teacher_join_url": mobile_join_url(request),
            "teacher_join_ip_url": mobile_join_ip_url(),
            "teacher_share_url": teacher_share_url(request, school),
            "teacher_share_text": teacher_share_text(
                school.name, teacher_share_url(request, school)
            ),
            "setup_steps": setup_steps,
            "setup_remaining": setup_total - setup_done,
            "setup_total": setup_total,
            "setup_done": setup_done,
            "setup_percent": round(100 * setup_done / setup_total) if setup_total else 100,
        },
    )


def _setup_steps(user, school, active_term):
    """A plain checklist for a school that is still getting started."""
    from academics.models import ClassSubject, TeacherAssignment
    from scoring.models import ScoreEntry

    has_class_subject = ClassSubject.objects.exists()
    has_students = Student.objects.filter(status=Student.Status.ACTIVE).exists()
    has_teachers = Teacher.objects.filter(is_active=True).exists()
    has_assignments = TeacherAssignment.objects.filter(
        session__is_active=True
    ).exists()
    has_entries = ScoreEntry.objects.filter(status=ScoreEntry.Status.SCORED).exists()
    steps = [
        {
            "label": "School details and logo",
            "hint": "Name, address and a logo for report cards.",
            "url": "/settings/",
            "done": bool(school.name) and bool(school.address),
            "admin_only": True,
        },
        {
            "label": "Academic session and active term",
            "hint": "Teachers can only enter scores inside a term.",
            "url": "/academics/sessions/",
            "done": active_term is not None,
            "admin_only": True,
        },
        {
            "label": "Classes and subjects",
            "hint": "Add class arms such as JSS 1A and the subjects each offers.",
            "url": "/academics/classes/",
            "done": has_class_subject,
            "admin_only": True,
        },
        {
            "label": "Students",
            "hint": "Add a whole class at once, or import Excel.",
            "url": "/students/add-many/",
            "done": has_students,
            "admin_only": True,
        },
        {
            "label": "Teacher logins",
            "hint": "Add many at once, or turn on teacher sign-up in Settings.",
            "url": "/teachers/add-many/",
            "done": has_teachers,
            "admin_only": True,
        },
        {
            "label": "Give teachers their class and subject",
            "hint": "Allocate here, or let each teacher tick her subjects on her phone.",
            "url": "/academics/assignments/",
            "done": has_assignments,
            "admin_only": True,
        },
        {
            "label": "Enter the first scores",
            "hint": "Open a score sheet on a phone or computer.",
            "url": "/score-sheets/",
            "done": has_entries,
            "admin_only": False,
        },
    ]
    if not user.is_school_admin:
        steps = [step for step in steps if not step["admin_only"]]
    for step in steps:
        step.pop("admin_only", None)
    return steps


@staff_required
def students_quick_search(request):
    query = request.GET.get("q", "").strip()
    results = []
    if len(query) >= 2:
        for student in Student.objects.filter(
            Q(first_name__icontains=query)
            | Q(surname__icontains=query)
            | Q(student_id__icontains=query)
            | Q(admission_number__icontains=query)
        )[:8]:
            results.append(
                {
                    "id": student.pk,
                    "label": f"{student.full_name} — {student.student_id}",
                    "classroom": student.classroom.display_name if student.classroom else "",
                }
            )
    return JsonResponse({"results": results})


@admin_required
def settings_view(request):
    school = SchoolSettings.get()
    if request.method == "POST" and request.POST.get("action") in {
        "upload_logo", "use_logo", "rotate_logo", "delete_logo",
    }:
        return _logo_action(request, school)
    if request.method == "POST" and request.POST.get("action") in {
        "generate_signup_code", "disable_signup",
    }:
        return _signup_action(request, school)
    form = SchoolSettingsForm(request.POST or None, request.FILES or None, instance=school)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "School settings updated.")
        return redirect("/settings/")
    return render(
        request,
        "settings.html",
        {"form": form, "school": school, "logo_assets": SchoolLogo.objects.all()},
    )


def _signup_action(request, school):
    from academics.codes import generate_code, hash_code

    if request.POST.get("action") == "generate_signup_code":
        code = generate_code()
        school.teacher_signup_code_hash = hash_code(code)
        school.save(update_fields=["teacher_signup_code_hash", "updated_at"])
        log(request.user, "school.signup_code_set", request=request)
        messages.success(
            request,
            f"Teacher sign-up is on. Give teachers this code: {code}. "
            "It is stored only as a hash and cannot be shown again — create a new code if it is lost.",
        )
    else:
        school.teacher_signup_code_hash = ""
        school.save(update_fields=["teacher_signup_code_hash", "updated_at"])
        log(request.user, "school.signup_code_disabled", request=request)
        messages.info(request, "Teacher sign-up is off. Existing accounts still sign in.")
    return redirect("/settings/#signup")


def _logo_action(request, school):
    from school.services import activate_logo, remove_logo, rotate_logo_storage, store_logo

    action = request.POST.get("action")
    try:
        if action == "upload_logo":
            upload = request.FILES.get("logo_file")
            if not upload:
                messages.error(request, "Choose an image file first.")
                return redirect("/settings/#logo")
            logo = store_logo(upload, request.POST.get("logo_label", ""))
            log(request.user, "logo.uploaded", obj=logo, detail={"label": logo.label}, request=request)
            messages.success(request, "Logo uploaded and now used on report cards.")
        elif action == "use_logo":
            logo = get_object_or_404(SchoolLogo, pk=request.POST.get("logo_id"))
            activate_logo(logo)
            log(request.user, "logo.activated", obj=logo, request=request)
            messages.success(request, "That logo is now in use.")
        elif action == "rotate_logo":
            logo = get_object_or_404(SchoolLogo, pk=request.POST.get("logo_id"))
            rotate_logo_storage(logo, 90)
            if school.logo and school.logo.name == logo.image.name:
                school.save(update_fields=["updated_at"])
            log(request.user, "logo.rotated", obj=logo, request=request)
            messages.success(request, "Logo rotated 90° clockwise.")
        elif action == "delete_logo":
            logo = get_object_or_404(SchoolLogo, pk=request.POST.get("logo_id"))
            remove_logo(logo)
            log(request.user, "logo.deleted", detail={"label": logo.label}, request=request)
            messages.success(request, "Logo removed.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("/settings/#logo")


@admin_required
def grading_view(request):
    scales = GradeScale.objects.prefetch_related("bands").all()
    default_scale = GradeScale.objects.filter(is_default=True).prefetch_related("bands").first()
    scale_form = GradeScaleForm()
    band_form = GradeBandForm(scale=default_scale)
    if request.method == "POST":
        action = request.POST.get("action", "add_band")
        if action == "add_scale":
            scale_form = GradeScaleForm(request.POST)
            if scale_form.is_valid():
                scale = scale_form.save()
                messages.success(request, "Grade scale created. Add its bands below.")
                return redirect(f"/grading/?scale={scale.pk}")
        elif action == "add_band":
            scale_id = request.POST.get("scale") or (default_scale.pk if default_scale else None)
            scale = get_object_or_404(GradeScale, pk=scale_id) if scale_id else None
            if scale is None:
                messages.error(request, "Create a grade scale first.")
                return redirect("/grading/")
            band_form = GradeBandForm(request.POST, scale=scale)
            if band_form.is_valid():
                band_form.save()
                messages.success(request, "Grade band added.")
                return redirect(f"/grading/?scale={scale.pk}")
            messages.error(request, "Fix the highlighted grade band.")
        elif action == "delete_band":
            band = get_object_or_404(GradeBand, pk=request.POST.get("band"))
            scale_id = band.scale_id
            band.delete()
            messages.success(request, "Grade band removed.")
            return redirect(f"/grading/?scale={scale_id}")
        elif action == "set_default":
            scale = get_object_or_404(GradeScale, pk=request.POST.get("scale"))
            scale.is_default = True
            scale.save()
            messages.success(request, f"{scale.name} is now the default scale.")
            return redirect(f"/grading/?scale={scale.pk}")
    selected_id = request.GET.get("scale")
    selected = GradeScale.objects.filter(pk=selected_id).prefetch_related("bands").first() if selected_id else default_scale
    if selected is None and scales:
        selected = scales[0]
    return render(
        request,
        "grading.html",
        {
            "scales": scales,
            "scale_form": scale_form,
            "band_form": GradeBandForm(scale=selected),
            "selected": selected,
        },
    )


@staff_required
def connect_view(request):
    school = SchoolSettings.get()
    share_url = teacher_share_url(request, school)
    base = server_base_url(request)
    active_cutoff = timezone.now()
    active_sessions = Session.objects.filter(expire_date__gt=active_cutoff).count()
    term_progress = None
    active_term = AcademicSession.objects.filter(is_active=True).first()
    return render(
        request,
        "connect.html",
        {
            "base_url": base,
            "mobile_url": mobile_url(request),
            "ip_url": ip_base_url(),
            "mobile_ip_url": mobile_ip_url(),
            "join_url": mobile_join_url(request),
            "join_ip_url": mobile_join_ip_url(),
            "share_url": share_url,
            "share_text": teacher_share_text(school.name, share_url),
            "active_sessions": active_sessions,
            "qr_url": "/qr.png",
            "https_enabled": settings.USE_HTTPS,
            "ca_available": (Path(settings.CERT_DIR) / "schoolresult-ca.crt").is_file(),
            "active_term": active_term,
            "term_progress": term_progress,
        },
    )


def ca_certificate(request):
    path = Path(settings.CERT_DIR) / "schoolresult-ca.crt"
    if not path.is_file():
        return HttpResponse(
            "No local certificate has been generated yet.", status=404, content_type="text/plain"
        )
    response = HttpResponse(path.read_bytes(), content_type="application/x-x509-ca-cert")
    response["Content-Disposition"] = 'attachment; filename="schoolresult-ca.crt"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


@staff_required
def qr_png(request):
    target = request.GET.get("target") or mobile_url(request)
    return HttpResponse(qr_png_bytes(target), content_type="image/png")


def health(request):
    status = "ok"
    database = "ok"
    try:
        Student.objects.exists()
    except Exception:
        database = "error"
        status = "degraded"
    return JsonResponse(
        {
            "status": status,
            "database": database,
            "configured": SchoolSettings.get().is_configured,
            "version": settings.APP_VERSION,
            "time": timezone.now().isoformat(),
        }
    )


@staff_required
def media_file(request, path):
    if not valid_media_path(path, settings.MEDIA_ROOT):
        raise Http404("File not found.")
    file_path = Path(settings.MEDIA_ROOT) / path
    content_type, _ = mimetypes.guess_type(str(file_path))
    return FileResponse(open(file_path, "rb"), content_type=content_type or "application/octet-stream")


def school_logo(request):
    school = SchoolSettings.get()
    if not school.logo:
        raise Http404("No logo uploaded.")
    if not valid_media_path(school.logo.name, settings.MEDIA_ROOT):
        raise Http404("Logo missing.")
    content_type, _ = mimetypes.guess_type(school.logo.name)
    response = FileResponse(
        open(Path(settings.MEDIA_ROOT) / school.logo.name, "rb"),
        content_type=content_type or "image/png",
    )
    response["Cache-Control"] = "no-cache"
    return response


@staff_required
def activity_view(request):
    entries = AuditLog.objects.select_related("actor")[:200]
    return render(request, "activity.html", {"entries": entries})


@staff_required
def help_view(request):
    return render(
        request,
        "help.html",
        {
            "is_admin": request.user.is_school_admin,
            "can_review": request.user.can_review_results,
        },
    )
