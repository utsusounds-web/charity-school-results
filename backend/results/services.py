"""Automatic result-distribution and calculation engine.

Every score entered by a teacher flows through here:
ScoreEntry -> SubjectResult -> ResultSummary -> positions -> report card.
All calculations are derived from configuration; nothing is hard-coded.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction

from academics.models import ClassSubject, Enrollment
from assessments.models import categories_for
from school.models import get_default_scale
from scoring.models import ScoreEntry, ScoreSheet

from .models import ResultSummary, SubjectResult

TWO_PLACES = Decimal("0.01")
HUNDRED = Decimal("100")

MAX_REMARK = 600
BLOCKED_WORDS = (
    "stupid", "idiot", "dullard", "fool", "lazy", "hopeless", "worthless",
    "nonsense", "useless", "dumb", "moron", "imbecile", "bastard", "rubbish",
    "shameful", "disgrace",
)


def clean_remark(value):
    """Collapse whitespace, cap the length and reject insulting wording."""
    text = " ".join((value or "").split())
    if len(text) > MAX_REMARK:
        return None, f"Remarks must be at most {MAX_REMARK} characters."
    lowered = text.lower()
    if any(word in lowered for word in BLOCKED_WORDS):
        return None, "Remarks must stay respectful of the student. Remove insulting wording."
    return text, ""


def parse_attendance(present_raw, total_raw):
    try:
        present = int(present_raw or 0)
        total = int(total_raw or 0)
    except (TypeError, ValueError):
        return None, None, "Attendance must be whole numbers."
    if present < 0 or total < 0 or present > total or total > 400:
        return None, None, "Attendance must satisfy 0 ≤ present ≤ total ≤ 400."
    return present, total, ""


def _q(value):
    if value is None:
        return None
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _num(value):
    return None if value is None else float(_q(value))


def grade_for(percentage, scale=None):
    if percentage is None:
        return None
    scale = scale or get_default_scale()
    if scale is None:
        return None
    return scale.band_for(Decimal(percentage))


def compute_subject_result(student, session, term, subject, classroom, scale=None):
    """Recompute one student's result for one subject in one term.

    Missing compulsory components make the result incomplete: the final score is
    left empty rather than silently converted to zero. Excused/not-applicable
    components are excluded from the denominator so they neither help nor hurt.
    """
    scale = scale if scale is not None else get_default_scale()
    student_id = student.pk if hasattr(student, "pk") else student
    categories = list(categories_for(classroom, subject))
    entries = {
        entry.category_id: entry
        for entry in ScoreEntry.objects.filter(
            student_id=student_id,
            sheet__term=term,
            sheet__assignment__classroom=classroom,
            sheet__assignment__subject=subject,
        ).select_related("category")
    }

    components = []
    raw_total = Decimal("0")
    max_total = Decimal("0")
    weighted_total = Decimal("0")
    weight_total = Decimal("0")
    incomplete = False
    has_value = False

    for category in categories:
        entry = entries.get(category.id)
        status = entry.status if entry else ScoreEntry.Status.MISSING
        score = entry.raw_score if entry and entry.status == ScoreEntry.Status.SCORED else None
        component = {
            "category_id": category.id,
            "name": category.name,
            "max": _num(category.max_score),
            "weight": _num(category.effective_weight),
            "compulsory": category.is_compulsory,
            "status": status,
            "score": _num(score),
        }
        if status == ScoreEntry.Status.SCORED and score is not None:
            raw_total += score
            max_total += category.max_score
            weighted_total += (Decimal(score) / Decimal(category.max_score)) * Decimal(
                category.effective_weight
            )
            weight_total += Decimal(category.effective_weight)
            has_value = True
        elif status in (ScoreEntry.Status.EXCUSED, ScoreEntry.Status.NOT_APPLICABLE):
            component["excluded"] = True
        elif category.is_compulsory:
            incomplete = True
        components.append(component)

    if incomplete or not has_value or weight_total <= 0:
        final = None
    else:
        final = _q((weighted_total / weight_total) * HUNDRED)

    band = grade_for(final, scale)
    defaults = {
        "session": session,
        "classroom": classroom,
        "raw_total": _q(raw_total),
        "max_total": _q(max_total),
        "final_percentage": final,
        "grade": band.grade if band else "",
        "grade_point": band.points if band else None,
        "remark": band.remark if band else ("Incomplete" if incomplete else ""),
        "is_complete": not incomplete and has_value,
        "components": components,
    }
    result, _ = SubjectResult.objects.update_or_create(
        student_id=student_id, term=term, subject=subject, defaults=defaults
    )
    return result, incomplete


def compute_summary(student, session, term, classroom):
    student_id = student.pk if hasattr(student, "pk") else student
    results = list(
        SubjectResult.objects.filter(student_id=student_id, session=session, term=term).select_related("subject")
    )
    offered = ClassSubject.objects.filter(classroom=classroom).count() or len(results)
    complete = [r for r in results if r.final_percentage is not None]
    average = _q(sum(r.final_percentage for r in complete) / len(complete)) if complete else None
    total_score = sum((r.raw_total for r in complete), Decimal("0"))
    status = (
        ResultSummary.Status.READY
        if offered and len(complete) >= offered
        else ResultSummary.Status.DRAFT
    )
    summary, _ = ResultSummary.objects.update_or_create(
        student_id=student_id,
        term=term,
        defaults={
            "session": session,
            "classroom": classroom,
            "subjects_offered": offered,
            "subjects_complete": len(complete),
            "total_score": _q(total_score),
            "average": average,
            "status": status,
        },
    )
    return summary


def recompute_positions(session, term, classroom):
    """Recompute class average and competition-style positions for one class."""
    summaries = list(
        ResultSummary.objects.filter(session=session, term=term, classroom=classroom).select_related(
            "student"
        )
    )
    ranked = [s for s in summaries if s.average is not None]
    class_average = _q(sum(s.average for s in ranked) / len(ranked)) if ranked else None
    ranked.sort(key=lambda s: (-s.average, s.student.surname.lower(), s.student.first_name.lower()))

    previous = None
    position = 0
    dirty = []
    for index, summary in enumerate(ranked, start=1):
        if previous is None or summary.average != previous:
            position = index
            previous = summary.average
        summary.position = position
        summary.class_size = len(summaries)
        summary.class_average = class_average
        dirty.append(summary)
    for summary in summaries:
        if summary.average is None:
            summary.position = None
            summary.class_size = len(summaries)
            summary.class_average = class_average
            dirty.append(summary)
    ResultSummary.objects.bulk_update(
        dirty, ["position", "class_size", "class_average"], batch_size=200
    )
    return dirty


def recompute_student(student, session, term, classroom):
    scale = get_default_scale()
    subjects = ClassSubject.objects.filter(classroom=classroom).select_related("subject")
    for link in subjects:
        compute_subject_result(student, session, term, link.subject, classroom, scale=scale)
    compute_summary(student, session, term, classroom)
    recompute_positions(session, term, classroom)


def recompute_sheet(sheet, scale=None):
    """Recompute every student in the sheet's class for this subject and refresh positions."""
    scale = scale if scale is not None else get_default_scale()
    assignment = sheet.assignment
    enrollments = Enrollment.objects.filter(
        session=sheet.session, classroom=assignment.classroom
    ).select_related("student")
    for enrollment in enrollments:
        compute_subject_result(
            enrollment.student, sheet.session, sheet.term, assignment.subject,
            assignment.classroom, scale=scale,
        )
        compute_summary(enrollment.student, sheet.session, sheet.term, assignment.classroom)
    recompute_positions(sheet.session, sheet.term, assignment.classroom)


@transaction.atomic
def recompute_term(session, term):
    sheets = list(
        ScoreSheet.objects.filter(session=session, term=term).select_related(
            "assignment__subject", "assignment__classroom"
        )
    )
    scale = get_default_scale()
    seen = set()
    for sheet in sheets:
        key = (sheet.assignment.classroom_id, sheet.assignment.subject_id)
        if key in seen:
            continue
        seen.add(key)
        enrollments = Enrollment.objects.filter(
            session=session, classroom=sheet.assignment.classroom
        ).select_related("student")
        for enrollment in enrollments:
            compute_subject_result(
                enrollment.student, session, term, sheet.assignment.subject,
                sheet.assignment.classroom, scale=scale,
            )
            compute_summary(enrollment.student, session, term, sheet.assignment.classroom)
        recompute_positions(session, term, sheet.assignment.classroom)
