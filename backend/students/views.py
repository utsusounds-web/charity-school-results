import uuid
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from academics.models import AcademicSession, Classroom, Enrollment
from accounts.decorators import staff_required
from audit.services import log
from results.models import ResultSummary
from scoring.models import ScoreEntry
from students.forms import PromotionForm, StudentForm
from students.models import PromotionRecord, Student
from students.services import (
    build_template,
    create_enrollment,
    export_students_workbook,
    parse_student_file,
    save_import_rows,
)


@staff_required
def student_list(request):
    query = request.GET.get("q", "").strip()
    classroom_id = request.GET.get("classroom", "")
    status = request.GET.get("status", "")
    students = Student.objects.select_related("classroom__school_class", "house")
    if query:
        students = students.filter(
            Q(first_name__icontains=query)
            | Q(surname__icontains=query)
            | Q(middle_name__icontains=query)
            | Q(student_id__icontains=query)
            | Q(admission_number__icontains=query)
        )
    if classroom_id:
        students = students.filter(classroom_id=classroom_id)
    if status:
        students = students.filter(status=status)
    paginator = Paginator(students, 25)
    page = paginator.get_page(request.GET.get("page"))
    querystring = request.GET.copy()
    querystring.pop("page", None)
    return render(
        request,
        "students/list.html",
        {
            "page_obj": page,
            "query": query,
            "classroom_id": classroom_id,
            "status": status,
            "classrooms": Classroom.objects.filter(is_active=True).select_related("school_class"),
            "status_choices": Student.Status.choices,
            "total": paginator.count,
            "querystring": querystring.urlencode(),
        },
    )


@staff_required
def student_detail(request, pk):
    student = get_object_or_404(
        Student.objects.select_related("classroom__school_class", "house"), pk=pk
    )
    enrollments = student.enrollments.select_related("classroom__school_class", "session")
    summaries = student.result_summaries.select_related("term__session", "classroom").order_by(
        "-term__session__start_date", "-term__number"
    )
    results = student.subject_results.select_related("subject", "term__session").order_by(
        "-term__session__start_date", "subject__name"
    )
    return render(
        request,
        "students/detail.html",
        {
            "student": student,
            "enrollments": enrollments,
            "summaries": summaries,
            "results": results,
            "promotions": student.promotion_records.select_related("from_classroom", "to_classroom"),
        },
    )


@staff_required
def student_create(request):
    form = StudentForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        student = form.save()
        session = AcademicSession.objects.filter(is_active=True).first()
        if student.classroom and session:
            create_enrollment(student, student.classroom, session)
        log(request.user, "student.created", obj=student, detail={"name": student.full_name}, request=request)
        messages.success(request, f"{student.full_name} registered as {student.student_id}.")
        return redirect(f"/students/{student.pk}/")
    return render(request, "students/form.html", {"form": form, "title": "Register student"})


@staff_required
def student_edit(request, pk):
    student = get_object_or_404(Student, pk=pk)
    form = StudentForm(request.POST or None, request.FILES or None, instance=student)
    if request.method == "POST" and form.is_valid():
        student = form.save()
        session = AcademicSession.objects.filter(is_active=True).first()
        if student.classroom and session:
            enrollment, _ = Enrollment.objects.get_or_create(
                student=student, session=session, defaults={"classroom": student.classroom}
            )
        log(request.user, "student.updated", obj=student, detail={"name": student.full_name}, request=request)
        messages.success(request, "Student record updated.")
        return redirect(f"/students/{student.pk}/")
    return render(
        request, "students/form.html", {"form": form, "title": f"Edit {student.full_name}", "student": student}
    )


@staff_required
def student_bulk_create(request):
    """Quick-entry grid: register a whole class without leaving one page."""
    from students.services import BULK_FIELDS, bulk_create_students

    classrooms = Classroom.objects.filter(is_active=True).select_related("school_class")
    classroom_id = request.POST.get("classroom") or request.GET.get("classroom") or ""
    classroom = classrooms.filter(pk=classroom_id).first() if classroom_id else None
    problems = []
    rows = []
    if request.method == "POST":
        columns = {field: request.POST.getlist(field) for field in BULK_FIELDS}
        count = max((len(values) for values in columns.values()), default=0)
        rows = [
            {field: (columns[field][index] if index < len(columns[field]) else "") for field in BULK_FIELDS}
            for index in range(count)
        ]
        if classroom_id and classroom is None:
            messages.error(request, "Choose a class that exists.")
        created, problems = bulk_create_students(rows, classroom, request.user, request=request)
        if created:
            request.session["student_bulk_result"] = {
                "created": [
                    {"pk": student.pk, "name": student.full_name, "student_id": student.student_id}
                    for student in created
                ],
                "classroom": classroom.display_name if classroom else "",
            }
            request.session["student_bulk_problems"] = problems
            messages.success(
                request,
                f"{len(created)} student{'s' if len(created) != 1 else ''} added"
                + (f" to {classroom.display_name}." if classroom else "."),
            )
            return redirect("/students/add-many/done/")
        if problems:
            messages.error(request, "No students were added. Check the highlighted details below.")
    return render(
        request,
        "students/bulk.html",
        {
            "classrooms": classrooms,
            "classroom_id": str(classroom_id or ""),
            "rows": rows,
            "problems": problems,
            "fields": BULK_FIELDS,
        },
    )


@staff_required
def student_bulk_done(request):
    result = request.session.pop("student_bulk_result", None)
    problems = request.session.pop("student_bulk_problems", [])
    if not result:
        return redirect("/students/add-many/")
    return render(
        request,
        "students/bulk_done.html",
        {"created": result["created"], "classroom": result["classroom"], "problems": problems},
    )


@staff_required
def import_students(request):
    if request.method == "POST" and request.POST.get("confirm") == "1":
        token = request.POST.get("token", "")
        temp_path = Path(settings.DATA_DIR) / "tmp" / f"students-{token}.xlsx"
        if not token or not temp_path.is_file():
            messages.error(request, "The uploaded file expired. Upload it again.")
            return redirect("/students/import/")
        with open(temp_path, "rb") as handle:
            rows = parse_student_file(handle)
        created, skipped = save_import_rows(rows, request.user, request=request)
        temp_path.unlink(missing_ok=True)
        messages.success(request, f"{len(created)} students imported, {len(skipped)} skipped.")
        return render(
            request,
            "students/import_result.html",
            {"created": created, "skipped": skipped},
        )
    if request.method == "POST" and request.FILES.get("file"):
        upload = request.FILES["file"]
        if not upload.name.lower().endswith((".xlsx", ".xlsm")):
            messages.error(request, "Upload an Excel .xlsx file.")
            return redirect("/students/import/")
        token = uuid.uuid4().hex
        temp_path = Path(settings.DATA_DIR) / "tmp" / f"students-{token}.xlsx"
        with open(temp_path, "wb") as handle:
            for chunk in upload.chunks():
                handle.write(chunk)
        try:
            rows = parse_student_file(str(temp_path))
        except Exception as exc:  # openpyxl raises several types for corrupt files
            temp_path.unlink(missing_ok=True)
            messages.error(request, f"Could not read the file: {exc}")
            return redirect("/students/import/")
        valid = [row for row in rows if not row["errors"]]
        duplicates = [row for row in rows if row["duplicate"]]
        return render(
            request,
            "students/import_preview.html",
            {
                "rows": rows,
                "token": token,
                "valid_count": len(valid),
                "duplicate_count": len(duplicates),
                "error_count": len([row for row in rows if row["errors"] and not row["duplicate"]]),
            },
        )
    return render(request, "students/import.html")


@staff_required
def import_template(request):
    response = HttpResponse(
        build_template(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="students_import_template.xlsx"'
    return response


@staff_required
def export_students(request):
    students = Student.objects.select_related("classroom__school_class").all()
    query = request.GET.get("q", "").strip()
    if query:
        students = students.filter(
            Q(first_name__icontains=query)
            | Q(surname__icontains=query)
            | Q(student_id__icontains=query)
            | Q(admission_number__icontains=query)
        )
    if request.GET.get("classroom"):
        students = students.filter(classroom_id=request.GET["classroom"])
    response = HttpResponse(
        export_students_workbook(students),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="students.xlsx"'
    return response


@staff_required
def promote_students(request):
    active_session = AcademicSession.objects.filter(is_active=True).first()
    student = None
    classroom = None
    if request.GET.get("student"):
        student = get_object_or_404(Student, pk=request.GET["student"])
        classroom = student.classroom
    elif request.GET.get("classroom"):
        classroom = get_object_or_404(Classroom, pk=request.GET["classroom"])
    form = PromotionForm(request.POST or None)
    if form.is_valid():
        action = form.cleaned_data["action"]
        to_session = form.cleaned_data["to_session"]
        target = form.cleaned_data.get("target_classroom")
        note = form.cleaned_data.get("note", "")
        from_session = form.cleaned_data["from_session"]
        if student is not None:
            students = [student]
        elif classroom is not None:
            students = [
                e.student
                for e in Enrollment.objects.filter(
                    session=from_session, classroom=classroom
                ).select_related("student")
            ]
        else:
            messages.error(request, "Choose a class or open a student record first.")
            return redirect("/students/")
        if not students:
            messages.warning(request, "No students matched that class and session.")
            return redirect("/students/promote/")
        with transaction.atomic():
            for current in students:
                old_classroom = current.classroom
                if action in ("PROMOTED", "REPEATED") and target:
                    Enrollment.objects.update_or_create(
                        student=current, session=to_session,
                        defaults={"classroom": target},
                    )
                    current.classroom = target
                    if action == "PROMOTED":
                        current.status = Student.Status.ACTIVE
                    current.save(update_fields=["classroom", "status", "updated_at"])
                elif action == "GRADUATED":
                    current.status = Student.Status.GRADUATED
                    current.save(update_fields=["status", "updated_at"])
                elif action == "WITHDRAWN":
                    current.status = Student.Status.WITHDRAWN
                    current.save(update_fields=["status", "updated_at"])
                PromotionRecord.objects.create(
                    student=current,
                    from_session=from_session,
                    to_session=to_session if action in ("PROMOTED", "REPEATED") else None,
                    from_classroom=old_classroom,
                    to_classroom=target if action in ("PROMOTED", "REPEATED") else None,
                    action=action,
                    note=note,
                    performed_by=request.user,
                )
            log(
                request.user, "students.promoted",
                detail={"action": action, "count": len(students)},
                request=request,
            )
        messages.success(request, f"{len(students)} student(s) updated.")
        return redirect("/students/")
    return render(
        request,
        "students/promote.html",
        {
            "form": form,
            "student": student,
            "classroom": classroom,
            "active_session": active_session,
            "classrooms": Classroom.objects.filter(is_active=True).select_related("school_class"),
        },
    )
