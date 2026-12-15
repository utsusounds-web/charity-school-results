from django.db import migrations

NEW_NAME = "CHERITH SCHOOLS"


def forwards(apps, schema_editor):
    SchoolSettings = apps.get_model("school", "SchoolSettings")
    for school in SchoolSettings.objects.all():
        if school.name and school.name.lower() == "cherith schools":
            if school.name != NEW_NAME:
                school.name = NEW_NAME
                school.save(update_fields=["name"])


def backwards(apps, schema_editor):
    SchoolSettings = apps.get_model("school", "SchoolSettings")
    SchoolSettings.objects.filter(name=NEW_NAME).update(name="cherith schools")


class Migration(migrations.Migration):
    dependencies = [
        ("school", "0004_cherith_school_name_caps"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
