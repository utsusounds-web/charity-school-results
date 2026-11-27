def log(actor, action, *, obj=None, detail=None, request=None):
    from .models import AuditLog
    from school.models import SchoolEvent

    ip = None
    if request is not None:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        ip = forwarded.split(",")[0].strip() or request.META.get("REMOTE_ADDR")
    entry = AuditLog.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        action=action,
        model_name=obj.__class__.__name__ if obj is not None else "",
        object_id=str(getattr(obj, "pk", "") or ""),
        detail=detail or {},
        ip_address=ip,
    )
    SchoolEvent.objects.create(
        title=action,
        detail=_summary(actor, detail),
    )
    return entry


def _summary(actor, detail):
    who = getattr(actor, "display_name", "") if actor else "System"
    if not detail:
        return who
    parts = [f"{key}: {value}" for key, value in list(detail.items())[:3]]
    return f"{who} — " + ", ".join(str(p) for p in parts)
