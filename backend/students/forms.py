from django import forms

from academics.models import AcademicSession, Classroom, House

from .models import Student


class StudentForm(forms.ModelForm):
    class Meta:
        model = Student
        fields = (
            "first_name", "middle_name", "surname", "gender", "date_of_birth",
            "admission_number", "admission_date", "classroom", "house", "photo", "status",
            "guardian_name", "guardian_phone", "address",
        )
        widgets = {
            "date_of_birth": forms.DateInput(attrs={"type": "date"}),
            "admission_date": forms.DateInput(attrs={"type": "date"}),
            "address": forms.Textarea(attrs={"rows": 2}),
            "admission_number": forms.TextInput(
                attrs={"placeholder": "Leave blank to auto-generate"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["classroom"].queryset = Classroom.objects.filter(
            is_active=True
        ).select_related("school_class")
        self.fields["classroom"].required = False
        self.fields["house"].queryset = House.objects.filter(is_active=True)
        self.fields["house"].required = False
        self.fields["house"].label = "Sporting house"
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, (forms.TextInput, forms.EmailInput, forms.NumberInput)):
                widget.attrs.setdefault("class", "input")
            elif isinstance(widget, (forms.Select,)):
                widget.attrs.setdefault("class", "input")
            elif isinstance(widget, forms.Textarea):
                widget.attrs.setdefault("class", "input")
            elif isinstance(widget, forms.DateInput):
                widget.attrs.setdefault("class", "input")


class PromotionForm(forms.Form):
    from_session = forms.ModelChoiceField(queryset=AcademicSession.objects.all())
    to_session = forms.ModelChoiceField(queryset=AcademicSession.objects.all())
    target_classroom = forms.ModelChoiceField(
        queryset=Classroom.objects.filter(is_active=True), required=False
    )
    action = forms.ChoiceField(
        choices=[
            ("PROMOTED", "Promote to next class"),
            ("REPEATED", "Repeat current class"),
            ("GRADUATED", "Mark as graduated"),
            ("WITHDRAWN", "Mark as withdrawn"),
        ]
    )
    note = forms.CharField(max_length=250, required=False)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("action") in ("PROMOTED", "REPEATED") and not cleaned.get("target_classroom"):
            self.add_error("target_classroom", "Select the destination class.")
        return cleaned
