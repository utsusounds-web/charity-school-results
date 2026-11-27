from django.core.management.base import BaseCommand, CommandError

from accounts.models import User
from backups.models import BackupRecord
from backups.services import BackupError, restore_backup


class Command(BaseCommand):
    help = "Restore the school database and media from a backup ZIP (requires --yes)."

    def add_arguments(self, parser):
        parser.add_argument("filename", help="Backup file name, for example schoolresult_20261120_180000.zip")
        parser.add_argument("--yes", action="store_true", help="Confirm the destructive operation.")
        parser.add_argument("--operator", default="", help="Username recorded in the activity log.")

    def handle(self, *args, **options):
        if not options["yes"]:
            raise CommandError("Refusing to restore without --yes. This replaces the live database.")
        record = BackupRecord.objects.filter(filename=options["filename"]).first()
        if record is None:
            raise CommandError(f"No backup record named {options['filename']}.")
        actor = None
        if options["operator"]:
            actor = User.objects.filter(username=options["operator"]).first()
        try:
            restored, safety = restore_backup(record, actor=actor)
        except BackupError as exc:
            raise CommandError(f"Restore failed: {exc}") from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Restored {restored.filename}. Safety copy: {safety.filename}. Restart the server."
            )
        )
