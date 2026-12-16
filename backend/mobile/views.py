"""Teacher portal served on phones over the school LAN.

The pages are server-rendered, work without JavaScript for reading, and are
progressively enhanced with autosave + an IndexedDB write-ahead queue.
"""
import json
from functools import wraps
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import check_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from academics.models import (
    AcademicSession,
    ClassSubject,
    Classroom,
    Enrollment,
    FormTeacherAssignment,
    Subject,
    TeacherAssignment,
    Term,
)
from api import serializers
from audit.services import log
from results.models import ResultSummary, SubjectResult
from reports.services import pdf_filename, render_report_pdf
from results.services import (
    clean_remark, compute_subject_result, compute_summary, parse_attendance,
    recompute_positions, recompute_student,
)
from school.models import SchoolSettings
from school.services import server_base_url
from mobile.assistant import DEFAULT_SUGGESTIONS, answer_question
from scoring.importer import import_patterned_results, parse_pasted, parse_workbook
from scoring.models import ScoreSheet
from scoring.services import get_or_create_sheet
from teachers.services import create_teacher, suggest_username


def _active_term():
    session = AcademicSession.objects.filter(is_active=True).first()
    if session:
        term = session.terms.filter(is_active=True).first()
        if term:
            return session, term
    term = Term.objects.select_related("session").filter(is_active=True).first()
    return (term.session, term) if term else (session, None)


def _needs_lesson(user):
    return (
        getattr(user, "teacher_profile", None) is not None
        and not getattr(user, "onboarding_completed_at", None)
    )


def _safe_next(value):
    if value and value.startswith("/") and not value.startswith("//"):
        if not value.startswith("/m/lesson"):
            return value
    return None


def _lesson_url(next_path=None):
    from urllib.parse import quote

    target = _safe_next(next_path)
    if target:
        return f"/m/lesson/?next={quote(target, safe='')}"
    return "/m/lesson/"


def _after_lesson_redirect(user, default="/m/"):
    return _lesson_url(default) if _needs_lesson(user) else default


def _scope_sheets(request, term):
    sheets = ScoreSheet.objects.filter(term=term).select_related(
        "assignment__classroom__school_class",
        "assignment__subject",
        "assignment__teacher__user",
        "session",
        "term",
    )
    if request.user.is_school_admin or request.user.can_review_results:
        return sheets
    return sheets.filter(assignment__teacher__user=request.user)


def _my_score_sheet_groups(request, session, term):
    """The classes this teacher teaches, grouped with her subjects for each.

    This backs the daily "Score Sheet -> What class?" flow: a teacher only
    ever sees the classes she was allocated at sign-up, and inside a class
    only the subjects she teaches there.
    """
    if session is None or term is None:
        return []
    assignments = TeacherAssignment.objects.filter(session=session).select_related(
        "classroom__school_class", "subject", "teacher__user"
    )
    if request.user.is_school_admin or request.user.can_review_results:
        pass
    else:
        teacher = getattr(request.user, "teacher_profile", None)
        if teacher is None:
            return []
        assignments = assignments.filter(teacher=teacher)
    assignments = assignments.order_by(
        "classroom__school_class__sort_order", "classroom__arm", "subject__name"
    )
    groups = {}
    order = []
    for assignment in assignments:
        sheet, _created = get_or_create_sheet(assignment, term)
        room = assignment.classroom
        if room.pk not in groups:
            groups[room.pk] = {"classroom": room, "items": []}
            order.append(room.pk)
        groups[room.pk]["items"].append(
            {
                "assignment": assignment,
                "subject": assignment.subject,
                "sheet": sheet,
                "summary": serializers.sheet_summary(sheet),
                "students": Enrollment.objects.filter(
                    session=session, classroom=room
                ).count(),
            }
        )
    return [groups[pk] for pk in order]


@login_required(login_url="/login/")
def score_sheets(request):
    """'What class?' — only the classes the signed-in teacher teaches."""
    session, term = _active_term()
    groups = _my_score_sheet_groups(request, session, term)
    return render(
        request,
        "mobile/sheets.html",
        {
            "active": "scores",
            "session": session,
            "term": term,
            "teacher": getattr(request.user, "teacher_profile", None),
            "groups": groups,
            "form_assignments": _form_teacher_classes(request.user, session)
            if session is not None
            else [],
        },
    )


@login_required(login_url="/login/")
def score_sheet_class(request, pk):
    """Subjects this teacher teaches in one chosen class."""
    session, term = _active_term()
    classroom = get_object_or_404(Classroom.objects.select_related("school_class"), pk=pk)
    groups = _my_score_sheet_groups(request, session, term)
    group = next((item for item in groups if item["classroom"].pk == classroom.pk), None)
    if group is None:
        raise PermissionDenied("That class is not assigned to you, so it has no score sheet for you.")
    if len(group["items"]) == 1:
        return redirect(f"/m/sheet/{group['items'][0]['sheet'].pk}/")
    return render(
        request,
        "mobile/sheet_class.html",
        {
            "active": "scores",
            "session": session,
            "term": term,
            "classroom": classroom,
            "items": group["items"],
        },
    )


@login_required(login_url="/login/")
def home(request):
    session, term = _active_term()
    summaries = []
    if term is not None:
        summaries = [serializers.sheet_summary(sheet) for sheet in _scope_sheets(request, term)]
    hour = timezone.localtime().hour
    greeting = "Good morning" if hour < 12 else ("Good afternoon" if hour < 17 else "Good evening")
    teacher = getattr(request.user, "teacher_profile", None)
    form_classes = []
    if teacher is not None and session is not None:
        for assignment in FormTeacherAssignment.objects.filter(
            session=session, teacher=teacher
        ).select_related("classroom__school_class"):
            room = assignment.classroom
            class_summaries = list(
                ResultSummary.objects.filter(term=term, classroom=room)
            ) if term is not None else []
            form_classes.append(
                {
                    "classroom": room,
                    "students": Enrollment.objects.filter(session=session, classroom=room).count(),
                    "ready": sum(
                        1 for item in class_summaries
                        if item.subjects_offered and item.subjects_complete >= item.subjects_offered
                    ),
                }
            )
    return render(
        request,
        "mobile/home.html",
        {
            "active": "home",
            "session": session,
            "term": term,
            "greeting": greeting,
            "teacher": teacher,
            "sheets": summaries,
            "staff_view": request.user.can_review_results,
            "form_classes": form_classes,
        },
    )


@login_required(login_url="/login/")
def sheet_entry(request, pk):
    sheets = ScoreSheet.objects.select_related(
        "assignment__classroom__school_class",
        "assignment__subject",
        "assignment__teacher__user",
        "session",
        "term",
    )
    is_staff = request.user.is_school_admin or request.user.can_review_results
    if not is_staff:
        sheets = sheets.filter(assignment__teacher__user=request.user)
    sheet = get_object_or_404(sheets, pk=pk)

    categories = serializers.sheet_categories(sheet)
    students = serializers.sheet_students(sheet)
    entries = {(entry.student_id, entry.category_id): entry for entry in sheet.entries.all()}
    rows = []
    for student in students:
        rows.append(
            {
                "student": student,
                "cells": [
                    {"category": category, "entry": entries.get((student.pk, category.pk))}
                    for category in categories
                ],
            }
        )
    editable = (
        sheet.teacher_can_edit
        and not is_staff
        and sheet.assignment.teacher.user_id == request.user.pk
    )
    return render(
        request,
        "mobile/sheet.html",
        {
            "active": "scores",
            "sheet": sheet,
            "categories": categories,
            "rows": rows,
            "editable": editable,
            "sheet_data": serializers.sheet_detail(sheet),
            "save_url": reverse("api_sheet_save", args=[sheet.pk]),
            "submit_url": reverse("api_sheet_submit", args=[sheet.pk]),
            "state_url": reverse("api_sheet_state", args=[sheet.pk]),
            "is_staff": is_staff,
        },
    )


@login_required(login_url="/login/")
def sheet_import(request, pk):
    """Import patterned results (pasted Excel rows or an .xlsx upload)
    into this teacher's own score sheet, continuing where she stopped."""
    sheets = ScoreSheet.objects.select_related(
        "assignment__classroom__school_class",
        "assignment__subject",
        "assignment__teacher__user",
        "session",
        "term",
    )
    sheet = get_object_or_404(sheets, pk=pk)
    editable = (
        sheet.teacher_can_edit
        and not (request.user.is_school_admin or request.user.can_review_results)
        and sheet.assignment.teacher.user_id == request.user.pk
    )
    if not editable:
        messages.error(
            request,
            "Only the teacher of this sheet can import scores into it, and only while it is editable.",
        )
        return redirect(f"/m/sheet/{sheet.pk}/")
    categories = serializers.sheet_categories(sheet)
    if request.method == "POST":
        rows = []
        upload = request.FILES.get("file")
        try:
            if upload is not None and upload.name:
                if upload.size > 5 * 1024 * 1024:
                    raise ValueError("That file is larger than 5 MB.")
                if upload.name.lower().endswith(".csv"):
                    rows = parse_pasted(upload.read().decode("utf-8-sig"))
                else:
                    rows = parse_workbook(upload)
            else:
                rows = parse_pasted(request.POST.get("paste", ""))
        except (ValueError, KeyError, UnicodeDecodeError) as exc:
            messages.error(request, f"Those results could not be read: {exc}")
            return redirect(f"/m/sheet/{sheet.pk}/import/")
        if not rows:
            messages.error(request, "No rows found. Paste results from Excel or upload a spreadsheet file.")
            return redirect(f"/m/sheet/{sheet.pk}/import/")
        try:
            result = import_patterned_results(sheet, rows, request.user)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return redirect(f"/m/sheet/{sheet.pk}/import/")
        messages.success(
            request,
            f"Imported {result['saved']} score(s) into {sheet.assignment.subject.name} "
            f"for {sheet.assignment.classroom.display_name}.",
        )
        if result["house_updates"]:
            messages.info(request, f"{result['house_updates']} student house(s) updated from the pattern.")
        if result["blank_cells"]:
            messages.info(request, f"{result['blank_cells']} blank cell(s) were skipped — continue with those later.")
        if result["unmatched"]:
            messages.warning(
                request,
                "Names not found in this class (not imported): " + "; ".join(result["unmatched"][:10]),
            )
        if result["invalid"]:
            messages.warning(
                request,
                "Some cells could not be used: " + "; ".join(result["invalid"][:10]),
            )
        return redirect(f"/m/sheet/{sheet.pk}/")
    return render(
        request,
        "mobile/sheet_import.html",
        {"active": "scores", "sheet": sheet, "categories": categories},
    )


@login_required(login_url="/login/")
def classes_view(request):
    """A teacher claims a class and subject and receives a score sheet at once."""
    teacher = getattr(request.user, "teacher_profile", None)
    session, term = _active_term()
    my_assignments = []
    sheet_by_assignment = {}
    if teacher is not None and session is not None:
        my_assignments = list(
            teacher.assignments.filter(session=session).select_related(
                "classroom__school_class", "subject"
            )
        )
        sheet_by_assignment = {
            sheet.assignment_id: sheet
            for sheet in ScoreSheet.objects.filter(
                assignment__teacher=teacher, term=term
            ) if term is not None
        }
    offers = []
    if session is not None:
        taken = {
            (item.classroom_id, item.subject_id): item
            for item in TeacherAssignment.objects.filter(session=session).select_related(
                "teacher__user"
            )
        }
        offers = list(
            ClassSubject.objects.select_related("classroom__school_class", "subject")
            .filter(classroom__is_active=True, subject__is_active=True)
            .order_by("classroom__school_class__sort_order", "classroom__arm", "subject__name")
        )
        for offer in offers:
            offer.taken = taken.get((offer.classroom_id, offer.subject_id))

    if request.method == "POST":
        if teacher is None:
            messages.error(request, "Your account is not linked to a teacher record. Ask the administrator.")
            return redirect("/m/classes/")
        if session is None or term is None:
            messages.error(request, "No term is active yet. Ask the administrator to activate a term.")
            return redirect("/m/classes/")
        classroom = Classroom.objects.filter(pk=request.POST.get("classroom"), is_active=True).first()
        subject = Subject.objects.filter(pk=request.POST.get("subject"), is_active=True).first()
        if not classroom or not subject:
            messages.error(request, "Choose a class and a subject.")
            return redirect("/m/classes/")
        if not ClassSubject.objects.filter(classroom=classroom, subject=subject).exists():
            messages.error(
                request,
                f"{subject.name} is not yet offered by {classroom.display_name}. "
                "Ask the administrator to add it to that class.",
            )
            return redirect("/m/classes/")
        existing = (
            TeacherAssignment.objects.select_related("teacher__user")
            .filter(classroom=classroom, subject=subject, session=session)
            .first()
        )
        if existing is not None and existing.teacher_id != teacher.pk:
            messages.error(
                request,
                f"{existing.teacher.full_name} already teaches {subject.name} in "
                f"{classroom.display_name}. Ask the administrator to change the allocation.",
            )
            return redirect("/m/classes/")
        if existing is None:
            try:
                existing = TeacherAssignment.objects.create(
                    teacher=teacher, classroom=classroom, subject=subject, session=session
                )
                log(
                    request.user,
                    "assignment.self_registered",
                    obj=existing,
                    detail={"classroom": classroom.display_name, "subject": subject.name},
                    request=request,
                )
            except IntegrityError:
                existing = TeacherAssignment.objects.get(
                    classroom=classroom, subject=subject, session=session
                )
                if existing.teacher_id != teacher.pk:
                    messages.error(request, "Another teacher was just given that class and subject.")
                    return redirect("/m/classes/")
        sheet, created = get_or_create_sheet(existing, term)
        if created:
            log(
                request.user, "sheet.created_by_teacher", obj=sheet,
                detail={"classroom": classroom.display_name, "subject": subject.name, "term": str(term)},
                request=request,
            )
        messages.success(
            request,
            f"Your record sheet for {subject.name} in {classroom.display_name} is ready. Enter scores below.",
        )
        return redirect(f"/m/sheet/{sheet.pk}/")

    return render(
        request,
        "mobile/classes.html",
        {
            "active": "classes",
            "teacher": teacher,
            "session": session,
            "term": term,
            "assignments": my_assignments,
            "sheet_by_assignment": sheet_by_assignment,
            "offers": offers,
            "classrooms": sorted(
                {(offer.classroom_id, offer.classroom.display_name) for offer in offers},
                key=lambda item: item[1],
            ),
        },
    )


def _current_teacher(user):
    return getattr(user, "teacher_profile", None)


def _form_teacher_classes(user, session):
    if session is None:
        return []
    if user.is_school_admin or user.can_review_results:
        return list(
            FormTeacherAssignment.objects.filter(session=session).select_related(
                "classroom__school_class", "teacher__user"
            )
        )
    teacher = _current_teacher(user)
    if teacher is None:
        return []
    return list(
        FormTeacherAssignment.objects.filter(session=session, teacher=teacher).select_related(
            "classroom__school_class", "teacher__user"
        )
    )


def _class_access(user, classroom, session):
    """(may open the class folder, may write remarks on its students)."""
    if user.is_school_admin:
        return True, True
    if user.can_review_results:
        return True, False
    teacher = _current_teacher(user)
    if teacher is None or session is None:
        return False, False
    is_form = FormTeacherAssignment.objects.filter(
        classroom=classroom, session=session, teacher=teacher
    ).exists()
    return is_form, is_form


REMARK_FIELDS = ("present", "total", "class_remark", "principal_remark")


def _as_text(value):
    return "" if value is None else str(value)


def _remark_values(data):
    return {key: _as_text(data.get(key, "")) for key in REMARK_FIELDS}


def _validate_remarks(values):
    present, total, attendance_error = parse_attendance(values["present"], values["total"])
    class_remark, class_error = clean_remark(values["class_remark"])
    principal_remark, principal_error = clean_remark(values["principal_remark"])
    errors = [error for error in (attendance_error, class_error, principal_error) if error]
    return present, total, class_remark, principal_remark, errors


def _store_remarks(request, summary, classroom, student, present, total, class_remark, principal_remark):
    before = {
        "present": summary.attendance_present,
        "total": summary.attendance_total,
        "class_remark": summary.class_teacher_remark,
        "principal_remark": summary.principal_remark,
    }
    summary.attendance_present = present
    summary.attendance_total = total
    summary.class_teacher_remark = class_remark
    summary.principal_remark = principal_remark
    summary.save(
        update_fields=[
            "attendance_present",
            "attendance_total",
            "class_teacher_remark",
            "principal_remark",
        ]
    )
    log(
        request.user,
        "result.remarks_updated",
        obj=summary,
        detail={
            "class": classroom.display_name,
            "student": student.full_name,
            "before": before,
            "after": {
                "present": present,
                "total": total,
                "class_remark": class_remark,
                "principal_remark": principal_remark,
            },
        },
        request=request,
    )


@login_required(login_url="/login/")
def lesson(request):
    """Short first-login lesson for teachers.

    Shown automatically after a teacher logs in or signs up, on every
    login, until the teacher finishes it (onboarding_completed_at).
    It can be replayed any time from Account / Help.
    """
    teacher = _current_teacher(request.user)
    if teacher is None and not request.user.is_school_admin:
        messages.error(request, "This lesson is for teacher accounts.")
        return redirect("/m/")
    session, term = _active_term()
    is_form_teacher = bool(
        teacher is not None
        and session is not None
        and FormTeacherAssignment.objects.filter(session=session, teacher=teacher).exists()
    )
    if request.method == "POST":
        request.user.onboarding_completed_at = timezone.now()
        request.user.save(update_fields=["onboarding_completed_at"])
        log(request.user, "teacher.lesson_completed", request=request)
        target = _safe_next(request.POST.get("next") or request.GET.get("next"))
        if target:
            messages.success(request, "Lesson complete. You are ready to use CHERITH SCHOOLS.")
            return redirect(target)
        if teacher is not None and session is not None and not teacher.assignments.filter(session=session).exists():
            messages.success(request, "Lesson complete. Now choose the classes and subjects you teach.")
            return redirect("/m/setup/")
        messages.success(request, "Lesson complete. You are ready to use CHERITH SCHOOLS.")
        return redirect("/m/sheets/")
    return render(
        request,
        "mobile/lesson.html",
        {
            "active": "lesson",
            "teacher": teacher,
            "is_form_teacher": is_form_teacher,
            "next": _safe_next(request.GET.get("next")) or "",
            "completed": bool(getattr(request.user, "onboarding_completed_at", None)),
        },
    )


def register_teacher(request):
    """Create a teacher account with the school's sign-up code."""
    if request.user.is_authenticated:
        if _current_teacher(request.user):
            return redirect(_after_lesson_redirect(request.user, "/m/"))
        return redirect("/")
    school = SchoolSettings.get()
    enabled = bool(school.teacher_signup_code_hash)
    errors = {}
    data = {"first_name": "", "last_name": "", "phone": ""}
    if request.method == "POST":
        data = {
            "first_name": (request.POST.get("first_name") or "").strip(),
            "last_name": (request.POST.get("last_name") or "").strip(),
            "phone": (request.POST.get("phone") or "").strip(),
        }
        password1 = request.POST.get("password1") or ""
        password2 = request.POST.get("password2") or ""
        code = request.POST.get("code") or ""
        if not enabled:
            messages.error(
                request,
                "Teacher sign-up is switched off. Ask the school administrator for an account.",
            )
            return redirect("/login/")
        if not data["first_name"]:
            errors["first_name"] = "Enter your first name."
        if not data["last_name"]:
            errors["last_name"] = "Enter your surname."
        if not code:
            errors["code"] = "Enter the school sign-up code."
        elif not check_password(code, school.teacher_signup_code_hash):
            errors["code"] = "That sign-up code is not correct. Ask the school administrator."
        if password1 != password2:
            errors["password2"] = "The two passwords do not match."
        elif not password1:
            errors["password1"] = "Choose a password."
        else:
            try:
                validate_password(password1)
            except ValidationError as exc:
                errors["password1"] = " ".join(exc.messages)
        if not errors:
            username = suggest_username(data["first_name"], data["last_name"])
            teacher = create_teacher(
                first_name=data["first_name"],
                last_name=data["last_name"],
                username=username,
                password=password1,
                phone=data["phone"],
            )
            login(request, teacher.user)
            log(
                teacher.user, "teacher.self_registered", obj=teacher,
                detail={"phone": data["phone"]}, request=request,
            )
            messages.success(
                request,
                f"Welcome, {data['first_name'].upper()}. First, a quick lesson on how to use the app.",
            )
            return redirect(_lesson_url("/m/setup/"))
    return render(
        request,
        "mobile/register.html",
        {"enabled": enabled, "errors": errors, "data": data},
    )


@login_required(login_url="/login/")
def teacher_setup(request):
    """Tick every class and subject taught; every tick becomes a score sheet."""
    teacher = _current_teacher(request.user)
    if teacher is None:
        messages.error(request, "Your account has no teacher record. Ask the school administrator.")
        return redirect("/m/")
    session, term = _active_term()
    rooms = list(
        Classroom.objects.filter(is_active=True)
        .select_related("school_class")
        .order_by("school_class__sort_order", "school_class__name", "arm")
    )
    offers = list(
        ClassSubject.objects.filter(classroom__is_active=True, subject__is_active=True)
        .select_related("subject")
        .order_by("subject__name")
    )
    assignments = (
        {
            (item.classroom_id, item.subject_id): item
            for item in TeacherAssignment.objects.filter(session=session).select_related(
                "teacher__user"
            )
        }
        if session is not None
        else {}
    )
    groups = []
    for room in rooms:
        items = []
        for offer in offers:
            if offer.classroom_id != room.pk:
                continue
            assignment = assignments.get((room.pk, offer.subject_id))
            items.append(
                {
                    "subject": offer.subject,
                    "mine": assignment is not None and assignment.teacher_id == teacher.pk,
                    "taken_by": (
                        assignment.teacher.full_name
                        if assignment is not None and assignment.teacher_id != teacher.pk
                        else ""
                    ),
                }
            )
        if items:
            groups.append({"classroom": room, "items": items})
    my_form_classes = (
        list(
            FormTeacherAssignment.objects.filter(session=session, teacher=teacher).select_related(
                "classroom__school_class"
            )
        )
        if session is not None
        else []
    )

    if request.method == "POST":
        if session is None or term is None:
            messages.error(
                request,
                "No term is active. Ask the administrator to activate the session and term.",
            )
            return redirect("/m/setup/")
        ready, busy = [], []
        with transaction.atomic():
            for raw in request.POST.getlist("offer"):
                parts = raw.split(":")
                if len(parts) != 2 or not all(part.isdigit() for part in parts):
                    continue
                classroom_id, subject_id = int(parts[0]), int(parts[1])
                room = next((item for item in rooms if item.pk == classroom_id), None)
                if room is None or not ClassSubject.objects.filter(
                    classroom_id=classroom_id, subject_id=subject_id
                ).exists():
                    continue
                subject = Subject.objects.filter(pk=subject_id).first()
                if subject is None:
                    continue
                assignment = assignments.get((classroom_id, subject_id))
                if assignment is not None and assignment.teacher_id != teacher.pk:
                    busy.append(f"{subject.name} in {room.display_name}")
                    continue
                if assignment is None:
                    try:
                        with transaction.atomic():
                            assignment = TeacherAssignment.objects.create(
                                teacher=teacher,
                                classroom=room,
                                subject=subject,
                                session=session,
                            )
                    except IntegrityError:
                        assignment = TeacherAssignment.objects.filter(
                            classroom=room, subject=subject, session=session
                        ).first()
                        if assignment is None or assignment.teacher_id != teacher.pk:
                            busy.append(f"{subject.name} in {room.display_name}")
                            continue
                    else:
                        log(
                            request.user,
                            "assignment.self_registered",
                            obj=assignment,
                            detail={"classroom": room.display_name, "subject": subject.name},
                            request=request,
                        )
                        assignments[(classroom_id, subject_id)] = assignment
                get_or_create_sheet(assignment, term)
                ready.append(f"{subject.name} in {room.display_name}")
        if ready:
            messages.success(
                request,
                f"{len(ready)} record sheet{'s' if len(ready) != 1 else ''} ready: "
                + "; ".join(ready) + ".",
            )
        if busy:
            messages.warning(
                request,
                "Already taken by another teacher: " + "; ".join(busy)
                + ". Ask the administrator to change the allocation.",
            )
        if not ready and not busy:
            messages.info(request, "No subjects were selected.")
        if request.POST.get("is_form_teacher"):
            form_class = next(
                (item for item in rooms if str(item.pk) == request.POST.get("form_class")), None
            )
            code = request.POST.get("form_code") or ""
            existing = (
                FormTeacherAssignment.objects.filter(
                    classroom=form_class, session=session
                ).select_related("teacher__user").first()
                if form_class is not None
                else None
            )
            if form_class is None:
                messages.error(request, "Choose the class you are the form teacher of.")
            elif existing is not None and existing.teacher_id != teacher.pk:
                messages.error(
                    request,
                    f"{existing.teacher.full_name} is already the form teacher of "
                    f"{form_class.display_name}. Ask the administrator to change it.",
                )
            elif not form_class.form_code_hash:
                messages.error(
                    request,
                    f"{form_class.display_name} has no form teacher code yet. "
                    "Ask the school administrator for one.",
                )
            elif not check_password(code, form_class.form_code_hash):
                messages.error(
                    request, f"That is not the form teacher code for {form_class.display_name}."
                )
            else:
                FormTeacherAssignment.objects.update_or_create(
                    classroom=form_class, session=session, defaults={"teacher": teacher}
                )
                log(
                    request.user, "form_teacher.claimed",
                    detail={"classroom": form_class.display_name}, request=request,
                )
                messages.success(
                    request,
                    f"You are now the form teacher of {form_class.display_name}. "
                    "Your class folder is on the home screen.",
                )
        return redirect(_after_lesson_redirect(request.user, "/m/"))

    return render(
        request,
        "mobile/setup.html",
        {
            "active": "setup",
            "teacher": teacher,
            "session": session,
            "term": term,
            "groups": groups,
            "my_form_classes": my_form_classes,
            "rooms": rooms,
        },
    )


@login_required(login_url="/login/")
def form_class_list(request):
    session, term = _active_term()
    assignments = _form_teacher_classes(request.user, session)
    entries = []
    for assignment in assignments:
        room = assignment.classroom
        entries.append(
            {
                "assignment": assignment,
                "students": Enrollment.objects.filter(session=session, classroom=room).count()
                if session
                else 0,
                "sheets": ScoreSheet.objects.filter(term=term, assignment__classroom=room).count()
                if term
                else 0,
            }
        )
    return render(
        request,
        "mobile/form_classes.html",
        {
            "active": "form",
            "session": session,
            "term": term,
            "entries": entries,
            "staff_view": request.user.can_review_results,
        },
    )


@login_required(login_url="/login/")
def form_class_folder(request, pk):
    session, term = _active_term()
    classroom = get_object_or_404(Classroom.objects.select_related("school_class"), pk=pk)
    may_view, may_write = _class_access(request.user, classroom, session)
    if not may_view:
        raise PermissionDenied("Only the form teacher can open this class folder.")
    enrollments = (
        Enrollment.objects.filter(session=session, classroom=classroom)
        .select_related("student")
        .order_by("student__surname", "student__first_name")
        if session
        else []
    )
    summaries = (
        {item.student_id: item for item in ResultSummary.objects.filter(term=term, classroom=classroom)}
        if term
        else {}
    )
    students = [
        {"student": enrollment.student, "summary": summaries.get(enrollment.student_id)}
        for enrollment in enrollments
    ]
    sheets = (
        ScoreSheet.objects.filter(term=term, assignment__classroom=classroom)
        .select_related("assignment__subject", "assignment__teacher__user")
        .annotate(scored=Count("entries", filter=Q(entries__status="SCORED")))
        .order_by("assignment__subject__name")
        if term
        else []
    )
    form_teacher = (
        FormTeacherAssignment.objects.filter(classroom=classroom, session=session)
        .select_related("teacher__user")
        .first()
        if session
        else None
    )
    return render(
        request,
        "mobile/class_folder.html",
        {
            "active": "form",
            "classroom": classroom,
            "session": session,
            "term": term,
            "students": students,
            "sheets": sheets,
            "form_teacher": form_teacher,
            "may_write": may_write,
        },
    )


def _json_aware_login_required(view):
    """Redirect browsers, but tell the autosave queue that it must sign in."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.user.is_authenticated:
            return view(request, *args, **kwargs)
        if request.content_type and "application/json" in request.content_type:
            return JsonResponse({"error": "Sign in required."}, status=401)
        return redirect("/login/")

    return wrapper


@_json_aware_login_required
def form_student_sheet(request, pk, student_pk):
    session, term = _active_term()
    classroom = get_object_or_404(Classroom.objects.select_related("school_class"), pk=pk)
    may_view, may_write = _class_access(request.user, classroom, session)
    if not may_view:
        if request.method == "POST" and request.content_type and "application/json" in request.content_type:
            return JsonResponse(
                {"error": "Only the form teacher can open this result sheet."}, status=403
            )
        raise PermissionDenied("Only the form teacher can open this result sheet.")
    if session is None or term is None:
        messages.error(request, "No term is active.")
        return redirect(f"/m/class/{classroom.pk}/")
    enrollment = get_object_or_404(
        Enrollment.objects.select_related("student"),
        session=session,
        classroom=classroom,
        student_id=student_pk,
    )
    student = enrollment.student
    results = list(
        SubjectResult.objects.filter(student=student, session=session, term=term)
        .select_related("subject")
        .order_by("subject__name")
    )
    summary = ResultSummary.objects.filter(student=student, term=term).first()
    if summary is None:
        summary = compute_summary(student, session, term, classroom)
    values = {
        "present": summary.attendance_present,
        "total": summary.attendance_total,
        "class_remark": summary.class_teacher_remark,
        "principal_remark": summary.principal_remark,
    }
    if request.method == "POST":
        is_json = bool(request.content_type) and "application/json" in request.content_type
        if not may_write:
            if is_json:
                return JsonResponse(
                    {"error": "Only the form teacher or an administrator can write remarks."},
                    status=403,
                )
            raise PermissionDenied("Only the form teacher or an administrator can write remarks.")
        if is_json:
            try:
                data = json.loads(request.body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return JsonResponse({"error": "The saved remarks could not be read."}, status=400)
            if not isinstance(data, dict) or any(key not in data for key in REMARK_FIELDS):
                return JsonResponse(
                    {"error": "Send days present, total school days and both remarks."},
                    status=400,
                )
        else:
            data = request.POST
        values = _remark_values(data)
        present, total, class_remark, principal_remark, errors = _validate_remarks(values)
        if errors:
            if is_json:
                return JsonResponse({"error": " ".join(errors), "errors": errors}, status=400)
            for error in errors:
                messages.error(request, error)
        else:
            _store_remarks(
                request, summary, classroom, student,
                present, total, class_remark, principal_remark,
            )
            if is_json:
                return JsonResponse(
                    {
                        "saved": {
                            "present": present,
                            "total": total,
                            "class_remark": class_remark,
                            "principal_remark": principal_remark,
                        },
                        "saved_at": timezone.localtime().isoformat(),
                    }
                )
            messages.success(request, f"Remarks saved for {student.full_name}.")
            return redirect(f"/m/class/{classroom.pk}/student/{student.pk}/")
    return render(
        request,
        "mobile/student_result.html",
        {
            "active": "form",
            "classroom": classroom,
            "session": session,
            "term": term,
            "student": student,
            "results": results,
            "summary": summary,
            "values": values,
            "may_write": may_write,
        },
    )


def _recompute_class(session, term, classroom):
    """Refresh every result in one class from the scores teachers entered."""
    links = list(
        ClassSubject.objects.filter(classroom=classroom).select_related("subject")
    )
    enrollments = list(
        Enrollment.objects.filter(session=session, classroom=classroom).select_related(
            "student"
        )
    )
    for enrollment in enrollments:
        for link in links:
            compute_subject_result(
                enrollment.student, session, term, link.subject, classroom
            )
        compute_summary(enrollment.student, session, term, classroom)
    recompute_positions(session, term, classroom)
    return enrollments


def _print_access(request, classroom, session):
    _may_view, may_write = _class_access(request.user, classroom, session)
    if not may_write:
        raise PermissionDenied(
            "Only the form teacher or an administrator can print report cards for this class."
        )


@login_required(login_url="/login/")
def form_class_print(request, pk):
    """Form teacher prints her class's report cards from her phone.

    Scores are recalculated fresh from whatever subject teachers have saved
    on the host, so printing never waits on the old submit/approve/publish
    chain. Incomplete results are named on the confirmation page and marked
    "Incomplete" on their cards.
    """
    session, term = _active_term()
    classroom = get_object_or_404(Classroom.objects.select_related("school_class"), pk=pk)
    _print_access(request, classroom, session)
    if session is None or term is None:
        messages.error(request, "No term is active yet, so there is nothing to print.")
        return redirect(f"/m/class/{classroom.pk}/")
    _recompute_class(session, term, classroom)
    summaries = list(
        ResultSummary.objects.filter(term=term, classroom=classroom)
        .select_related("student", "session", "term__session", "classroom__school_class")
        .order_by("position", "student__surname", "student__first_name")
    )
    if request.GET.get("download") == "1":
        if not summaries:
            messages.error(request, "No students are enrolled in this class yet.")
            return redirect(f"/m/class/{classroom.pk}/")
        buffer = BytesIO()
        with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
            for summary in summaries:
                payload, _context = render_report_pdf(summary)
                archive.writestr(pdf_filename(summary), payload)
        log(
            request.user,
            "report.mobile_bulk_download",
            detail={
                "class": classroom.display_name,
                "term": str(term),
                "count": len(summaries),
            },
            request=request,
        )
        filename = f"ReportCards_{classroom.display_name}_{term.name}_{term.session.name}.zip"
        response = HttpResponse(buffer.getvalue(), content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="{filename.replace(" ", "_")}"'
        return response
    incomplete = [
        summary
        for summary in summaries
        if not (summary.subjects_offered and summary.subjects_complete >= summary.subjects_offered)
    ]
    return render(
        request,
        "mobile/class_print.html",
        {
            "active": "form",
            "classroom": classroom,
            "session": session,
            "term": term,
            "summaries": summaries,
            "incomplete": incomplete,
            "ready_count": len(summaries) - len(incomplete),
        },
    )


@login_required(login_url="/login/")
def form_student_print(request, pk, student_pk):
    """Print one student's report card from the form teacher's folder."""
    session, term = _active_term()
    classroom = get_object_or_404(Classroom.objects.select_related("school_class"), pk=pk)
    _print_access(request, classroom, session)
    if session is None or term is None:
        messages.error(request, "No term is active yet, so there is nothing to print.")
        return redirect(f"/m/class/{classroom.pk}/")
    enrollment = get_object_or_404(
        Enrollment.objects.select_related("student"),
        session=session,
        classroom=classroom,
        student_id=student_pk,
    )
    student = enrollment.student
    recompute_student(student, session, term, classroom)
    summary = get_object_or_404(
        ResultSummary.objects.select_related(
            "student", "session", "term__session", "classroom__school_class"
        ),
        student=student,
        term=term,
    )
    payload, _context = render_report_pdf(summary)
    log(
        request.user,
        "report.mobile_download",
        detail={"student": summary.student.student_id, "term": str(term)},
        request=request,
    )
    response = HttpResponse(payload, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{pdf_filename(summary)}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required(login_url="/login/")
def assistant(request):
    """Ask CHERITH: offline, on-host answers about using this app.

    Works server-rendered with ?q= (no JavaScript needed) and as JSON
    (?format=json) for the chat-style progressive enhancement.
    """
    question = (request.GET.get("q") or "").strip()
    if question:
        answer = answer_question(question)
    else:
        answer = {
            "id": "welcome",
            "title": "Ask me how anything works in this app",
            "steps": [
                "Type your question in your own words — for example “How do I import Excel results?” or “Where do I print report cards?”",
                "I answer from this app itself and show you exactly where to tap. No internet or data is used.",
                "New here? Start with the quick lesson, then Score Sheet → What class? → subject → names.",
            ],
            "links": [
                ("Replay the quick lesson", "/m/lesson/"),
                ("Go to Score Sheet", "/m/sheets/"),
                ("Full How to Use guide", "/m/help/"),
            ],
            "suggestions": DEFAULT_SUGGESTIONS,
        }
    if request.GET.get("format") == "json":
        return JsonResponse({"question": question, **answer})
    return render(
        request,
        "mobile/assistant.html",
        {
            "active": "assistant",
            "question": question,
            "answer": answer,
            "suggestions": answer.get("suggestions") or DEFAULT_SUGGESTIONS,
        },
    )


@login_required(login_url="/login/")
def help_page(request):
    teacher = getattr(request.user, "teacher_profile", None)
    return render(
        request,
        "mobile/help.html",
        {"active": "help", "teacher": teacher},
    )


@login_required(login_url="/login/")
def pending(request):
    return render(request, "mobile/pending.html", {"active": "pending"})


@login_required(login_url="/login/")
def profile(request):
    teacher = getattr(request.user, "teacher_profile", None)
    errors = {}
    if request.method == "POST":
        current = request.POST.get("current_password", "")
        new1 = request.POST.get("new_password1", "")
        new2 = request.POST.get("new_password2", "")
        if not request.user.check_password(current):
            errors["current_password"] = "That is not your current password."
        elif new1 != new2:
            errors["new_password2"] = "The two new passwords do not match."
        else:
            try:
                validate_password(new1, request.user)
            except ValidationError as exc:
                errors["new_password1"] = " ".join(exc.messages)
        if not errors:
            request.user.set_password(new1)
            request.user.save(update_fields=["password"])
            update_session_auth_hash(request, request.user)
            log(request.user, "account.password_changed", obj=request.user, request=request)
            messages.success(request, "Password changed. Use the new password next time you sign in.")
            return redirect("/m/profile/")
        messages.error(request, "The password was not changed. Check the messages below.")
    return render(
        request,
        "mobile/profile.html",
        {
            "active": "profile",
            "teacher": teacher,
            "server_url": server_base_url(request),
            "app_version": settings.APP_VERSION,
            "errors": errors,
        },
    )


def offline(request):
    return render(request, "mobile/offline.html")


def service_worker(request):
    path = Path(settings.STATIC_SRC_DIR) / "mobile" / "sw.js"
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return HttpResponse("Service worker not available.", status=404, content_type="text/plain")
    response = HttpResponse(content, content_type="application/javascript")
    response["Service-Worker-Allowed"] = "/m/"
    response["Cache-Control"] = "no-cache"
    return response


def manifest(request):
    from config.branding import PRODUCT_NAME, PRODUCT_SHORT
    from school.models import SchoolSettings

    school = SchoolSettings.get()
    name = f"{school.name or PRODUCT_NAME} — Teacher Portal"
    return JsonResponse(
        {
            "id": "/m/",
            "name": name,
            "short_name": PRODUCT_SHORT,
            "description": "Enter and submit scores securely over the school network.",
            "start_url": "/m/",
            "scope": "/m/",
            "display": "standalone",
            "orientation": "portrait",
            "background_color": "#f4f6fa",
            "theme_color": "#0b2545",
            "icons": [
                {"src": "/static/img/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                {"src": "/static/img/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                {"src": "/static/img/favicon.svg", "sizes": "any", "type": "image/svg+xml"},
            ],
        },
        content_type="application/manifest+json",
    )
