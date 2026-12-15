from django.contrib import messages
from django.contrib.auth import login
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from accounts.models import User
from academics.models import AcademicSession, Term
from assessments.models import AssessmentCategory, starter_categories
from audit.services import log

from .cherith_profile import SCHOOL_PROFILE, apply_school_profile
from .forms import SetupForm
from .models import GradeScale, SchoolSettings, seed_grade_scale


@require_http_methods(["GET", "POST"])
def setup_wizard(request):
    school = SchoolSettings.get()
    if school.is_configured:
        return redirect("/")
    if request.method != "POST":
        # Pre-fill the school's own website details, classes, grading
        # scale and crest so the school only completes what is missing.
        apply_school_profile(school)
    form = SetupForm(request.POST or None, request.FILES or None, instance=school)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        with transaction.atomic():
            school = form.save(commit=False)
            if not school.final_score_max:
                school.final_score_max = 100
            school.is_configured = True
            school.configured_at = timezone.now()
            school.next_term_begins = data.get("next_term_begins")
            school.save()
            apply_school_profile(school)

            session, _ = AcademicSession.objects.get_or_create(
                name=data["session_name"],
                defaults={
                    "start_date": data["session_start"],
                    "end_date": data["session_end"],
                },
            )
            session.start_date = data["session_start"]
            session.end_date = data["session_end"]
            session.is_active = True
            session.save()

            term, _ = Term.objects.get_or_create(
                session=session,
                number=int(data["term_number"]),
                defaults={},
            )
            term.start_date = data["term_start"]
            term.end_date = data["term_end"]
            term.next_term_begins = data.get("next_term_begins")
            term.is_active = True
            term.save()

            admin = User(
                username=data["admin_username"],
                first_name=data["admin_first_name"],
                last_name=data["admin_last_name"],
                role=User.Role.ADMIN,
                is_staff=True,
                is_superuser=True,
            )
            admin.set_password(data["admin_password"])
            admin.save()

            if not GradeScale.objects.filter(is_default=True).exists():
                seed_grade_scale(mode=data["grading_preset"])
            # Customized build: assessment components are set up
            # automatically and remain editable in the admin panel.
            for item in starter_categories():
                AssessmentCategory.objects.get_or_create(
                    name=item["name"],
                    school_class=None,
                    subject=None,
                    defaults={
                        "max_score": item["max_score"],
                        "sort_order": item["sort_order"],
                        "is_compulsory": item.get("is_compulsory", True),
                    },
                )
            log(admin, "school.configured", obj=school, detail={"admin": admin.username})
        login(request, admin)
        messages.success(request, "Setup complete. Your school server is ready.")
        return redirect("/")

    return render(
        request, "setup.html", {"form": form, "school": school, "profile": SCHOOL_PROFILE}
    )
