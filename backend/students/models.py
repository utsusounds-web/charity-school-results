from django.db import IntegrityError, models, transaction
from django.utils import timezone


class IDSequence(models.Model):
    key = models.CharField(max_length=60, unique=True)
    value = models.PositiveIntegerField(default=0)

    @classmethod
    def next_value(cls, key):
        with transaction.atomic():
            try:
                with transaction.atomic():
                    seq, _ = cls.objects.select_for_update().get_or_create(key=key)
            except IntegrityError:
                seq = cls.objects.select_for_update().get(key=key)
            seq.value += 1
            seq.save(update_fields=["value"])
            return seq.value


class Student(models.Model):
    class Gender(models.TextChoices):
        MALE = "M", "Male"
        FEMALE = "F", "Female"

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        TRANSFERRED = "TRANSFERRED", "Transferred"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"
        GRADUATED = "GRADUATED", "Graduated"

    student_id = models.CharField(max_length=30, unique=True, blank=True)
    admission_number = models.CharField(max_length=40, unique=True, blank=True)
    first_name = models.CharField(max_length=80)
    middle_name = models.CharField(max_length=80, blank=True)
    surname = models.CharField(max_length=80)
    gender = models.CharField(max_length=1, choices=Gender.choices)
    date_of_birth = models.DateField(null=True, blank=True)
    photo = models.ImageField(upload_to="student_photos/", blank=True)
    admission_date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    classroom = models.ForeignKey(
        "academics.Classroom", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="students",
    )
    house = models.ForeignKey(
        "academics.House", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="students",
    )
    guardian_name = models.CharField(max_length=120, blank=True)
    guardian_phone = models.CharField(max_length=40, blank=True)
    address = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["surname", "first_name"]
        indexes = [
            models.Index(fields=["surname", "first_name"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self):
        return f"{self.full_name} ({self.student_id})"

    @property
    def full_name(self):
        return " ".join(
            part for part in [self.first_name, self.middle_name, self.surname] if part
        ).upper()

    @property
    def formal_name(self):
        return " ".join(
            part for part in [self.surname, self.first_name, self.middle_name] if part
        ).upper()

    @property
    def initials(self):
        return f"{self.first_name[:1]}{self.surname[:1]}".upper()

    @property
    def age(self):
        if not self.date_of_birth:
            return None
        today = timezone.localdate()
        return today.year - self.date_of_birth.year - (
            (today.month, today.day) < (self.date_of_birth.month, self.date_of_birth.day)
        )

    def save(self, *args, **kwargs):
        self.first_name = (self.first_name or "").strip().upper()
        self.middle_name = (self.middle_name or "").strip().upper()
        self.surname = (self.surname or "").strip().upper()
        self.guardian_name = (self.guardian_name or "").strip().upper()
        year = (self.admission_date or timezone.localdate()).year
        if not self.student_id or not self.admission_number:
            number = IDSequence.next_value(f"student-{year}")
            if not self.student_id:
                self.student_id = f"SR/{year}/{number:04d}"
            if not self.admission_number:
                self.admission_number = f"ADM/{year}/{number:04d}"
        super().save(*args, **kwargs)

    @property
    def current_enrollment(self):
        return self.enrollments.select_related("classroom", "session").order_by("-session__start_date").first()


class PromotionRecord(models.Model):
    class Action(models.TextChoices):
        PROMOTED = "PROMOTED", "Promoted"
        REPEATED = "REPEATED", "Repeated"
        TRANSFERRED = "TRANSFERRED", "Transferred out"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"
        GRADUATED = "GRADUATED", "Graduated"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="promotion_records")
    from_session = models.ForeignKey(
        "academics.AcademicSession", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    to_session = models.ForeignKey(
        "academics.AcademicSession", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    from_classroom = models.ForeignKey(
        "academics.Classroom", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    to_classroom = models.ForeignKey(
        "academics.Classroom", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    note = models.CharField(max_length=250, blank=True)
    performed_by = models.ForeignKey(
        "accounts.User", on_delete=models.SET_NULL, null=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
