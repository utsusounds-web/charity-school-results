from django.db import migrations

OLD_NAMES = ["CHERITh Schools", "Cherith Schools"]
NEW_NAME = "CHERITH SCHOOLS"


def forwards(apps, schema_editor):
    SchoolSettings = apps.get_model("school", "SchoolSettings")
    SchoolSettings.objects.filter(name__in=OLD_NAMES).update(name=NEW_NAME)
    SchoolLogo = apps.get_model("school", "SchoolLogo")
    SchoolLogo.objects.filter(label="CHERITh Schools crest").update(
        label="CHERITH SCHOOLS crest"
    )
    GradeScale = apps.get_model("school", "GradeScale")
    GradeScale.objects.filter(name="CHERITh Schools Grading Scale").update(
        name="CHERITH SCHOOLS Grading Scale"
    )


def backwards(apps, schema_editor):
    SchoolSettings = apps.get_model("school", "SchoolSettings")
    SchoolSettings.objects.filter(name=NEW_NAME).update(name="CHERITh Schools")


class Migration(migrations.Migration):
    dependencies = [
        ("school", "0003_schoolsettings_teacher_signup_code_hash"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
