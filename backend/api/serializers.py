"""JSON shapes shared by the teacher API and the mobile portal views."""
from decimal import Decimal

from academics.models import Enrollment
from assessments.models import categories_for
from scoring.models import ScoreEntry


def sheet_categories(sheet):
    return list(categories_for(sheet.assignment.classroom, sheet.assignment.subject))


def sheet_students(sheet):
    return [
        enrollment.student
        for enrollment in Enrollment.objects.filter(
            session=sheet.session, classroom=sheet.assignment.classroom
        )
        .select_related("student")
        .order_by("student__surname", "student__first_name")
    ]


def entry_dict(entry):
    return {
        "student": entry.student_id,
        "category": entry.category_id,
        "status": entry.status,
        "score": float(entry.raw_score) if entry.raw_score is not None else None,
        "version": entry.version,
    }


def _number(value):
    return float(value) if isinstance(value, Decimal) else value


def sheet_counts(sheet, categories=None, students=None):
    categories = categories if categories is not None else sheet_categories(sheet)
    students = students if students is not None else sheet_students(sheet)
    scored = sheet.entries.filter(status=ScoreEntry.Status.SCORED).count()
    total = len(students) * len(categories)
    return {
        "students": len(students),
        "categories": len(categories),
        "scored": scored,
        "total": total,
        "complete": bool(total) and scored >= total,
        "percent": round(scored / total * 100) if total else 0,
    }


def sheet_summary(sheet, categories=None, students=None):
    counts = sheet_counts(sheet, categories, students)
    return {
        "id": sheet.pk,
        "class": sheet.assignment.classroom.display_name,
        "class_id": sheet.assignment.classroom_id,
        "subject": sheet.assignment.subject.name,
        "subject_code": sheet.assignment.subject.code,
        "teacher": sheet.assignment.teacher.full_name,
        "term": sheet.term.name,
        "term_id": sheet.term_id,
        "session": sheet.session.name,
        "session_id": sheet.session_id,
        "status": sheet.status,
        "status_label": sheet.get_status_display(),
        "editable": sheet.teacher_can_edit,
        "return_reason": sheet.return_reason,
        "updated_at": sheet.updated_at.isoformat(),
        "counts": counts,
    }


def sheet_detail(sheet):
    categories = sheet_categories(sheet)
    students = sheet_students(sheet)
    category_ids = [category.pk for category in categories]
    entries = sheet.entries.filter(category_id__in=category_ids).select_related("category")
    return {
        "sheet": sheet_summary(sheet, categories, students),
        "categories": [
            {
                "id": category.pk,
                "name": category.name,
                "max_score": _number(category.max_score),
                "weight": _number(category.effective_weight),
                "is_compulsory": category.is_compulsory,
                "sort_order": category.sort_order,
            }
            for category in categories
        ],
        "students": [
            {
                "id": student.pk,
                "student_id": student.student_id,
                "name": student.formal_name,
                "initials": student.initials,
            }
            for student in students
        ],
        "entries": [entry_dict(entry) for entry in entries],
        "counts": sheet_counts(sheet, categories, students),
    }


def sheet_state(sheet):
    return {
        "sheet": {
            "id": sheet.pk,
            "status": sheet.status,
            "status_label": sheet.get_status_display(),
            "editable": sheet.teacher_can_edit,
            "updated_at": sheet.updated_at.isoformat(),
        },
        "entries": [entry_dict(entry) for entry in sheet.entries.all()],
    }
