from django import forms
from django.contrib.auth import authenticate

from .models import LoginAttempt, User


class LoginForm(forms.Form):
    username = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"autofocus": True}))
    password = forms.CharField(widget=forms.PasswordInput)

    def __init__(self, *args, request=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.user = None

    def clean(self):
        cleaned = super().clean()
        username = cleaned.get("username")
        password = cleaned.get("password")
        if not username or not password:
            return cleaned

        from django.conf import settings
        from django.utils import timezone
        from datetime import timedelta

        window_start = timezone.now() - timedelta(minutes=settings.LOGIN_FAILURE_WINDOW_MINUTES)
        failures = LoginAttempt.objects.filter(
            username__iexact=username, successful=False, created_at__gte=window_start
        ).count()
        if failures >= settings.LOGIN_FAILURE_LIMIT:
            raise forms.ValidationError(
                "Too many failed attempts. Wait a few minutes before trying again."
            )

        self.user = authenticate(
            self.request, username=username, password=password
        )
        ip = None
        if self.request:
            ip = self.request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or (
                self.request.META.get("REMOTE_ADDR")
            )
        LoginAttempt.objects.create(username=username, ip_address=ip, successful=self.user is not None)
        if self.user is None:
            raise forms.ValidationError("Incorrect username or password.")
        if not self.user.is_active:
            raise forms.ValidationError("This account has been disabled.")
        return cleaned


class AdminCreateForm(forms.ModelForm):
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput, min_length=8)
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput)

    class Meta:
        model = User
        fields = ("first_name", "last_name", "username", "email", "phone", "role")

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("password1") != cleaned.get("password2"):
            self.add_error("password2", "Passwords do not match.")
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user
