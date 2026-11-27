import uuid

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import admin_required, staff_required
from academics.models import AcademicSession, TeacherAssignment
from audit.services import log
from teachers.forms import TeacherForm, TeacherPasswordResetForm
from teachers.models import Teacher
from teachers.services import build_template, parse_teacher_file, save_teacher_rows, temp_path_for


@staff_required
def teacher_list(request):
    query = request.GET.get("q", "").strip()
    teachers = Teacher.objects.select_related("user").annotate(
        assignment_count=Count("assignments", distinct=True)
    ).order_by("user__first_name", "user__last_name")
    if query:
        teachers = teachers.filter(
            Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
            | Q(user__username__icontains=query)
            | Q(staff_id__icontains=query)
        )
    paginator = Paginator(teachers, 25)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "teachers/list.html", {"page_obj": page, "query": query})


@admin_required
def teacher_create(request):
    form = TeacherForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        teacher = form.save()
        log(request.user, "teacher.created", obj=teacher, detail={"name": teacher.full_name}, request=request)
        messages.success(
            request,
            f"{teacher.full_name} added. Share the username and password with them privately.",
        )
        return redirect("/teachers/")
    return render(request, "teachers/form.html", {"form": form, "title": "Add teacher"})


@admin_required
def teacher_edit(request, pk):
    teacher = get_object_or_404(Teacher.objects.select_related("user"), pk=pk)
    form = TeacherForm(request.POST or None, request.FILES or None, instance=teacher)
    if request.method == "POST" and form.is_valid():
        teacher = form.save()
        log(request.user, "teacher.updated", obj=teacher, detail={"name": teacher.full_name}, request=request)
        messages.success(request, "Teacher record updated.")
        return redirect("/teachers/")
    assignments = teacher.assignments.select_related(
        "classroom__school_class", "subject", "session"
    )
    return render(
        request,
        "teachers/form.html",
        {"form": form, "title": f"Edit {teacher.full_name}", "teacher": teacher, "assignments": assignments},
    )


@admin_required
def teacher_reset_password(request, pk):
    teacher = get_object_or_404(Teacher.objects.select_related("user"), pk=pk)
    form = TeacherPasswordResetForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        teacher.user.set_password(form.cleaned_data["password1"])
        teacher.user.save(update_fields=["password"])
        log(request.user, "teacher.password_reset", obj=teacher, detail={"username": teacher.user.username}, request=request)
        messages.success(request, f"Password reset for {teacher.full_name}.")
        return redirect("/teachers/")
    return render(
        request,
        "teachers/password.html",
        {"form": form, "teacher": teacher},
    )


@admin_required
def teacher_bulk_create(request):
    """Quick-entry grid: create many teacher logins at once."""
    from teachers.services import bulk_create_teachers

    fields = ("first_name", "last_name", "phone", "email", "username")
    rows = []
    problems = []
    if request.method == "POST":
        columns = {field: request.POST.getlist(field) for field in fields}
        count = max((len(values) for values in columns.values()), default=0)
        rows = [
            {field: (columns[field][index] if index < len(columns[field]) else "") for field in fields}
            for index in range(count)
        ]
        created, problems = bulk_create_teachers(rows, request.user, request=request)
        if created:
            request.session["teacher_bulk_credentials"] = [
                {
                    "staff_id": entry["teacher"].staff_id,
                    "name": entry["teacher"].full_name,
                    "username": entry["username"],
                    "password": entry["password"],
                    "phone": entry["teacher"].phone,
                }
                for entry in created
            ]
            request.session["teacher_bulk_problems"] = problems
            messages.success(
                request,
                f"{len(created)} teacher account{'s' if len(created) != 1 else ''} created. "
                "Hand over the passwords below — they are shown only until you leave that page.",
            )
            return redirect("/teachers/add-many/done/")
        messages.error(request, "No teachers were created. Check the details below.")
    return render(
        request,
        "teachers/bulk.html",
        {"rows": rows, "problems": problems, "fields": fields},
    )


@admin_required
def teacher_bulk_done(request):
    credentials = request.session.get("teacher_bulk_credentials") or []
    problems = request.session.get("teacher_bulk_problems") or []
    if not credentials:
        return redirect("/teachers/add-many/")
    if request.method == "POST" and request.POST.get("action") == "clear":
        request.session.pop("teacher_bulk_credentials", None)
        request.session.pop("teacher_bulk_problems", None)
        messages.info(request, "Passwords cleared from this screen. Print or copy them before leaving next time.")
        return redirect("/teachers/")
    return render(
        request,
        "teachers/bulk_done.html",
        {"credentials": credentials, "problems": problems},
    )


@admin_required
def teacher_credentials_file(request):
    from teachers.services import credentials_csv

    credentials = request.session.get("teacher_bulk_credentials") or []
    if not credentials:
        messages.error(request, "Those passwords are no longer available. Reset passwords individually instead.")
        return redirect("/teachers/")
    response = HttpResponse(
        credentials_csv(credentials),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="teacher_logins.xlsx"'
    return response


@admin_required
def teacher_import(request):
    if request.method == "POST" and request.POST.get("confirm") == "1":
        token = request.POST.get("token", "")
        path = temp_path_for(token)
        if not token or not path.is_file():
            messages.error(request, "The uploaded file expired. Upload it again.")
            return redirect("/teachers/import/")
        with open(path, "rb") as handle:
            rows = parse_teacher_file(handle)
        created, skipped = save_teacher_rows(rows, request.user, request=request)
        path.unlink(missing_ok=True)
        messages.success(request, f"{len(created)} teachers imported, {len(skipped)} skipped.")
        return render(request, "teachers/import_result.html", {"created": created, "skipped": skipped})
    if request.method == "POST" and request.FILES.get("file"):
        upload = request.FILES["file"]
        if not upload.name.lower().endswith(".xlsx"):
            messages.error(request, "Upload an Excel .xlsx file.")
            return redirect("/teachers/import/")
        token = uuid.uuid4().hex
        path = temp_path_for(token)
        with open(path, "wb") as handle:
            for chunk in upload.chunks():
                handle.write(chunk)
        try:
            rows = parse_teacher_file(str(path))
        except Exception as exc:
            path.unlink(missing_ok=True)
            messages.error(request, f"Could not read the file: {exc}")
            return redirect("/teachers/import/")
        return render(
            request,
            "teachers/import_preview.html",
            {
                "rows": rows,
                "token": token,
                "valid_count": len([r for r in rows if not r["errors"]]),
                "error_count": len([r for r in rows if r["errors"]]),
            },
        )
    return render(request, "teachers/import.html")


@admin_required
def teacher_import_template(request):
    response = HttpResponse(
        build_template(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="teachers_import_template.xlsx"'
    return response
