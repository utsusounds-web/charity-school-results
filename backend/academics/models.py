import re

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class AcademicSession(models.Model):
    name = models.CharField(max_length=40, unique=True, help_text="For example 2026/2027")
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=False)

    class Meta:
        ordering = ["-start_date", "-name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self.is_active:
            AcademicSession.objects.exclude(pk=self.pk).update(is_active=False)
            if self.pk:
                Term.objects.exclude(session=self).update(is_active=False)
        super().save(*args, **kwargs)


class Term(models.Model):
    class Number(models.IntegerChoices):
        FIRST = 1, "First Term"
        SECOND = 2, "Second Term"
        THIRD = 3, "Third Term"

    session = models.ForeignKey(AcademicSession, on_delete=models.CASCADE, related_name="terms")
    number = models.PositiveSmallIntegerField(choices=Number.choices)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    next_term_begins = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=False)

    class Meta:
        ordering = ["session", "number"]
        unique_together = [("session", "number")]

    def __str__(self):
        return f"{self.get_number_display()} — {self.session.name}"

    @property
    def name(self):
        return self.get_number_display()

    def save(self, *args, **kwargs):
        if self.is_active:
            Term.objects.exclude(pk=self.pk).update(is_active=False)
            if not self.session.is_active:
                self.session.is_active = True
                self.session.save(update_fields=["is_active"])
        super().save(*args, **kwargs)


class SchoolClass(models.Model):
    name = models.CharField(max_length=60, unique=True, help_text="For example JSS 1 or SS 2")
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class Classroom(models.Model):
    """A class arm: the actual group students are enrolled in (e.g. JSS 1A)."""

    school_class = models.ForeignKey(SchoolClass, on_delete=models.CASCADE, related_name="arms")
    arm = models.CharField(max_length=20, blank=True, help_text="For example A, B, Gold")
    is_active = models.BooleanField(default=True)
    form_code_hash = models.CharField(
        max_length=128, blank=True,
        help_text="Hashed code the form teacher types on her phone to claim this class.",
    )

    class Meta:
        ordering = ["school_class__sort_order", "school_class__name", "arm"]
        unique_together = [("school_class", "arm")]

    def __str__(self):
        return self.display_name

    @property
    def display_name(self):
        return f"{self.school_class.name} {self.arm}".strip()


class Subject(models.Model):
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=20, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.code})"


class ClassSubject(models.Model):
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, related_name="class_subjects")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="class_links")

    class Meta:
        unique_together = [("classroom", "subject")]
        ordering = ["subject__name"]

    def __str__(self):
        return f"{self.classroom.display_name} — {self.subject.name}"


class House(models.Model):
    """A sporting house (for example Grace House or Praise House).

    The administrator defines how many houses the school has and the
    colour of each. Students belong to at most one house; the colour
    follows the house everywhere the student is shown.
    """

    name = models.CharField(max_length=80, unique=True)
    color = models.CharField(max_length=7, default="#2563eb", help_text="Hex colour, for example #2563eb.")
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name

    def clean(self):
        self.name = (self.name or "").strip()
        self.color = (self.color or "").strip()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", self.color):
            raise ValidationError({"color": "Use a hex colour such as #2563eb."})

    @property
    def text_color(self):
        """Readable text colour (white or navy) on this house colour."""
        value = (self.color or "#2563eb").lstrip("#")
        try:
            red, green, blue = (int(value[i : i + 2], 16) for i in (0, 2, 4))
        except (TypeError, ValueError):
            return "#ffffff"
        luminance = 0.299 * red + 0.587 * green + 0.114 * blue
        return "#0b2545" if luminance > 150 else "#ffffff"


class Enrollment(models.Model):
    from students.models import Student

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="enrollments")
    classroom = models.ForeignKey(Classroom, on_delete=models.PROTECT, related_name="enrollments")
    session = models.ForeignKey(AcademicSession, on_delete=models.CASCADE, related_name="enrollments")
    enrolled_on = models.DateField(auto_now_add=True)

    class Meta:
        unique_together = [("student", "session")]
        ordering = ["classroom__school_class__sort_order", "student__surname", "student__first_name"]

    def __str__(self):
        return f"{self.student} — {self.classroom.display_name} ({self.session.name})"


class TeacherAssignment(models.Model):
    from teachers.models import Teacher

    teacher = models.ForeignKey(Teacher, on_delete=models.CASCADE, related_name="assignments")
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, related_name="teacher_assignments")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="teacher_assignments")
    session = models.ForeignKey(AcademicSession, on_delete=models.CASCADE, related_name="teacher_assignments")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["classroom", "subject", "session"],
                name="one_teacher_per_class_subject_session",
            )
        ]
        ordering = ["classroom__school_class__sort_order", "subject__name"]

    def __str__(self):
        return f"{self.teacher.full_name} — {self.subject.name} — {self.classroom.display_name}"

    def clean(self):
        if self.classroom_id and self.subject_id:
            if not ClassSubject.objects.filter(classroom=self.classroom, subject=self.subject).exists():
                raise ValidationError(
                    "That subject is not offered by this class. Add it to the class subjects first."
                )


class FormTeacherAssignment(models.Model):
    """The teacher who owns a class folder for one session.

    The form teacher sees every subject's results for the class and writes the
    form teacher and principal remarks. Scores stay with the subject teachers.
    """

    classroom = models.ForeignKey(
        Classroom, on_delete=models.CASCADE, related_name="form_teacher_assignments"
    )
    session = models.ForeignKey(
        AcademicSession, on_delete=models.CASCADE, related_name="form_teacher_assignments"
    )
    teacher = models.ForeignKey(
        "teachers.Teacher", on_delete=models.CASCADE, related_name="form_classes"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["classroom", "session"],
                name="one_form_teacher_per_class_session",
            )
        ]
        ordering = ["classroom__school_class__sort_order", "classroom__arm"]

    def __str__(self):
        return f"{self.teacher.full_name} — {self.classroom.display_name} ({self.session.name})"
