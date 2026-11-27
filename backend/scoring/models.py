from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class ScoreSheet(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        SUBMITTED = "SUBMITTED", "Submitted"
        UNDER_REVIEW = "UNDER_REVIEW", "Under review"
        RETURNED = "RETURNED", "Returned for correction"
        APPROVED = "APPROVED", "Approved"
        PUBLISHED = "PUBLISHED", "Published"
        LOCKED = "LOCKED", "Locked"

    assignment = models.ForeignKey(
        "academics.TeacherAssignment", on_delete=models.CASCADE, related_name="sheets"
    )
    session = models.ForeignKey(
        "academics.AcademicSession", on_delete=models.CASCADE, related_name="score_sheets"
    )
    term = models.ForeignKey("academics.Term", on_delete=models.CASCADE, related_name="score_sheets")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    published_at = models.DateTimeField(null=True, blank=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    return_reason = models.TextField(blank=True)
    reopen_reason = models.TextField(blank=True)

    class Meta:
        unique_together = [("assignment", "term")]
        ordering = ["assignment__classroom__school_class__sort_order", "assignment__subject__name"]

    def __str__(self):
        return f"{self.assignment} — {self.term}"

    @property
    def teacher_can_edit(self):
        return self.status in (self.Status.DRAFT, self.Status.RETURNED)

    @property
    def is_approved(self):
        return self.status in (self.Status.APPROVED, self.Status.PUBLISHED, self.Status.LOCKED)

    def save(self, *args, **kwargs):
        if self.assignment_id:
            self.session_id = self.assignment.session_id
        super().save(*args, **kwargs)

    def clean(self):
        if self.assignment_id and self.term_id and self.assignment.session_id != self.term.session_id:
            raise ValidationError("The score sheet term must belong to the assignment's session.")


class ScoreEntry(models.Model):
    class Status(models.TextChoices):
        SCORED = "SCORED", "Scored"
        MISSING = "MISSING", "Missing"
        EXCUSED = "EXCUSED", "Excused"
        NOT_APPLICABLE = "NOT_APPLICABLE", "Not applicable"

    sheet = models.ForeignKey(ScoreSheet, on_delete=models.CASCADE, related_name="entries")
    student = models.ForeignKey(
        "students.Student", on_delete=models.CASCADE, related_name="score_entries"
    )
    category = models.ForeignKey(
        "assessments.AssessmentCategory", on_delete=models.PROTECT, related_name="entries"
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.MISSING)
    raw_score = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    client_uuid = models.UUIDField(null=True, blank=True, unique=True)
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    saved_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = [("sheet", "student", "category")]
        indexes = [
            models.Index(fields=["sheet", "student"]),
            models.Index(fields=["category"]),
        ]

    def __str__(self):
        return f"{self.student} {self.category}: {self.raw_score}"

    def clean(self):
        if self.status == self.Status.SCORED:
            if self.raw_score is None:
                raise ValidationError("A numeric score is required for a scored entry.")
            if self.raw_score < 0 or self.raw_score > self.category.max_score:
                raise ValidationError(
                    f"Score must be between 0 and {self.category.max_score:g}."
                )
        elif self.raw_score is not None:
            raise ValidationError("Non-scored entries must not carry a numeric score.")
