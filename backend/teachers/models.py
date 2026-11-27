from django.conf import settings
from django.db import models, transaction
from django.utils import timezone

from students.models import IDSequence


class Teacher(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="teacher_profile"
    )
    staff_id = models.CharField(max_length=30, unique=True, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    photo = models.ImageField(upload_to="teacher_photos/", blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["user__first_name", "user__last_name"]

    def __str__(self):
        return f"{self.full_name} ({self.staff_id})"

    @property
    def full_name(self):
        return self.user.display_name

    def save(self, *args, **kwargs):
        if not self.staff_id:
            year = timezone.localdate().year
            number = IDSequence.next_value(f"teacher-{year}")
            self.staff_id = f"TCH/{year}/{number:03d}"
        super().save(*args, **kwargs)

    def assigned_pairs(self, session):
        return self.assignments.filter(session=session).select_related("classroom", "subject")


def create_teacher(*, first_name, last_name, username, password, email="", phone="", photo=None):
    from accounts.models import User

    with transaction.atomic():
        user = User(
            username=username,
            first_name=first_name,
            last_name=last_name,
            email=email,
            phone=phone,
            role=User.Role.TEACHER,
        )
        user.set_password(password)
        user.save()
        teacher = Teacher.objects.create(user=user, phone=phone, photo=photo)
    return teacher
