from django.db import migrations


def forwards(apps, schema_editor):
    SchoolSettings = apps.get_model("school", "SchoolSettings")
    for school in SchoolSettings.objects.all():
        value = (school.principal_name or "").strip().upper()
        if school.principal_name != value:
            school.principal_name = value
            school.save(update_fields=["principal_name"])


def backwards(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("school", "0005_cherith_school_name_all_caps"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
