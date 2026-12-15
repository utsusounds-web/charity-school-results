"""CHERITH SCHOOLS profile, transferred from the school's website.

The school already has a customized website (the cherith_website project).
Its confirmed details — identity, contacts, motto, principal, crest,
classes, grade bands and report wording — are held here so a fresh
installation of this app arrives pre-filled with the school's own
information. The school only completes what a website cannot know:
the administrator account, session and term dates, subjects, students
and teacher sign-up code.

Nothing here overwrites a value the administrator has already set:
blank fields are filled, and classes/grades/logo are created only when
missing. Everything remains editable afterwards in Settings, Classes,
Grading scale and the logo gallery.
"""
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile

from academics.models import Classroom, SchoolClass

from .models import GradeBand, GradeScale, SchoolLogo

# Details as published on the school website (data/site.db settings).
SCHOOL_PROFILE = {
    "name": "CHERITH SCHOOLS",
    "address": "No. 14 Agric Quarters",
    "phone": "09167266159, 08127727467",
    "email": "utsusounds@gmail.com",
    "motto": "Catch Them Young",
    "principal_name": "Mrs Chinelu Adeleke",
    "next_term_begins": date(2027, 1, 11),
    "report_footer_note": "This report is private to the student and family. Please keep it safely.",
}

# Classes offered by the school, Nursery 1 through SS 3, in order.
SCHOOL_CLASSES = [
    "Nursery 1", "Nursery 2",
    "Primary 1", "Primary 2", "Primary 3", "Primary 4", "Primary 5", "Primary 6",
    "JSS 1", "JSS 2", "JSS 3",
    "SS 1", "SS 2", "SS 3",
]

# Grade bands as published on the school website (minimum percentages),
# expanded to the non-overlapping ranges this app stores.
SCHOOL_GRADE_BANDS = [
    ("A", 70, 100, "Excellent", "5"),
    ("B", 60, 69.99, "Very good", "4"),
    ("C", 50, 59.99, "Good", "3"),
    ("D", 40, 49.99, "Fair", "2"),
    ("E", 30, 39.99, "Needs improvement", "1"),
    ("F", 0, 29.99, "Fail", "0"),
]

GRADE_SCALE_NAME = "CHERITH SCHOOLS Grading Scale"
LOGO_FILENAME = "cherith-logo.png"
# The generic footer shipped in SchoolSettings defaults; the school's own
# website wording replaces it (a footer the school later edits is kept).
GENERIC_FOOTER_NOTE = "This report is invalid without the school stamp."
# Earlier mixed-case spellings of the school name; the school's name is
# shown in full capital letters.
OLD_NAME_VARIANTS = {"CHERITh Schools", "Cherith Schools", "cherith schools"}


def _apply_logo(school):
    if not school.logo:
        source = Path(settings.STATIC_SRC_DIR) / "img" / LOGO_FILENAME
        if not source.is_file():
            return
        # ImageField.upload_to adds the school/logo/ prefix itself.
        school.logo.save(LOGO_FILENAME, ContentFile(source.read_bytes()), save=False)
    if school.logo and not SchoolLogo.objects.filter(image=school.logo.name).exists():
        SchoolLogo.objects.create(image=school.logo.name, label="CHERITH SCHOOLS crest")


def _apply_classes():
    created = 0
    for index, name in enumerate(SCHOOL_CLASSES, start=1):
        school_class, _ = SchoolClass.objects.get_or_create(
            name=name, defaults={"sort_order": index}
        )
        _room, was_created = Classroom.objects.get_or_create(
            school_class=school_class, arm=""
        )
        created += int(was_created)
    return created


def _apply_grade_scale():
    scale = GradeScale.objects.filter(
        name__in={GRADE_SCALE_NAME, "CHERITh Schools Grading Scale"}
    ).first()
    if scale is None:
        scale = GradeScale.objects.create(name=GRADE_SCALE_NAME, is_default=True)
    elif scale.name != GRADE_SCALE_NAME:
        scale.name = GRADE_SCALE_NAME
        scale.save(update_fields=["name"])
    if not scale.bands.exists():
        for grade, lower, upper, remark, points in SCHOOL_GRADE_BANDS:
            GradeBand.objects.create(
                scale=scale, grade=grade, lower=lower, upper=upper,
                remark=remark, points=points,
            )
    if not GradeScale.objects.filter(is_default=True).exists():
        scale.is_default = True
        scale.save()
    return scale


def apply_school_profile(school):
    """Fill blank school details and create the school's classes, grading
    scale and crest if they are not already there. Returns what was done."""
    filled = []
    for field, value in SCHOOL_PROFILE.items():
        current = getattr(school, field)
        if (
            not current
            or (field == "report_footer_note" and current == GENERIC_FOOTER_NOTE)
            or (field == "name" and current in OLD_NAME_VARIANTS)
        ):
            setattr(school, field, value)
            filled.append(field)
    if filled:
        school.save(update_fields=[*filled, "updated_at"])
    _apply_logo(school)
    if school.logo and school.updated_at:
        school.save(update_fields=["logo", "updated_at"])
    classes_created = _apply_classes()
    _apply_grade_scale()
    return {"filled": filled, "classes_created": classes_created}
