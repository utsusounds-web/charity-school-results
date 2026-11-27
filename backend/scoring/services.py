"""Score-sheet write path and result approval workflow."""
import uuid
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from academics.models import Enrollment
from assessments.models import categories_for
from audit.services import log
from results.models import ResultApproval, ResultSummary
from results.services import recompute_positions, recompute_sheet, recompute_student

from .models import ScoreEntry, ScoreSheet

MAX_ITEMS_PER_SAVE = 300


def get_or_create_sheet(assignment, term):
    sheet, created = ScoreSheet.objects.get_or_create(
        assignment=assignment,
        term=term,
        defaults={"session": assignment.session, "status": ScoreSheet.Status.DRAFT},
    )
    return sheet, created


def _record(sheet, action, actor, note=""):
    ResultApproval.objects.create(sheet=sheet, action=action, actor=actor, note=note)
    log(actor, f"result.{action.lower()}", obj=sheet, detail={
        "sheet": sheet.pk,
        "subject": sheet.assignment.subject.name,
        "class": sheet.assignment.classroom.display_name,
        "term": str(sheet.term),
        "note": note,
    })


def _parse_status(value):
    allowed = {choice for choice, _ in ScoreEntry.Status.choices}
    if value in (None, ""):
        return ScoreEntry.Status.SCORED
    if value not in allowed:
        raise ValidationError(f"Unknown score status '{value}'.")
    return value


def _validate_item(sheet, item, applicable_categories):
    try:
        student_id = int(item["student"])
        category_id = int(item["category"])
    except (KeyError, TypeError, ValueError):
        raise ValidationError("Each item needs a valid student and assessment category.")

    if not Enrollment.objects.filter(
        student_id=student_id, session=sheet.session, classroom=sheet.assignment.classroom
    ).exists():
        raise ValidationError(
            f"Student {student_id} is not enrolled in {sheet.assignment.classroom.display_name} "
            f"for {sheet.session.name}."
        )
    category = applicable_categories.get(category_id)
    if category is None:
        raise ValidationError(f"Assessment category {category_id} does not apply to this score sheet.")

    status = _parse_status(item.get("status"))
    raw_value = item.get("score")
    raw_score = None
    if status == ScoreEntry.Status.SCORED:
        if raw_value in (None, ""):
            raise ValidationError("A numeric score is required for a scored entry.")
        try:
            raw_score = Decimal(str(raw_value))
        except (InvalidOperation, ValueError):
            raise ValidationError(f"'{raw_value}' is not a valid score.")
        if raw_score < 0 or raw_score > category.max_score:
            raise ValidationError(
                f"{category.name} must be between 0 and {category.max_score:g}."
            )
        raw_score = raw_score.quantize(Decimal("0.01"))
    version = item.get("version")
    try:
        version = int(version) if version not in (None, "") else None
    except (TypeError, ValueError):
        version = None
    client_uuid = None
    if item.get("client_uuid"):
        try:
            client_uuid = uuid.UUID(str(item["client_uuid"]))
        except (ValueError, TypeError):
            pass
    return student_id, category, status, raw_score, version, client_uuid


def _serialize(entry):
    return {
        "student": entry.student_id,
        "category": entry.category_id,
        "status": entry.status,
        "score": float(entry.raw_score) if entry.raw_score is not None else None,
        "version": entry.version,
        "client_uuid": str(entry.client_uuid) if entry.client_uuid else None,
        "saved_at": entry.saved_at.isoformat() if entry.saved_at else None,
    }


def save_entries(sheet, actor, items):
    """Persist a batch of teacher entries atomically.

    Returns (saved, conflicts, errors). Conflicts mean another device already
    changed the entry (version mismatch); the server value is returned and is
    never silently overwritten. Repeated submissions with the same client_uuid
    are idempotent.
    """
    if sheet.status not in (ScoreSheet.Status.DRAFT, ScoreSheet.Status.RETURNED):
        raise ValidationError(
            f"This score sheet is {sheet.get_status_display().lower()} and can no longer be edited."
        )
    if not isinstance(items, list) or not items:
        raise ValidationError("No score changes were supplied.")
    if len(items) > MAX_ITEMS_PER_SAVE:
        raise ValidationError(f"Save at most {MAX_ITEMS_PER_SAVE} entries at a time.")

    applicable = {c.id: c for c in categories_for(sheet.assignment.classroom, sheet.assignment.subject)}
    saved, conflicts, errors = [], [], []
    touched_students = set()

    with transaction.atomic():
        sheet = ScoreSheet.objects.select_for_update().get(pk=sheet.pk)
        if sheet.status not in (ScoreSheet.Status.DRAFT, ScoreSheet.Status.RETURNED):
            raise ValidationError("This score sheet was closed while you were editing.")
        for item in items:
            try:
                student_id, category, status, raw_score, version, client_uuid = _validate_item(
                    sheet, item, applicable
                )
            except ValidationError as exc:
                errors.append({"item": item, "error": exc.messages[0]})
                continue

            entry = (
                ScoreEntry.objects.select_for_update()
                .filter(sheet=sheet, student_id=student_id, category=category)
                .first()
            )
            if entry and client_uuid and entry.client_uuid == client_uuid:
                saved.append(_serialize(entry))
                continue
            if entry and version is not None and entry.version != version:
                conflicts.append(_serialize(entry))
                continue
            if entry is None and client_uuid and ScoreEntry.objects.filter(client_uuid=client_uuid).exists():
                existing = ScoreEntry.objects.get(client_uuid=client_uuid)
                saved.append(_serialize(existing))
                continue

            before = _serialize(entry) if entry else None
            if entry is None:
                entry = ScoreEntry(sheet=sheet, student_id=student_id, category=category)
            entry.status = status
            entry.raw_score = raw_score
            entry.updated_by = actor
            entry.saved_at = timezone.now()
            entry.version = (entry.version or 0) + 1 if entry.pk else 1
            if client_uuid:
                entry.client_uuid = client_uuid
            try:
                entry.full_clean(exclude=["client_uuid"])
                entry.save()
            except IntegrityError:
                errors.append({"item": item, "error": "This entry was just changed on another device."})
                continue
            touched_students.add(student_id)
            if before != _serialize(entry):
                log(actor, "score.update", obj=entry, detail={
                    "sheet": sheet.pk,
                    "student": student_id,
                    "category": category.name,
                    "before": before,
                    "after": _serialize(entry),
                })
            saved.append(_serialize(entry))

        for student_id in touched_students:
            recompute_student(
                student_id, sheet.session, sheet.term, sheet.assignment.classroom
            )
        recompute_positions(sheet.session, sheet.term, sheet.assignment.classroom)
        sheet.save(update_fields=["updated_at"])

    return saved, conflicts, errors


def submit_sheet(sheet, actor):
    if sheet.status not in (ScoreSheet.Status.DRAFT, ScoreSheet.Status.RETURNED):
        raise ValidationError("Only draft or returned score sheets can be submitted.")
    if sheet.assignment.teacher.user_id != actor.pk and not getattr(actor, "is_school_admin", False):
        raise ValidationError("You can only submit your own score sheet.")
    if not sheet.entries.filter(status=ScoreEntry.Status.SCORED).exists():
        raise ValidationError("Enter at least one score before submitting.")
    with transaction.atomic():
        recompute_sheet(sheet)
        sheet.status = ScoreSheet.Status.SUBMITTED
        sheet.submitted_at = timezone.now()
        sheet.submitted_by = actor
        sheet.save(update_fields=["status", "submitted_at", "submitted_by", "updated_at"])
        _record(sheet, ResultApproval.Action.SUBMITTED, actor)
    return sheet


def mark_under_review(sheet, actor, note=""):
    if sheet.status != ScoreSheet.Status.SUBMITTED:
        raise ValidationError("Only submitted score sheets can move under review.")
    if not getattr(actor, "can_review_results", False):
        raise ValidationError("You are not authorized to review results.")
    sheet.status = ScoreSheet.Status.UNDER_REVIEW
    sheet.reviewed_at = timezone.now()
    sheet.reviewed_by = actor
    sheet.save(update_fields=["status", "reviewed_at", "reviewed_by", "updated_at"])
    _record(sheet, ResultApproval.Action.REVIEWED, actor, note)
    return sheet


def return_sheet(sheet, actor, reason):
    if not getattr(actor, "can_review_results", False):
        raise ValidationError("You are not authorized to return results.")
    if sheet.status not in (ScoreSheet.Status.SUBMITTED, ScoreSheet.Status.UNDER_REVIEW):
        raise ValidationError("Only submitted or under-review sheets can be returned.")
    if not reason.strip():
        raise ValidationError("A reason is required when returning a score sheet.")
    sheet.status = ScoreSheet.Status.RETURNED
    sheet.return_reason = reason.strip()
    sheet.save(update_fields=["status", "return_reason", "updated_at"])
    _record(sheet, ResultApproval.Action.RETURNED, actor, reason)
    return sheet


def approve_sheet(sheet, actor, note="", force=False):
    if not getattr(actor, "can_review_results", False):
        raise ValidationError("You are not authorized to approve results.")
    if sheet.status not in (ScoreSheet.Status.SUBMITTED, ScoreSheet.Status.UNDER_REVIEW):
        raise ValidationError("Only submitted results can be approved.")
    with transaction.atomic():
        recompute_sheet(sheet)
        incomplete = sheet.entries.filter(
            status=ScoreEntry.Status.MISSING, category__is_compulsory=True
        ).count()
        if incomplete and not force:
            raise ValidationError(
                f"{incomplete} compulsory score(s) are still missing. "
                "Return the sheet for correction or approve with an explicit override."
            )
        if incomplete and force is True and not getattr(actor, "is_school_admin", False):
            raise ValidationError("Only an administrator can override missing compulsory scores.")
        sheet.status = ScoreSheet.Status.APPROVED
        sheet.approved_at = timezone.now()
        sheet.approved_by = actor
        sheet.save(update_fields=["status", "approved_at", "approved_by", "updated_at"])
        _record(sheet, ResultApproval.Action.APPROVED, actor, note)
    return sheet


def publish_term(session, term, actor):
    if not getattr(actor, "can_review_results", False):
        raise ValidationError("You are not authorized to publish results.")
    sheets = ScoreSheet.objects.filter(session=session, term=term)
    blocking = sheets.exclude(
        status__in=[
            ScoreSheet.Status.APPROVED,
            ScoreSheet.Status.PUBLISHED,
            ScoreSheet.Status.LOCKED,
        ]
    )
    if blocking.exists():
        names = ", ".join(
            f"{s.assignment.classroom.display_name} {s.assignment.subject.name}"
            for s in blocking[:5]
        )
        raise ValidationError(
            f"All score sheets must be approved before publishing. Still pending: {names}."
        )
    now = timezone.now()
    with transaction.atomic():
        for sheet in sheets.filter(status=ScoreSheet.Status.APPROVED):
            sheet.status = ScoreSheet.Status.PUBLISHED
            sheet.published_at = now
            sheet.save(update_fields=["status", "published_at", "updated_at"])
            _record(sheet, ResultApproval.Action.PUBLISHED, actor)
        ResultSummary.objects.filter(session=session, term=term).update(
            status=ResultSummary.Status.PUBLISHED, published_at=now
        )
        log(actor, "results.published", detail={"session": session.name, "term": term.name})
    return sheets.count()


def lock_sheet(sheet, actor, note=""):
    if not getattr(actor, "is_school_admin", False):
        raise ValidationError("Only an administrator can lock results.")
    if sheet.status not in (ScoreSheet.Status.APPROVED, ScoreSheet.Status.PUBLISHED):
        raise ValidationError("Only approved or published sheets can be locked.")
    sheet.status = ScoreSheet.Status.LOCKED
    sheet.locked_at = timezone.now()
    sheet.save(update_fields=["status", "locked_at", "updated_at"])
    _record(sheet, ResultApproval.Action.LOCKED, actor, note)
    return sheet


def reopen_sheet(sheet, actor, reason):
    if not getattr(actor, "is_school_admin", False):
        raise ValidationError("Only an administrator can reopen locked results.")
    if sheet.status not in (
        ScoreSheet.Status.APPROVED,
        ScoreSheet.Status.PUBLISHED,
        ScoreSheet.Status.LOCKED,
    ):
        raise ValidationError("Only approved, published or locked sheets can be reopened.")
    if not reason.strip():
        raise ValidationError("A reason is required to reopen an approved result.")
    with transaction.atomic():
        sheet.status = ScoreSheet.Status.RETURNED
        sheet.reopen_reason = reason.strip()
        sheet.save(update_fields=["status", "reopen_reason", "updated_at"])
        ResultSummary.objects.filter(
            session=sheet.session, term=sheet.term, classroom=sheet.assignment.classroom
        ).update(status=ResultSummary.Status.READY, published_at=None)
        _record(sheet, ResultApproval.Action.REOPENED, actor, reason)
    return sheet
