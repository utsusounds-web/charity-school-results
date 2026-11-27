"""Backup and restore of the whole school (database + uploaded files).

A backup is a single ZIP containing a PostgreSQL custom-format dump, the media
folder and a manifest with a SHA-256 checksum. Backups live outside MEDIA_ROOT
so they are never exposed by the web server; only authenticated administrators
can download them.
"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from django.conf import settings
from django.db import connection, connections
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from audit.services import log
from config.branding import PRODUCT_NAME

from .models import BackupRecord

DUMP_NAME = "database.dump"
MANIFEST_NAME = "manifest.json"
PG_MAGIC = b"PGDMP"


class BackupError(RuntimeError):
    pass


def backup_dir():
    path = Path(settings.BACKUP_ROOT)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _pg_binary(name):
    override = os.environ.get("SCHOOLRESULT_PG_BIN") or getattr(settings, "PG_BIN", "")
    if override:
        candidate = Path(override) / (name + (".exe" if os.name == "nt" else ""))
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt":
        roots = [Path(r"C:\Program Files\PostgreSQL"), Path(r"C:\Program Files (x86)\PostgreSQL")]
        bundled = Path(getattr(settings, "APP_HOME", settings.BASE_DIR)) / "postgres" / "bin" / (name + ".exe")
        if bundled.is_file():
            return str(bundled)
        versions = []
        for root in roots:
            if root.is_dir():
                versions += [p for p in root.iterdir() if (p / "bin" / (name + ".exe")).is_file()]
        if versions:
            newest = sorted(versions, key=lambda p: p.name, reverse=True)[0]
            return str(newest / "bin" / (name + ".exe"))
    raise BackupError(
        f"{name} was not found. Install PostgreSQL tools or set SCHOOLRESULT_PG_BIN."
    )


def _db_params():
    db = settings.DATABASES["default"]
    return {
        "host": db.get("HOST") or "127.0.0.1",
        "port": str(db.get("PORT") or "5432"),
        "user": db.get("USER"),
        "password": db.get("PASSWORD") or "",
        "name": db.get("NAME"),
    }


def _run(args, env_extra=None):
    env = os.environ.copy()
    env.update(env_extra or {})
    env.setdefault("PGCONNECT_TIMEOUT", "15")
    completed = subprocess.run(
        args, capture_output=True, text=True, env=env, timeout=900, check=False
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise BackupError(detail[:800] or f"Command failed: {args[0]}")
    return completed.stdout


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _add_media(archive):
    media_root = Path(settings.MEDIA_ROOT)
    count = 0
    if not media_root.is_dir():
        return count
    for path in sorted(media_root.rglob("*")):
        if path.is_file():
            archive.write(path, f"media/{path.relative_to(media_root).as_posix()}")
            count += 1
    return count


def create_backup(actor=None, note="", kind=BackupRecord.Kind.MANUAL):
    params = _db_params()
    stamp = timezone.localtime().strftime("%Y%m%d_%H%M%S")
    filename = f"schoolresult_{stamp}.zip"
    target = backup_dir() / filename
    if target.exists():
        raise BackupError("A backup with this timestamp already exists. Try again in a second.")
    with tempfile.TemporaryDirectory(prefix="schoolresult_backup_") as temp:
        dump_path = Path(temp) / DUMP_NAME
        _run(
            [
                _pg_binary("pg_dump"),
                "-h", params["host"],
                "-p", params["port"],
                "-U", params["user"],
                "-d", params["name"],
                "--format=custom",
                "--compress=6",
                "--file", str(dump_path),
            ],
            {"PGPASSWORD": params["password"]},
        )
        if not dump_path.is_file() or dump_path.stat().st_size == 0:
            raise BackupError("The database dump is empty. Check the PostgreSQL service.")
        with open(dump_path, "rb") as handle:
            if handle.read(5) != PG_MAGIC:
                raise BackupError("The database dump is not in PostgreSQL custom format.")
        checksum = _sha256(dump_path)
        manifest = {
            "app": PRODUCT_NAME,
            "app_version": settings.APP_VERSION,
            "created_at": timezone.now().isoformat(),
            "database": params["name"],
            "dump": DUMP_NAME,
            "dump_bytes": dump_path.stat().st_size,
            "sha256": checksum,
        }
        partial = target.with_suffix(".part")
        with ZipFile(partial, "w", ZIP_DEFLATED, compresslevel=6) as archive:
            archive.write(dump_path, DUMP_NAME)
            manifest["media_files"] = _add_media(archive)
            archive.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2))
        partial.replace(target)
    record = BackupRecord.objects.create(
        filename=filename,
        kind=kind,
        note=(note or "").strip()[:255],
        size_bytes=target.stat().st_size,
        checksum=checksum,
        app_version=settings.APP_VERSION,
        created_by=actor if getattr(actor, "pk", None) else None,
    )
    log(
        actor,
        "backup.create",
        detail={"file": filename, "bytes": record.size_bytes, "kind": kind},
    )
    prune_backups()
    return record


def _record_path(record):
    path = backup_dir() / record.filename
    if not path.is_file():
        raise BackupError(f"The backup file {record.filename} is missing from {backup_dir()}.")
    return path


def verify_backup(record):
    path = _record_path(record)
    try:
        with ZipFile(path) as archive:
            names = set(archive.namelist())
            if DUMP_NAME not in names or MANIFEST_NAME not in names:
                return False, "The archive is missing its database dump or manifest."
            manifest = json.loads(archive.read(MANIFEST_NAME))
            with archive.open(DUMP_NAME) as handle:
                digest = hashlib.sha256()
                magic = handle.read(5)
                digest.update(magic)
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            if magic != PG_MAGIC:
                return False, "The database dump is not a PostgreSQL custom dump."
            if digest.hexdigest() != manifest.get("sha256"):
                return False, "Checksum mismatch — the backup is corrupt."
    except (OSError, KeyError, ValueError) as exc:
        return False, f"The backup could not be read: {exc}"
    return True, "Backup verified: dump intact and checksum matches."


def mark_verified(record):
    ok, message = verify_backup(record)
    if ok:
        record.verified_at = timezone.now()
        record.save(update_fields=["verified_at"])
    return ok, message


def restore_backup(record, actor=None):
    ok, message = verify_backup(record)
    if not ok:
        raise BackupError(message)
    safety = create_backup(
        actor=actor, note=f"Automatically saved before restoring {record.filename}",
        kind=BackupRecord.Kind.PRE_RESTORE,
    )
    params = _db_params()
    with tempfile.TemporaryDirectory(prefix="schoolresult_restore_") as temp:
        with ZipFile(_record_path(record)) as archive:
            dump_path = Path(temp) / DUMP_NAME
            with archive.open(DUMP_NAME) as source, open(dump_path, "wb") as target:
                shutil.copyfileobj(source, target)
            media_root = Path(settings.MEDIA_ROOT)
            media_root.mkdir(parents=True, exist_ok=True)
            for name in archive.namelist():
                if not name.startswith("media/") or name.endswith("/"):
                    continue
                relative = Path(name[len("media/"):])
                if relative.is_absolute() or ".." in relative.parts:
                    raise BackupError("The backup contains an unsafe file path.")
                destination = media_root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name) as source, open(destination, "wb") as target:
                    shutil.copyfileobj(source, target)
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = %s AND pid <> pg_backend_pid()",
                    [params["name"]],
                )
        except Exception:
            pass
        connections.close_all()
        _run(
            [
                _pg_binary("pg_restore"),
                "-h", params["host"],
                "-p", params["port"],
                "-U", params["user"],
                "-d", params["name"],
                "--clean",
                "--if-exists",
                "--no-owner",
                "--no-acl",
                "--single-transaction",
                str(dump_path),
            ],
            {"PGPASSWORD": params["password"]},
        )
    record.restored_at = timezone.now()
    record.save(update_fields=["restored_at"])
    log(
        actor,
        "backup.restore",
        detail={"file": record.filename, "safety_copy": safety.filename},
    )
    return record, safety


def prune_backups(keep=None):
    keep = keep or int(getattr(settings, "BACKUP_KEEP", 30) or 30)
    records = list(BackupRecord.objects.order_by("-created_at"))
    if len(records) <= max(keep, 1):
        return 0
    removed = 0
    for record in records[max(keep, 1):]:
        path = backup_dir() / record.filename
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            continue
        record.delete()
        removed += 1
    return removed


def reconcile_backups():
    """Register backup ZIPs found on disk but missing from the database.

    Restoring an older backup replaces the backup history table; the files stay
    on disk, so they are re-registered here instead of being silently lost.
    """
    known = set(BackupRecord.objects.values_list("filename", flat=True))
    added = 0
    for path in sorted(backup_dir().glob("schoolresult_*.zip")):
        if path.name in known:
            continue
        checksum = ""
        version = ""
        created = None
        try:
            with ZipFile(path) as archive:
                if MANIFEST_NAME in archive.namelist():
                    manifest = json.loads(archive.read(MANIFEST_NAME))
                    checksum = manifest.get("sha256", "")
                    version = manifest.get("app_version", "")
                    created = parse_datetime(manifest.get("created_at", ""))
        except (OSError, ValueError, KeyError):
            pass
        record = BackupRecord.objects.create(
            filename=path.name,
            kind=BackupRecord.Kind.AUTOMATIC,
            note="Recovered from the backup folder",
            size_bytes=path.stat().st_size,
            checksum=checksum,
            app_version=version,
        )
        if created is not None:
            BackupRecord.objects.filter(pk=record.pk).update(created_at=created)
        added += 1
    return added


def storage_summary():
    records = BackupRecord.objects.all()
    total = sum(record.size_bytes for record in records)
    return {
        "count": records.count(),
        "total_bytes": total,
        "total_mb": round(total / (1024 * 1024), 2),
        "last": records.first(),
        "folder": str(backup_dir()),
    }
