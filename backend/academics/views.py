from django.contrib import messages
from django.db.models import Count, ProtectedError
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import admin_required, staff_required
from academics.forms import (
    ClassSubjectForm,
    ClassroomForm,
    HouseForm,
    SchoolClassForm,
    SessionForm,
    SubjectForm,
    TeacherAssignmentForm,
    TermForm,
)
from academics.models import (
    AcademicSession,
    ClassSubject,
    Classroom,
    FormTeacherAssignment,
    House,
    SchoolClass,
    Subject,
    TeacherAssignment,
    Term,
)
from audit.services import log
from scoring.models import ScoreSheet
from scoring.services import get_or_create_sheet
from teachers.models import Teacher

from .codes import generate_code, hash_code


@staff_required
def sessions_view(request):
    sessions = AcademicSession.objects.prefetch_related("terms").annotate(
        sheet_count=Count("score_sheets")
    )
    session_form = SessionForm()
    term_form = TermForm()
    edit_session = None
    edit_term = None
    if request.GET.get("edit_session"):
        edit_session = get_object_or_404(AcademicSession, pk=request.GET["edit_session"])
        session_form = SessionForm(instance=edit_session)
    if request.GET.get("edit_term"):
        edit_term = get_object_or_404(Term, pk=request.GET["edit_term"])
        term_form = TermForm(instance=edit_term)

    if request.method == "POST":
        action = request.POST.get("action", "")
        if action in ("add_session", "save_session"):
            instance = edit_session or (
                get_object_or_404(AcademicSession, pk=request.POST["session_id"])
                if request.POST.get("session_id")
                else None
            )
            form = SessionForm(request.POST, instance=instance)
            if form.is_valid():
                session = form.save()
                log(request.user, "session.saved", obj=session, detail={"name": session.name}, request=request)
                messages.success(request, "Academic session saved.")
                return redirect("/academics/sessions/")
            session_form = form
            messages.error(request, "Fix the highlighted session fields.")
        elif action in ("add_term", "save_term"):
            instance = edit_term or (
                get_object_or_404(Term, pk=request.POST["term_id"]) if request.POST.get("term_id") else None
            )
            form = TermForm(request.POST, instance=instance)
            if form.is_valid():
                term = form.save()
                log(request.user, "term.saved", obj=term, detail={"term": str(term)}, request=request)
                messages.success(request, "Term saved.")
                return redirect("/academics/sessions/")
            term_form = form
            messages.error(request, "Fix the highlighted term fields.")
        elif action == "activate_session":
            session = get_object_or_404(AcademicSession, pk=request.POST["session_id"])
            session.is_active = True
            session.save()
            messages.success(request, f"{session.name} is now the active session.")
            return redirect("/academics/sessions/")
        elif action == "activate_term":
            term = get_object_or_404(Term, pk=request.POST["term_id"])
            term.is_active = True
            term.save()
            messages.success(request, f"{term} is now the active term.")
            return redirect("/academics/sessions/")
        elif action == "delete_session":
            session = get_object_or_404(AcademicSession, pk=request.POST["session_id"])
            try:
                session.delete()
                messages.success(request, "Session deleted.")
            except ProtectedError:
                messages.error(request, "This session is referenced by records and cannot be deleted.")
            return redirect("/academics/sessions/")
        elif action == "delete_term":
            term = get_object_or_404(Term, pk=request.POST["term_id"])
            if ScoreSheet.objects.filter(term=term).exists():
                messages.error(request, "This term has score sheets and cannot be deleted.")
            else:
                term.delete()
                messages.success(request, "Term deleted.")
            return redirect("/academics/sessions/")

    return render(
        request,
        "academics/sessions.html",
        {
            "sessions": sessions,
            "session_form": session_form,
            "term_form": term_form,
            "edit_session": edit_session,
            "edit_term": edit_term,
            "terms": Term.objects.select_related("session").order_by("-session__start_date", "number"),
        },
    )


@staff_required
def classes_view(request):
    classes = SchoolClass.objects.prefetch_related("arms").annotate(
        student_count=Count("arms__students")
    )
    class_form = SchoolClassForm()
    arm_form = ClassroomForm()
    active_session = AcademicSession.objects.filter(is_active=True).first()
    form_assignments = (
        {
            item.classroom_id: item
            for item in FormTeacherAssignment.objects.filter(session=active_session).select_related(
                "teacher__user"
            )
        }
        if active_session is not None
        else {}
    )
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_class":
            form = SchoolClassForm(request.POST)
            if form.is_valid():
                obj = form.save()
                log(request.user, "class.created", obj=obj, detail={"name": obj.name}, request=request)
                messages.success(request, "Class added.")
                return redirect("/academics/classes/")
            class_form = form
        elif action == "edit_class":
            obj = get_object_or_404(SchoolClass, pk=request.POST["class_id"])
            form = SchoolClassForm(request.POST, instance=obj)
            if form.is_valid():
                obj = form.save()
                log(request.user, "class.updated", obj=obj, detail={"name": obj.name}, request=request)
                messages.success(request, "Class updated.")
                return redirect("/academics/classes/")
            class_form = form
        elif action == "add_arm":
            form = ClassroomForm(request.POST)
            if form.is_valid():
                arm = form.save()
                log(request.user, "class_arm.created", obj=arm, detail={"name": arm.display_name}, request=request)
                messages.success(request, f"{arm.display_name} created.")
                return redirect("/academics/classes/")
            arm_form = form
            messages.error(request, "Fix the class arm fields. An arm can only exist once per class.")
        elif action == "toggle_arm":
            arm = get_object_or_404(Classroom, pk=request.POST["arm_id"])
            arm.is_active = not arm.is_active
            arm.save(update_fields=["is_active"])
            messages.success(request, f"{arm.display_name} is now {'active' if arm.is_active else 'inactive'}.")
            return redirect("/academics/classes/")
        elif action == "assign_form_teacher":
            arm = get_object_or_404(Classroom, pk=request.POST["arm_id"])
            teacher = get_object_or_404(Teacher, pk=request.POST["teacher_id"], is_active=True)
            if active_session is None:
                messages.error(request, "Activate an academic session before assigning form teachers.")
                return redirect("/academics/classes/")
            assignment, _ = FormTeacherAssignment.objects.update_or_create(
                classroom=arm, session=active_session, defaults={"teacher": teacher}
            )
            log(
                request.user, "form_teacher.assigned", obj=assignment,
                detail={"classroom": arm.display_name, "teacher": teacher.full_name},
                request=request,
            )
            messages.success(
                request, f"{teacher.full_name} is now the form teacher of {arm.display_name}."
            )
            return redirect("/academics/classes/")
        elif action == "new_form_code":
            arm = get_object_or_404(Classroom, pk=request.POST["arm_id"])
            code = generate_code()
            arm.form_code_hash = hash_code(code)
            arm.save(update_fields=["form_code_hash"])
            log(
                request.user, "class.form_code_set", obj=arm,
                detail={"classroom": arm.display_name}, request=request,
            )
            messages.success(
                request,
                f"Class code for {arm.display_name}: {code}. Give it to the form teacher and write it "
                "down — it cannot be shown again. Create a new code if it is lost.",
            )
            return redirect("/academics/classes/")
        elif action == "clear_form_code":
            arm = get_object_or_404(Classroom, pk=request.POST["arm_id"])
            arm.form_code_hash = ""
            arm.save(update_fields=["form_code_hash"])
            log(
                request.user, "class.form_code_cleared", obj=arm,
                detail={"classroom": arm.display_name}, request=request,
            )
            messages.info(request, f"The class code for {arm.display_name} was removed.")
            return redirect("/academics/classes/")
        elif action == "delete_arm":
            arm = get_object_or_404(Classroom, pk=request.POST["arm_id"])
            if arm.students.exists() or arm.enrollments.exists():
                messages.error(request, "This class arm has students or history and cannot be deleted. Deactivate it instead.")
            else:
                arm.delete()
                messages.success(request, "Class arm deleted.")
            return redirect("/academics/classes/")
        elif action == "delete_class":
            obj = get_object_or_404(SchoolClass, pk=request.POST["class_id"])
            if obj.arms.exists():
                messages.error(request, "Remove or deactivate the class arms first.")
            else:
                obj.delete()
                messages.success(request, "Class deleted.")
            return redirect("/academics/classes/")
    return render(
        request,
        "academics/classes.html",
        {
            "classes": classes,
            "class_form": class_form,
            "arm_form": arm_form,
            "classrooms": Classroom.objects.select_related("school_class").annotate(
                student_count=Count("students")
            ),
            "active_session": active_session,
            "form_assignments": form_assignments,
            "teachers": Teacher.objects.filter(is_active=True).select_related("user"),
        },
    )


@staff_required
def subjects_view(request):
    subjects = Subject.objects.annotate(
        class_count=Count("class_links", distinct=True),
        teacher_count=Count("teacher_assignments", distinct=True),
    )
    subject_form = SubjectForm()
    link_form = ClassSubjectForm()
    if request.GET.get("edit_subject"):
        subject_form = SubjectForm(instance=get_object_or_404(Subject, pk=request.GET["edit_subject"]))
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_subject":
            form = SubjectForm(request.POST)
            if form.is_valid():
                obj = form.save()
                log(request.user, "subject.created", obj=obj, detail={"name": obj.name}, request=request)
                messages.success(request, "Subject added.")
                return redirect("/academics/subjects/")
            subject_form = form
        elif action == "edit_subject":
            obj = get_object_or_404(Subject, pk=request.POST["subject_id"])
            form = SubjectForm(request.POST, instance=obj)
            if form.is_valid():
                obj = form.save()
                messages.success(request, "Subject updated.")
                return redirect("/academics/subjects/")
            subject_form = form
        elif action == "add_link":
            form = ClassSubjectForm(request.POST)
            if form.is_valid():
                link, created = ClassSubject.objects.get_or_create(
                    classroom=form.cleaned_data["classroom"], subject=form.cleaned_data["subject"]
                )
                messages.success(
                    request,
                    f"{link.subject.name} {'added to' if created else 'already offered by'} {link.classroom.display_name}.",
                )
                return redirect("/academics/subjects/")
            link_form = form
        elif action == "remove_link":
            link = get_object_or_404(ClassSubject, pk=request.POST["link_id"])
            if link.classroom.teacher_assignments.filter(subject=link.subject).exists():
                messages.error(request, "Remove the teacher allocation for this subject first.")
            else:
                link.delete()
                messages.success(request, "Subject removed from class.")
            return redirect("/academics/subjects/")
    return render(
        request,
        "academics/subjects.html",
        {
            "subjects": subjects,
            "subject_form": subject_form,
            "link_form": link_form,
            "links": ClassSubject.objects.select_related("classroom__school_class", "subject"),
            "classrooms": Classroom.objects.filter(is_active=True).select_related("school_class"),
        },
    )


@admin_required
def houses_view(request):
    houses = House.objects.annotate(student_count=Count("students", distinct=True))
    house_form = HouseForm()
    if request.GET.get("edit_house"):
        house_form = HouseForm(
            instance=get_object_or_404(House, pk=request.GET["edit_house"])
        )
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_house":
            form = HouseForm(request.POST)
            if form.is_valid():
                house = form.save()
                log(request.user, "house.created", obj=house, detail={"name": house.name, "color": house.color}, request=request)
                messages.success(request, "House added.")
                return redirect("/academics/houses/")
            house_form = form
        elif action == "edit_house":
            house = get_object_or_404(House, pk=request.POST["house_id"])
            form = HouseForm(request.POST, instance=house)
            if form.is_valid():
                house = form.save()
                messages.success(request, "House updated.")
                return redirect("/academics/houses/")
            house_form = form
        elif action == "delete_house":
            house = get_object_or_404(House, pk=request.POST["house_id"])
            if house.students.exists():
                messages.error(
                    request,
                    f"{house.name} still has students. Move them to another house first.",
                )
            else:
                house.delete()
                messages.success(request, "House removed.")
            return redirect("/academics/houses/")
    return render(
        request,
        "academics/houses.html",
        {"houses": houses, "house_form": house_form},
    )


@admin_required
def assignments_view(request):
    active_session = AcademicSession.objects.filter(is_active=True).first()
    session_id = request.GET.get("session") or (active_session.pk if active_session else "")
    assignments = TeacherAssignment.objects.select_related(
        "teacher__user", "classroom__school_class", "subject", "session"
    )
    if session_id:
        assignments = assignments.filter(session_id=session_id)
    if request.GET.get("classroom"):
        assignments = assignments.filter(classroom_id=request.GET["classroom"])
    form = TeacherAssignmentForm(request.POST or None)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_assignment":
            if form.is_valid():
                assignment = form.save()
                term = Term.objects.filter(session=assignment.session, is_active=True).first()
                sheet_note = " Activate a term so their score sheet can be created."
                if term is not None:
                    sheet, _ = get_or_create_sheet(assignment, term)
                    sheet_note = (
                        f" Their score sheet for {term.name} is ready — open it from Score sheets "
                        "or print the record sheet."
                    )
                log(
                    request.user, "assignment.created", obj=assignment,
                    detail={"teacher": assignment.teacher.full_name, "subject": assignment.subject.name,
                            "sheet": term.name if term else ""},
                    request=request,
                )
                messages.success(request, "Teacher allocation saved." + sheet_note)
                return redirect(f"/academics/assignments/?session={assignment.session_id}")
            messages.error(request, "Fix the allocation fields.")
        elif action == "delete_assignment":
            assignment = get_object_or_404(TeacherAssignment, pk=request.POST["assignment_id"])
            if assignment.sheets.exists():
                messages.error(request, "This allocation has score sheets and cannot be removed.")
            else:
                assignment.delete()
                messages.success(request, "Teacher allocation removed.")
            return redirect(request.get_full_path())
    return render(
        request,
        "academics/assignments.html",
        {
            "assignments": assignments,
            "form": form,
            "sessions": AcademicSession.objects.all(),
            "session_id": str(session_id),
            "classroom_id": request.GET.get("classroom", ""),
            "classrooms": Classroom.objects.filter(is_active=True).select_related("school_class"),
        },
    )
