from django import forms

from accounts.models import User
from teachers.models import Teacher


class TeacherForm(forms.ModelForm):
    first_name = forms.CharField(max_length=80)
    last_name = forms.CharField(max_length=80)
    username = forms.CharField(max_length=150)
    email = forms.EmailField(required=False)
    password1 = forms.CharField(
        label="Password", widget=forms.PasswordInput, required=False,
        help_text="Required for new teachers; leave blank to keep the current password.",
    )
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput, required=False)

    class Meta:
        model = Teacher
        fields = ("phone", "photo", "is_active")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].help_text = "Used to sign in on a phone or computer."
        for name in ("first_name", "last_name", "username", "email", "password1", "password2", "phone"):
            css = self.fields[name].widget.attrs
            css.setdefault("class", "input")
        if self.instance and self.instance.pk:
            user = self.instance.user
            self.fields["first_name"].initial = user.first_name
            self.fields["last_name"].initial = user.last_name
            self.fields["username"].initial = user.username
            self.fields["email"].initial = user.email

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        qs = User.objects.filter(username__iexact=username)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.user_id)
        if qs.exists():
            raise forms.ValidationError("That username is already in use.")
        return username

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        is_new = not (self.instance and self.instance.pk)
        if is_new and not password1:
            self.add_error("password1", "A password is required for a new teacher.")
        if password1 != password2:
            self.add_error("password2", "Passwords do not match.")
        if password1 and len(password1) < 8:
            self.add_error("password1", "Use at least 8 characters.")
        return cleaned

    def save(self, commit=True):
        teacher = super().save(commit=False)
        is_new = not teacher.pk
        if is_new:
            user = User(role=User.Role.TEACHER)
        else:
            user = teacher.user
        user.first_name = self.cleaned_data["first_name"]
        user.last_name = self.cleaned_data["last_name"]
        user.username = self.cleaned_data["username"]
        user.email = self.cleaned_data.get("email", "")
        user.phone = self.cleaned_data.get("phone", "")
        user.is_active = self.cleaned_data.get("is_active", True)
        if self.cleaned_data.get("password1"):
            user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
            teacher.user = user
            teacher.save()
        return teacher


class TeacherPasswordResetForm(forms.Form):
    password1 = forms.CharField(label="New password", widget=forms.PasswordInput, min_length=8)
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("password1") != cleaned.get("password2"):
            self.add_error("password2", "Passwords do not match.")
        return cleaned
