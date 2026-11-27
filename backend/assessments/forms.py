from django import forms

from .models import AssessmentCategory


class AssessmentCategoryForm(forms.ModelForm):
    class Meta:
        model = AssessmentCategory
        fields = (
            "name", "max_score", "weight", "sort_order", "is_compulsory",
            "school_class", "subject", "is_active",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, (forms.TextInput, forms.NumberInput, forms.Select)):
                field.widget.attrs.setdefault("class", "input")
        self.fields["weight"].help_text = "Optional. Leave blank to use the maximum score."
