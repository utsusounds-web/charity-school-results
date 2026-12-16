from django.db import migrations

FIELDS = ("first_name", "middle_name", "surname", "guardian_name")


def forwards(apps, schema_editor):
    Student = apps.get_model("students", "Student")
    for student in Student.objects.all():
        changed = []
        for field in FIELDS:
            value = (getattr(student, field) or "").strip().upper()
            if getattr(student, field) != value:
                setattr(student, field, value)
                changed.append(field)
        if changed:
            student.save(update_fields=changed)


def backwards(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("students", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
