from django.core.management.base import BaseCommand, CommandError

from accounts.models import User
from backups.models import BackupRecord
from backups.services import BackupError, create_backup


class Command(BaseCommand):
    help = "Create a verified backup of the database and uploaded files."

    def add_arguments(self, parser):
        parser.add_argument("--note", default="", help="Short description stored with the backup.")
        parser.add_argument(
            "--manual", action="store_true", help="Label the backup as manual instead of automatic."
        )
        parser.add_argument("--operator", default="", help="Username recorded in the activity log.")

    def handle(self, *args, **options):
        actor = None
        if options["operator"]:
            actor = User.objects.filter(username=options["operator"]).first()
        kind = BackupRecord.Kind.MANUAL if options["manual"] else BackupRecord.Kind.AUTOMATIC
        try:
            record = create_backup(
                actor=actor, note=options["note"] or "Scheduled backup", kind=kind
            )
        except BackupError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Backup created: {record.filename} ({record.size_mb} MB)"))
