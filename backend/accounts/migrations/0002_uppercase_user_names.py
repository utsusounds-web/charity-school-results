from django.db import migrations


def forwards(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    for user in User.objects.all():
        first = (user.first_name or "").strip().upper()
        last = (user.last_name or "").strip().upper()
        if user.first_name != first or user.last_name != last:
            user.first_name = first
            user.last_name = last
            user.save(update_fields=["first_name", "last_name"])


def backwards(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
