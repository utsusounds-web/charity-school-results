from django.conf import settings
from django.db import models


class SubjectResult(models.Model):
    student = models.ForeignKey(
        "students.Student", on_delete=models.CASCADE, related_name="subject_results"
    )
    session = models.ForeignKey(
        "academics.AcademicSession", on_delete=models.CASCADE, related_name="subject_results"
    )
    term = models.ForeignKey("academics.Term", on_delete=models.CASCADE, related_name="subject_results")
    subject = models.ForeignKey(
        "academics.Subject", on_delete=models.CASCADE, related_name="subject_results"
    )
    classroom = models.ForeignKey(
        "academics.Classroom", on_delete=models.PROTECT, related_name="subject_results"
    )
    raw_total = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    max_total = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    final_percentage = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    grade = models.CharField(max_length=5, blank=True)
    grade_point = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    remark = models.CharField(max_length=80, blank=True)
    is_complete = models.BooleanField(default=False)
    components = models.JSONField(default=list, blank=True)
    computed_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("student", "term", "subject")]
        ordering = ["subject__name"]
        indexes = [
            models.Index(fields=["term", "classroom"]),
            models.Index(fields=["student", "term"]),
        ]

    def __str__(self):
        return f"{self.student} — {self.subject} — {self.term}"


class ResultSummary(models.Model):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        READY = "READY", "Ready"
        PUBLISHED = "PUBLISHED", "Published"

    student = models.ForeignKey(
        "students.Student", on_delete=models.CASCADE, related_name="result_summaries"
    )
    session = models.ForeignKey(
        "academics.AcademicSession", on_delete=models.CASCADE, related_name="result_summaries"
    )
    term = models.ForeignKey("academics.Term", on_delete=models.CASCADE, related_name="result_summaries")
    classroom = models.ForeignKey(
        "academics.Classroom", on_delete=models.PROTECT, related_name="result_summaries"
    )
    subjects_offered = models.PositiveIntegerField(default=0)
    subjects_complete = models.PositiveIntegerField(default=0)
    total_score = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    average = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    position = models.PositiveIntegerField(null=True, blank=True)
    class_size = models.PositiveIntegerField(default=0)
    class_average = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    attendance_present = models.PositiveIntegerField(default=0)
    attendance_total = models.PositiveIntegerField(default=0)
    class_teacher_remark = models.TextField(blank=True)
    principal_remark = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    published_at = models.DateTimeField(null=True, blank=True)
    computed_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("student", "term")]
        ordering = ["position", "student__surname", "student__first_name"]
        indexes = [models.Index(fields=["term", "classroom", "position"])]

    def __str__(self):
        return f"{self.student} — {self.term}"


class ResultApproval(models.Model):
    class Action(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        REVIEWED = "REVIEWED", "Reviewed"
        RETURNED = "RETURNED", "Returned for correction"
        APPROVED = "APPROVED", "Approved"
        PUBLISHED = "PUBLISHED", "Published"
        LOCKED = "LOCKED", "Locked"
        REOPENED = "REOPENED", "Reopened"

    sheet = models.ForeignKey(
        "scoring.ScoreSheet", on_delete=models.CASCADE, related_name="approval_history"
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.action} — {self.sheet_id}"
