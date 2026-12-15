from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class AssessmentCategory(models.Model):
    """A configurable score component (First CA, Exam, Project, ...).

    Categories with no class/subject apply everywhere; otherwise they apply to the
    selected class or subject only. The final percentage is normalized from the
    configured weights, so schools are not forced into a 100-mark structure.
    """

    name = models.CharField(max_length=80)
    max_score = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("20"))
    weight = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True,
        help_text="Contribution to the final 100%. Leave blank to use the maximum score.",
    )
    sort_order = models.PositiveIntegerField(default=0)
    is_compulsory = models.BooleanField(default=True)
    school_class = models.ForeignKey(
        "academics.SchoolClass", on_delete=models.CASCADE, null=True, blank=True,
        related_name="assessment_categories",
        help_text="Leave blank to apply to every class.",
    )
    subject = models.ForeignKey(
        "academics.Subject", on_delete=models.CASCADE, null=True, blank=True,
        related_name="assessment_categories",
        help_text="Leave blank to apply to every subject.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "id"]
        verbose_name_plural = "Assessment categories"

    def __str__(self):
        return f"{self.name} (max {self.max_score:g})"

    def clean(self):
        if self.max_score is not None and self.max_score <= 0:
            raise ValidationError({"max_score": "Maximum score must be greater than zero."})
        if self.weight is not None and self.weight <= 0:
            raise ValidationError({"weight": "Weight must be greater than zero."})

    @property
    def effective_weight(self):
        return self.weight if self.weight is not None else self.max_score


def categories_for(classroom, subject):
    school_class = classroom.school_class
    return AssessmentCategory.objects.filter(is_active=True).filter(
        Q(school_class__isnull=True) | Q(school_class=school_class),
        Q(subject__isnull=True) | Q(subject=subject),
    ).order_by("sort_order", "id")


def starter_categories():
    """Default components for a new school.

    The school administrator can rename, re-mark, re-order or disable any of
    these from the assessment configuration page before scores are entered.
    Classwork and Project start out optional so a subject without them is
    not blocked from completing results.
    """
    return [
        {"name": "First CA", "max_score": 20, "sort_order": 1, "is_compulsory": True},
        {"name": "Second CA", "max_score": 20, "sort_order": 2, "is_compulsory": True},
        {"name": "Classwork", "max_score": 10, "sort_order": 3, "is_compulsory": False},
        {"name": "Project", "max_score": 10, "sort_order": 4, "is_compulsory": False},
        {"name": "Examination", "max_score": 40, "sort_order": 5, "is_compulsory": True},
    ]
