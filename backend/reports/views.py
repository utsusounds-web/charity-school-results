from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from academics.models import Classroom, Term
from accounts.decorators import staff_required
from audit.services import log
from results.models import ResultSummary
from results.services import clean_remark as _clean_remark
from results.services import parse_attendance as _parse_attendance

from .services import build_report_context, pdf_filename, render_report_pdf


def _active_term():
    return Term.objects.filter(is_active=True).select_related("session").first()


def _visible_terms():
    return (
        Term.objects.select_related("session")
        .order_by(F("session__start_date").desc(nulls_last=True), "-session__name", "number")
    )


def _published_summary(pk):
    return get_object_or_404(
        ResultSummary.objects.select_related(
            "student", "session", "term__session", "classroom__school_class"
        ),
        pk=pk,
        status=ResultSummary.Status.PUBLISHED,
    )


@staff_required
def report_index(request):
    terms = list(_visible_terms())
    active = _active_term()
    term_id = request.GET.get("term") or (active.pk if active else (terms[0].pk if terms else None))
    term = next((item for item in terms if str(item.pk) == str(term_id)), None)
    classrooms = []
    selected = None
    summaries = []
    classroom_id = request.GET.get("classroom") or ""
    if term:
        classrooms = (
            Classroom.objects.filter(is_active=True)
            .select_related("school_class")
            .annotate(
                published=Count(
                    "result_summaries",
                    filter=Q(
                        result_summaries__term=term,
                        result_summaries__status=ResultSummary.Status.PUBLISHED,
                    ),
                ),
            )
            .order_by("school_class__sort_order", "school_class__name", "arm")
        )
        if classroom_id:
            selected = next((room for room in classrooms if str(room.pk) == classroom_id), None)
            if selected:
                summaries = list(
                    ResultSummary.objects.filter(
                        term=term,
                        classroom=selected,
                        status=ResultSummary.Status.PUBLISHED,
                    )
                    .select_related("student")
                    .order_by("position", "student__surname", "student__first_name")
                )
    total_published = sum(room.published for room in classrooms)
    incomplete_published = sum(
        summary.subjects_offered and summary.subjects_complete < summary.subjects_offered
        for summary in summaries
    )
    return render(
        request,
        "reports/index.html",
        {
            "terms": terms,
            "term": term,
            "term_id": term.pk if term else "",
            "classrooms": classrooms,
            "selected": selected,
            "summaries": summaries,
            "total_published": total_published,
            "incomplete_published": incomplete_published,
            "can_edit_remarks": True,
        },
    )


@staff_required
def report_preview(request, pk):
    summary = _published_summary(pk)
    context = build_report_context(summary)
    return render(request, "reports/preview.html", context)


@staff_required
def report_pdf(request, pk):
    summary = _published_summary(pk)
    payload, _context = render_report_pdf(summary)
    log(
        request.user,
        "report.download",
        detail={"student": summary.student.student_id, "term": str(summary.term)},
        request=request,
    )
    response = HttpResponse(payload, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{pdf_filename(summary)}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


@staff_required
def class_pdf(request, classroom_id):
    term = get_object_or_404(Term, pk=request.GET.get("term") or 0)
    classroom = get_object_or_404(Classroom.objects.select_related("school_class"), pk=classroom_id)
    summaries = (
        ResultSummary.objects.filter(
            term=term, classroom=classroom, status=ResultSummary.Status.PUBLISHED
        )
        .select_related("student", "session", "term__session", "classroom__school_class")
        .order_by("position", "student__surname", "student__first_name")
    )
    if not summaries:
        messages.error(request, "No published results for that class and term yet.")
        return redirect(f"/reports/?term={term.pk}&classroom={classroom.pk}")
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for summary in summaries:
            payload, _context = render_report_pdf(summary)
            archive.writestr(pdf_filename(summary), payload)
    log(
        request.user,
        "reports.bulk_download",
        detail={"class": classroom.display_name, "term": str(term), "count": summaries.count()},
        request=request,
    )
    filename = f"ReportCards_{classroom.display_name}_{term.name}_{term.session.name}.zip"
    response = HttpResponse(buffer.getvalue(), content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="{filename.replace(" ", "_")}"'
    return response


@staff_required
def remarks(request):
    terms = list(_visible_terms())
    active = _active_term()
    term_id = request.GET.get("term") or request.POST.get("term") or (
        active.pk if active else (terms[0].pk if terms else "")
    )
    term = get_object_or_404(Term, pk=term_id) if term_id else None
    classrooms = Classroom.objects.filter(is_active=True).select_related("school_class").order_by(
        "school_class__sort_order", "school_class__name", "arm"
    )
    classroom_id = request.GET.get("classroom") or request.POST.get("classroom") or ""
    classroom = next((room for room in classrooms if str(room.pk) == classroom_id), None)
    summaries = []
    if term and classroom:
        summaries = list(
            ResultSummary.objects.filter(term=term, classroom=classroom)
            .select_related("student")
            .order_by("position", "student__surname", "student__first_name")
        )

    if request.method == "POST":
        if not summaries:
            messages.error(request, "Choose a term and class before saving remarks.")
            return redirect("/reports/remarks/")
        errors = []
        updates = {}
        for summary in summaries:
            present, total, attendance_error = _parse_attendance(
                request.POST.get(f"present_{summary.pk}"),
                request.POST.get(f"total_{summary.pk}"),
            )
            class_remark, remark_error = _clean_remark(
                request.POST.get(f"class_remark_{summary.pk}")
            )
            principal = summary.principal_remark
            principal_error = ""
            if request.user.is_school_admin:
                principal, principal_error = _clean_remark(
                    request.POST.get(f"principal_remark_{summary.pk}")
                )
            for error in (attendance_error, remark_error, principal_error):
                if error and error not in errors:
                    errors.append(error)
            updates[summary.pk] = (present, total, class_remark, principal)
        if errors:
            for error in errors:
                messages.error(request, error)
            return redirect(f"/reports/remarks/?term={term.pk}&classroom={classroom.pk}")
        with transaction.atomic():
            changed = 0
            for summary in summaries:
                present, total, class_remark, principal = updates[summary.pk]
                if (
                    summary.attendance_present != present
                    or summary.attendance_total != total
                    or summary.class_teacher_remark != class_remark
                    or summary.principal_remark != principal
                ):
                    summary.attendance_present = present
                    summary.attendance_total = total
                    summary.class_teacher_remark = class_remark
                    summary.principal_remark = principal
                    summary.save(
                        update_fields=[
                            "attendance_present",
                            "attendance_total",
                            "class_teacher_remark",
                            "principal_remark",
                        ]
                    )
                    changed += 1
            if changed:
                log(
                    request.user,
                    "result.remarks",
                    detail={
                        "class": classroom.display_name,
                        "term": str(term),
                        "students": changed,
                    },
                    request=request,
                )
        if changed:
            messages.success(request, f"Remarks saved for {changed} student(s).")
        else:
            messages.info(request, "No changes to save.")
        return redirect(f"/reports/remarks/?term={term.pk}&classroom={classroom.pk}")

    return render(
        request,
        "reports/remarks.html",
        {
            "terms": terms,
            "term": term,
            "term_id": term.pk if term else "",
            "classrooms": classrooms,
            "classroom": classroom,
            "classroom_id": classroom.pk if classroom else "",
            "summaries": summaries,
            "is_admin": request.user.is_school_admin,
        },
    )
