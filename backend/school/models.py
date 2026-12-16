from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class SchoolSettings(models.Model):
    name = models.CharField(max_length=200, default="")
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=60, blank=True)
    email = models.EmailField(blank=True)
    motto = models.CharField(max_length=200, blank=True)
    logo = models.ImageField(upload_to="school/logo/", blank=True)
    principal_name = models.CharField(max_length=120, blank=True)
    final_score_max = models.DecimalField(
        max_digits=6, decimal_places=2, default=Decimal("100"),
        help_text="Maximum final score used for grading (for example 100).",
    )
    show_position = models.BooleanField(default=True)
    show_attendance = models.BooleanField(default=True)
    next_term_begins = models.DateField(null=True, blank=True)
    report_footer_note = models.CharField(
        max_length=250, blank=True, default="This report is invalid without the school stamp."
    )
    is_configured = models.BooleanField(default=False)
    configured_at = models.DateTimeField(null=True, blank=True)
    teacher_signup_code_hash = models.CharField(
        max_length=128, blank=True,
        help_text="Hashed code teachers type to create their own account. Blank disables self-registration.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "School settings"
        verbose_name_plural = "School settings"

    def __str__(self):
        return self.name or "Unconfigured school"

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def save(self, *args, **kwargs):
        self.pk = 1
        self.principal_name = (self.principal_name or "").strip().upper()
        super().save(*args, **kwargs)


class GradeScale(models.Model):
    name = models.CharField(max_length=100)
    is_default = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_default", "name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_default:
            GradeScale.objects.exclude(pk=self.pk).update(is_default=False)

    def band_for(self, percentage):
        if percentage is None:
            return None
        for band in self.bands.all():
            if band.lower <= percentage <= band.upper:
                return band
        return None


class GradeBand(models.Model):
    scale = models.ForeignKey(GradeScale, on_delete=models.CASCADE, related_name="bands")
    grade = models.CharField(max_length=5)
    lower = models.DecimalField(max_digits=5, decimal_places=2)
    upper = models.DecimalField(max_digits=5, decimal_places=2)
    remark = models.CharField(max_length=80, blank=True)
    points = models.DecimalField(max_digits=4, decimal_places=2, default=0)

    class Meta:
        ordering = ["-lower"]
        unique_together = [("scale", "grade")]

    def __str__(self):
        return f"{self.grade} ({self.lower}-{self.upper})"

    def clean(self):
        if self.lower is None or self.upper is None:
            return
        if self.lower > self.upper:
            raise ValidationError("Lower bound cannot be greater than the upper bound.")
        if self.lower < 0 or self.upper > 100:
            raise ValidationError("Grade boundaries must fall between 0 and 100.")
        siblings = GradeBand.objects.filter(scale=self.scale).exclude(pk=self.pk)
        for band in siblings:
            if self.lower <= band.upper and self.upper >= band.lower:
                raise ValidationError(
                    f"This range overlaps with grade {band.grade} ({band.lower}-{band.upper})."
                )


def default_grade_bands(mode="waec"):
    """Starter grading bands; fully editable by the school after setup."""
    if mode == "primary":
        return [
            ("A", 70, 100, "Excellent", "5"),
            ("B", 60, 69.99, "Very Good", "4"),
            ("C", 50, 59.99, "Good", "3"),
            ("D", 40, 49.99, "Fair", "2"),
            ("E", 30, 39.99, "Weak", "1"),
            ("F", 0, 29.99, "Fail", "0"),
        ]
    return [
        ("A", 80, 100, "Excellent", "5"),
        ("B", 70, 79.99, "Very Good", "4"),
        ("C", 60, 69.99, "Good", "3"),
        ("D", 50, 59.99, "Fair", "2"),
        ("E", 40, 49.99, "Pass", "1"),
        ("F", 0, 39.99, "Fail", "0"),
    ]


def seed_grade_scale(name="WAEC Grading Scale", mode="waec"):
    scale, created = GradeScale.objects.get_or_create(name=name, defaults={"is_default": True})
    if created or not scale.bands.exists():
        for grade, lower, upper, remark, points in default_grade_bands(mode):
            GradeBand.objects.create(
                scale=scale, grade=grade, lower=lower, upper=upper, remark=remark, points=points
            )
    if not GradeScale.objects.filter(is_default=True).exists():
        scale.is_default = True
        scale.save()
    return scale


def get_default_scale():
    return GradeScale.objects.filter(is_default=True).prefetch_related("bands").first()


class SchoolLogo(models.Model):
    """A logo the school can switch to at any time.

    The active logo is mirrored onto SchoolSettings.logo so every existing
    consumer (report cards, PDFs, the teacher portal) keeps working.
    """

    image = models.ImageField(upload_to="school/logos/")
    label = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.label or self.image.name


class SchoolEvent(models.Model):
    """Recent activity feed shown on the dashboard (mirrors audit entries)."""

    title = models.CharField(max_length=200)
    detail = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at"]
