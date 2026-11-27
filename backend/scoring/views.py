from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404, redirect, render

from academics.models import AcademicSession, Classroom, Enrollment, TeacherAssignment
from accounts.decorators import staff_required
from assessments.models import categories_for
from audit.services import log
from results.models import ResultSummary
from scoring.models import ScoreEntry, ScoreSheet
from scoring.services import (
    approve_sheet,
    get_or_create_sheet,
    lock_sheet,
    mark_under_review,
    publish_term,
    reopen_sheet,
    return_sheet,
)


def _active_term():
    session = AcademicSession.objects.filter(is_active=True).first()
    return session, (session.terms.filter(is_active=True).first() if session else None)


@staff_required
def monitor(request):
    session, term = _active_term()
    session_id = request.GET.get("session") or (session.pk if session else "")
    term_id = request.GET.get("term") or (term.pk if term else "")
    selected_session = AcademicSession.objects.filter(pk=session_id).first() if session_id else None
    terms = selected_session.terms.all() if selected_session else []
    status = request.GET.get("status", "")
    classroom = request.GET.get("classroom", "")
    sheets = ScoreSheet.objects.select_related(
        "assignment__classroom__school_class", "assignment__subject", "assignment__teacher__user", "term", "session"
    )
    if session_id:
        sheets = sheets.filter(session_id=session_id)
    if term_id:
        sheets = sheets.filter(term_id=term_id)
    if status:
        sheets = sheets.filter(status=status)
    if classroom:
        sheets = sheets.filter(assignment__classroom_id=classroom)
    if request.GET.get("q"):
        query = request.GET["q"]
        sheets = sheets.filter(
            Q(assignment__subject__name__icontains=query)
            | Q(assignment__teacher__user__first_name__icontains=query)
            | Q(assignment__teacher__user__last_name__icontains=query)
            | Q(assignment__classroom__school_class__name__icontains=query)
        )
    counts = {
        row["status"]: row["total"]
        for row in ScoreSheet.objects.filter(
            session_id=session_id or None, term_id=term_id or None
        ).values("status").annotate(total=Count("id"))
    } if (session_id or term_id) else {}
    counts["PENDING"] = counts.get("DRAFT", 0) + counts.get("RETURNED", 0)
    counts["FINAL"] = counts.get("APPROVED", 0) + counts.get("PUBLISHED", 0) + counts.get("LOCKED", 0)
    return render(
        request,
        "scoring/monitor.html",
        {
            "sheets": sheets,
            "sessions": AcademicSession.objects.all(),
            "terms": terms,
            "session_id": str(session_id),
            "term_id": str(term_id),
            "status": status,
            "classroom": classroom,
            "classrooms": Classroom.objects.filter(is_active=True).select_related("school_class"),
            "status_choices": ScoreSheet.Status.choices,
            "counts": counts,
            "query": request.GET.get("q", ""),
            "active_term": term,
        },
    )


@staff_required
def generate_sheets(request):
    if request.method != "POST":
        return redirect("/score-sheets/")
    session, term = _active_term()
    term_id = request.POST.get("term") or (term.pk if term else None)
    if not term_id:
        messages.error(request, "Activate a term before generating score sheets.")
        return redirect("/score-sheets/")
    from academics.models import Term

    term = get_object_or_404(Term, pk=term_id)
    assignments = TeacherAssignment.objects.filter(session=term.session).select_related(
        "classroom", "subject", "teacher"
    )
    created = 0
    for assignment in assignments:
        _, was_created = get_or_create_sheet(assignment, term)
        created += int(was_created)
    log(request.user, "sheets.generated", detail={"created": created, "term": str(term)}, request=request)
    messages.success(request, f"{created} new score sheet(s) prepared for {term}.")
    return redirect(f"/score-sheets/?session={term.session_id}&term={term.pk}")


@staff_required
def review_list(request):
    session, term = _active_term()
    session_id = request.GET.get("session") or (session.pk if session else "")
    term_id = request.GET.get("term") or (term.pk if term else "")
    selected_session = AcademicSession.objects.filter(pk=session_id).first() if session_id else None
    terms = selected_session.terms.all() if selected_session else []
    sheets = ScoreSheet.objects.select_related(
        "assignment__classroom__school_class", "assignment__subject", "assignment__teacher__user", "term"
    )
    if session_id:
        sheets = sheets.filter(session_id=session_id)
    if term_id:
        sheets = sheets.filter(term_id=term_id)
    if request.GET.get("status"):
        sheets = sheets.filter(status=request.GET["status"])
    if request.GET.get("classroom"):
        sheets = sheets.filter(assignment__classroom_id=request.GET["classroom"])
    summary = ResultSummary.objects.filter(term_id=term_id) if term_id else ResultSummary.objects.none()
    final_states = [
        ScoreSheet.Status.APPROVED,
        ScoreSheet.Status.PUBLISHED,
        ScoreSheet.Status.LOCKED,
    ]
    term_sheets = (
        ScoreSheet.objects.filter(session_id=session_id, term_id=term_id)
        if term_id
        else ScoreSheet.objects.none()
    )
    stats = {
        "total_sheets": term_sheets.count(),
        "ready_to_publish": term_sheets.filter(status__in=final_states).count(),
        "pending_sheets": term_sheets.exclude(status__in=final_states).count(),
        "incomplete_students": summary.filter(subjects_complete__lt=F("subjects_offered")).count(),
    }
    return render(
        request,
        "results/review.html",
        {
            "sheets": sheets,
            "sessions": AcademicSession.objects.all(),
            "terms": terms,
            "session_id": str(session_id),
            "term_id": str(term_id),
            "classrooms": Classroom.objects.filter(is_active=True).select_related("school_class"),
            "status_choices": ScoreSheet.Status.choices,
            "stats": stats,
            "active_term": term,
            "can_publish": bool(term_id)
            and stats["total_sheets"] > 0
            and stats["pending_sheets"] == 0,
        },
    )


@staff_required
def review_detail(request, pk):
    sheet = get_object_or_404(
        ScoreSheet.objects.select_related(
            "assignment__classroom__school_class", "assignment__subject",
            "assignment__teacher__user", "session", "term",
        ),
        pk=pk,
    )
    categories = list(categories_for(sheet.assignment.classroom, sheet.assignment.subject))
    enrollments = list(
        Enrollment.objects.filter(
            session=sheet.session, classroom=sheet.assignment.classroom
        ).select_related("student").order_by("student__surname", "student__first_name")
    )
    entries = {
        (entry.student_id, entry.category_id): entry
        for entry in sheet.entries.select_related("category").all()
    }
    summaries = {
        summary.student_id: summary
        for summary in ResultSummary.objects.filter(term=sheet.term, classroom=sheet.assignment.classroom)
    }
    rows = []
    complete_students = 0
    for enrollment in enrollments:
        cells = []
        missing_compulsory = 0
        for category in categories:
            entry = entries.get((enrollment.student_id, category.id))
            if entry and entry.status == ScoreEntry.Status.SCORED:
                display = entry.raw_score
            elif entry:
                display = entry.get_status_display()
            else:
                display = "—"
            if category.is_compulsory and not (entry and entry.status == ScoreEntry.Status.SCORED):
                missing_compulsory += 1
            cells.append({"category": category, "entry": entry, "display": display})
        if missing_compulsory == 0 and categories:
            complete_students += 1
        rows.append(
            {
                "student": enrollment.student,
                "cells": cells,
                "missing": missing_compulsory,
                "summary": summaries.get(enrollment.student_id),
            }
        )
    sheet_categories = categories
    missing_total = sum(row["missing"] for row in rows)
    return render(
        request,
        "scoring/review_detail.html",
        {
            "sheet": sheet,
            "categories": sheet_categories,
            "rows": rows,
            "student_count": len(rows),
            "complete_students": complete_students,
            "missing_total": missing_total,
            "history": sheet.approval_history.select_related("actor")[:20],
            "can_review": request.user.can_review_results,
            "can_admin": request.user.is_school_admin,
        },
    )


@staff_required
def sheet_action(request, pk):
    if request.method != "POST":
        return redirect(f"/results/{pk}/")
    sheet = get_object_or_404(ScoreSheet, pk=pk)
    action = request.POST.get("action")
    note = request.POST.get("note", "").strip()
    try:
        if action == "under_review":
            sheet = mark_under_review(sheet, request.user, note)
            messages.success(request, "Score sheet moved under review.")
        elif action == "return":
            sheet = return_sheet(sheet, request.user, note)
            messages.success(request, "Score sheet returned to the teacher for correction.")
        elif action == "approve":
            sheet = approve_sheet(sheet, request.user, note)
            messages.success(request, "Results approved.")
        elif action == "approve_force":
            sheet = approve_sheet(sheet, request.user, note, force=True)
            messages.success(request, "Results approved with an override for missing compulsory scores.")
        elif action == "lock":
            sheet = lock_sheet(sheet, request.user, note)
            messages.success(request, "Results locked.")
        elif action == "reopen":
            sheet = reopen_sheet(sheet, request.user, note)
            messages.success(request, "Results reopened. The teacher can correct the sheet.")
        else:
            messages.error(request, "Unknown action.")
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    return redirect(f"/results/{pk}/")


@staff_required
def publish_results(request):
    if request.method != "POST":
        return redirect("/results/")
    from academics.models import Term

    term = get_object_or_404(Term, pk=request.POST.get("term"))
    if term.session_id != int(request.POST.get("session", 0)):
        messages.error(request, "Choose a valid session and term.")
        return redirect("/results/")
    try:
        count = publish_term(term.session, term, request.user)
        messages.success(request, f"Results published for {count} score sheet(s). Report cards are now official.")
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    return redirect(f"/results/?session={term.session_id}&term={term.pk}")


@login_required(login_url="/login/")
def record_sheet_pdf(request, pk):
    """Printable blank/part-filled record sheet for the teacher of the sheet."""
    from django.http import HttpResponse

    from .record_sheet import record_sheet_filename, render_record_sheet_pdf

    sheet = get_object_or_404(
        ScoreSheet.objects.select_related(
            "assignment__classroom__school_class", "assignment__subject",
            "assignment__teacher__user", "session", "term",
        ),
        pk=pk,
    )
    user = request.user
    allowed = (
        user.is_school_admin
        or user.can_review_results
        or sheet.assignment.teacher.user_id == user.pk
    )
    if not allowed:
        raise PermissionDenied("This record sheet belongs to another teacher.")
    response = HttpResponse(render_record_sheet_pdf(sheet), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{record_sheet_filename(sheet)}"'
    return response


@staff_required
def export_sheet(request, pk):
    import io

    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font

    sheet = get_object_or_404(
        ScoreSheet.objects.select_related("assignment__classroom", "assignment__subject", "term"), pk=pk
    )
    categories = list(categories_for(sheet.assignment.classroom, sheet.assignment.subject))
    enrollments = Enrollment.objects.filter(
        session=sheet.session, classroom=sheet.assignment.classroom
    ).select_related("student").order_by("student__surname", "student__first_name")
    entries = {(e.student_id, e.category_id): e for e in sheet.entries.all()}
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Scores"
    headers = ["Student ID", "Student Name", "Class"] + [c.name for c in categories]
    for index, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=index, value=header)
        cell.font = Font(bold=True)
    for row_index, enrollment in enumerate(enrollments, start=2):
        ws.cell(row=row_index, column=1, value=enrollment.student.student_id)
        ws.cell(row=row_index, column=2, value=enrollment.student.formal_name)
        ws.cell(row=row_index, column=3, value=sheet.assignment.classroom.display_name)
        for col_index, category in enumerate(categories, start=4):
            entry = entries.get((enrollment.student_id, category.id))
            value = entry.raw_score if entry and entry.status == ScoreEntry.Status.SCORED else ""
            ws.cell(row=row_index, column=col_index, value=float(value) if value != "" else "")
    for index in range(1, len(headers) + 1):
        ws.column_dimensions[ws.cell(row=1, column=index).column_letter].width = 18
    buffer = io.BytesIO()
    workbook.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = (
        f'attachment; filename="{sheet.assignment.classroom.display_name}-{sheet.assignment.subject.code}-{sheet.term.name}.xlsx"'.replace(
            " ", "_"
        )
    )
    return response
