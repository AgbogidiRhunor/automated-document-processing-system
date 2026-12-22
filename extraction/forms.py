from django import forms

from core.forms import StyledFormMixin

from .models import ExtractionRule


class ExtractionRuleForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = ExtractionRule
        fields = ("profile", "field_name", "label", "field_type", "pattern", "pick",
                  "is_required", "order", "is_active")
        widgets = {"pattern": forms.Textarea(attrs={"rows": 3, "spellcheck": "false"})}
        help_texts = {
            "field_name": "Reuse a built-in field name (e.g. invoice_number) to add another pattern for it, "
                          "or choose a new name to add a new field.",
        }
