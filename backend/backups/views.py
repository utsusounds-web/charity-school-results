from django.contrib import messages
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import admin_required
from audit.services import log

from .models import BackupRecord
from .services import (
    BackupError,
    backup_dir,
    create_backup,
    mark_verified,
    reconcile_backups,
    restore_backup,
    storage_summary,
)


@admin_required
def backup_index(request):
    reconcile_backups()
    if request.method == "POST":
        action = request.POST.get("action")
        record = None
        try:
            if action == "create":
                record = create_backup(
                    request.user, note=request.POST.get("note", ""), kind=BackupRecord.Kind.MANUAL
                )
                messages.success(
                    request,
                    f"Backup created: {record.filename} ({record.size_mb} MB).",
                )
            elif action == "verify":
                record = get_object_or_404(BackupRecord, pk=request.POST.get("record"))
                ok, message = mark_verified(record)
                if ok:
                    log(request.user, "backup.verify", detail={"file": record.filename})
                    messages.success(request, message)
                else:
                    messages.error(request, message)
            else:
                messages.error(request, "Unknown backup action.")
        except BackupError as exc:
            messages.error(request, str(exc))
        except OSError as exc:
            messages.error(request, f"The backup could not be written: {exc}")
        return redirect("/backups/")
    return render(
        request,
        "backups/index.html",
        {
            "records": BackupRecord.objects.select_related("created_by"),
            "summary": storage_summary(),
            "folder": str(backup_dir()),
        },
    )


@admin_required
def download_backup(request, pk):
    record = get_object_or_404(BackupRecord, pk=pk)
    path = backup_dir() / record.filename
    if not path.is_file():
        raise Http404("The backup file is missing from disk.")
    log(request.user, "backup.download", detail={"file": record.filename}, request=request)
    return FileResponse(
        open(path, "rb"), as_attachment=True, filename=record.filename, content_type="application/zip"
    )


@admin_required
def restore_page(request, pk):
    record = get_object_or_404(BackupRecord, pk=pk)
    if request.method == "POST":
        if request.POST.get("confirm", "").strip() != "RESTORE":
            messages.error(request, 'Type RESTORE exactly in the confirmation box.')
            return redirect(f"/backups/{record.pk}/restore/")
        if not request.POST.get("acknowledged"):
            messages.error(request, "Tick the acknowledgement before restoring.")
            return redirect(f"/backups/{record.pk}/restore/")
        try:
            log(
                request.user,
                "backup.restore_start",
                detail={"file": record.filename},
                request=request,
            )
        except Exception:
            pass
        try:
            restored, safety = restore_backup(record, actor=request.user)
        except BackupError as exc:
            messages.error(request, f"Restore failed: {exc}")
            return redirect("/backups/")
        except Exception as exc:
            messages.error(request, f"Restore failed unexpectedly: {exc}")
            return redirect("/backups/")
        return render(
            request,
            "backups/restore_done.html",
            {"filename": restored.filename, "safety": safety.filename},
        )
    return render(request, "backups/restore_confirm.html", {"record": record})


@admin_required
@require_POST
def delete_backup(request, pk):
    record = get_object_or_404(BackupRecord, pk=pk)
    if BackupRecord.objects.count() <= 1:
        messages.error(request, "The only backup cannot be deleted. Create another one first.")
        return redirect("/backups/")
    path = backup_dir() / record.filename
    try:
        if path.is_file():
            path.unlink()
    except OSError as exc:
        messages.error(request, f"The file could not be deleted: {exc}")
        return redirect("/backups/")
    log(request.user, "backup.delete", detail={"file": record.filename}, request=request)
    record.delete()
    messages.success(request, f"Deleted {record.filename}.")
    return redirect("/backups/")
