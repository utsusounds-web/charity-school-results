from django import forms

from .models import GradeBand, GradeScale, SchoolSettings


class SetupForm(forms.ModelForm):
    session_name = forms.CharField(
        label="Academic session", max_length=40, initial="2026/2027",
        help_text="For example 2026/2027",
    )
    session_start = forms.DateField(label="Session starts", widget=forms.DateInput(attrs={"type": "date"}))
    session_end = forms.DateField(label="Session ends", widget=forms.DateInput(attrs={"type": "date"}))
    term_number = forms.ChoiceField(
        label="Starting term",
        choices=[(1, "First Term"), (2, "Second Term"), (3, "Third Term")],
    )
    term_start = forms.DateField(label="Term starts", widget=forms.DateInput(attrs={"type": "date"}))
    term_end = forms.DateField(label="Term ends", widget=forms.DateInput(attrs={"type": "date"}))
    next_term_begins = forms.DateField(
        label="Next term begins", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    grading_preset = forms.ChoiceField(
        label="Grading scale",
        choices=[("waec", "WAEC style (A 80-100, B 70-79, ...)"), ("primary", "Primary style (A 70+, B 60+, ...)")],
        initial="waec",
    )
    load_starter_assessments = forms.BooleanField(
        label="Create starter assessment categories (First CA 20, Second CA 20, Classwork 10, Project 10, Examination 40)",
        initial=True,
        required=False,
        help_text="You can change, remove or add categories after setup.",
    )
    admin_first_name = forms.CharField(label="Administrator first name", max_length=80)
    admin_last_name = forms.CharField(label="Administrator surname", max_length=80)
    admin_username = forms.CharField(label="Administrator username", max_length=150)
    admin_password = forms.CharField(label="Administrator password", widget=forms.PasswordInput, min_length=8)
    admin_password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput)

    class Meta:
        model = SchoolSettings
        fields = (
            "name", "address", "phone", "email", "motto", "logo",
            "final_score_max", "principal_name",
        )
        widgets = {"address": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field.widget, (forms.TextInput, forms.NumberInput, forms.EmailInput, forms.Textarea, forms.Select)):
                field.widget.attrs.setdefault("class", "input")
        # This customized build carries the school's website identity
        # automatically (see cherith_profile): setup never requires the
        # school to re-enter its name, contacts, motto, principal or logo.
        # Blank values are filled from the school profile when setup saves.
        for field_name in (
            "name", "address", "phone", "email", "motto", "logo",
            "final_score_max", "principal_name", "grading_preset",
        ):
            self.fields[field_name].required = False

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("admin_password") != cleaned.get("admin_password2"):
            self.add_error("admin_password2", "Passwords do not match.")
        if cleaned.get("session_start") and cleaned.get("session_end"):
            if cleaned["session_start"] >= cleaned["session_end"]:
                self.add_error("session_end", "The session must end after it starts.")
        return cleaned


class SchoolSettingsForm(forms.ModelForm):
    class Meta:
        model = SchoolSettings
        fields = (
            "name", "motto", "address", "phone", "email", "principal_name",
            "final_score_max", "show_position", "show_attendance",
            "next_term_begins", "report_footer_note",
        )
        widgets = {
            "address": forms.Textarea(attrs={"rows": 3}),
            "next_term_begins": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field.widget, (forms.TextInput, forms.NumberInput, forms.EmailInput, forms.Textarea, forms.Select, forms.DateInput)):
                field.widget.attrs.setdefault("class", "input")


class GradeScaleForm(forms.ModelForm):
    class Meta:
        model = GradeScale
        fields = ("name", "is_default")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].widget.attrs.setdefault("class", "input")


class GradeBandForm(forms.ModelForm):
    class Meta:
        model = GradeBand
        fields = ("grade", "lower", "upper", "points", "remark")

    def __init__(self, *args, scale=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.scale = scale or (self.instance.scale if self.instance.pk else None)
        if self.scale is not None and self.instance.scale_id is None:
            self.instance.scale = self.scale
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "input")

    def clean_grade(self):
        grade = (self.cleaned_data.get("grade") or "").strip().upper()
        if not grade:
            raise forms.ValidationError("Enter a grade label.")
        siblings = GradeBand.objects.filter(scale=self.scale, grade=grade)
        if self.instance.pk:
            siblings = siblings.exclude(pk=self.instance.pk)
        if siblings.exists():
            raise forms.ValidationError(f"Grade {grade} already exists on this scale.")
        return grade

    def save(self, commit=True):
        band = super().save(commit=False)
        if self.scale is not None:
            band.scale = self.scale
        if commit:
            band.save()
        return band
