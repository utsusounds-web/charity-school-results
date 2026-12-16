from django import forms

from .models import (
    AcademicSession,
    ClassSubject,
    Classroom,
    House,
    SchoolClass,
    Subject,
    TeacherAssignment,
    Term,
)


class DateInput(forms.DateInput):
    input_type = "date"


class SessionForm(forms.ModelForm):
    class Meta:
        model = AcademicSession
        fields = ("name", "start_date", "end_date", "is_active")
        widgets = {"start_date": DateInput(), "end_date": DateInput()}


class TermForm(forms.ModelForm):
    class Meta:
        model = Term
        fields = ("session", "number", "start_date", "end_date", "next_term_begins", "is_active")
        widgets = {
            "start_date": DateInput(),
            "end_date": DateInput(),
            "next_term_begins": DateInput(),
        }


class SchoolClassForm(forms.ModelForm):
    class Meta:
        model = SchoolClass
        fields = ("name", "sort_order", "is_active")


class ClassroomForm(forms.ModelForm):
    class Meta:
        model = Classroom
        fields = ("school_class", "arm", "is_active")


class SubjectForm(forms.ModelForm):
    class Meta:
        model = Subject
        fields = ("name", "code", "is_active")


class HouseForm(forms.ModelForm):
    class Meta:
        model = House
        fields = ("name", "color", "sort_order", "is_active")
        widgets = {
            "color": forms.TextInput(attrs={"type": "color", "class": "input"}),
            "name": forms.TextInput(attrs={"class": "input"}),
            "sort_order": forms.NumberInput(attrs={"class": "input"}),
        }


class ClassSubjectForm(forms.ModelForm):
    class Meta:
        model = ClassSubject
        fields = ("classroom", "subject")


class TeacherAssignmentForm(forms.ModelForm):
    class Meta:
        model = TeacherAssignment
        fields = ("teacher", "classroom", "subject", "session")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["teacher"].queryset = self.fields["teacher"].queryset.filter(
            is_active=True
        ).select_related("user")
        self.fields["session"].initial = AcademicSession.objects.filter(is_active=True).first()
