from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                return redirect("/login/?next=" + request.path)
            if user.role not in roles and not user.is_superuser:
                messages.error(request, "You do not have permission to access that page.")
                return redirect("/m/" if user.role == "TEACHER" else "/")
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


staff_required = role_required("ADMIN", "EXAMS")
admin_required = role_required("ADMIN")
