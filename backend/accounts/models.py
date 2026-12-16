from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Administrator"
        EXAMS = "EXAMS", "Examinations Officer"
        TEACHER = "TEACHER", "Teacher"

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.TEACHER)
    phone = models.CharField(max_length=30, blank=True)
    onboarding_completed_at = models.DateTimeField(
        null=True, blank=True,
        help_text="When a teacher finished the first-login quick lesson. Null means show it again at next teacher login.",
    )

    class Meta:
        ordering = ["first_name", "last_name", "username"]

    def get_full_name(self):
        full = super().get_full_name().strip()
        return full.upper() if full else ""

    def save(self, *args, **kwargs):
        self.first_name = (self.first_name or "").strip().upper()
        self.last_name = (self.last_name or "").strip().upper()
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def is_school_admin(self):
        return self.role == self.Role.ADMIN or self.is_superuser

    @property
    def can_review_results(self):
        return self.role in (self.Role.ADMIN, self.Role.EXAMS) or self.is_superuser


class LoginAttempt(models.Model):
    username = models.CharField(max_length=150, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    successful = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at"]
