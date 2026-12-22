from django import forms

from core.forms import StyledFormMixin

from .models import DocumentCategory


def parse_keywords(text):
    """'term | weight' per line (weight optional, default 1) -> dict."""
    keywords = {}
    for number, line in enumerate((text or "").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        term, _, weight = line.partition("|")
        term = term.strip().lower()
        if not term:
            raise forms.ValidationError(f"Line {number}: keyword is empty.")
        try:
            value = float(weight.strip()) if weight.strip() else 1.0
        except ValueError:
            raise forms.ValidationError(f"Line {number}: '{weight.strip()}' is not a number.")
        if not 0 < value <= 20:
            raise forms.ValidationError(f"Line {number}: weight must be between 0 and 20.")
        keywords[term[:100]] = value
    if len(keywords) > 300:
        raise forms.ValidationError("A category can have at most 300 keywords.")
    return keywords


def format_keywords(keywords):
    lines = []
    for term, weight in (keywords or {}).items():
        lines.append(term if float(weight) == 1.0 else f"{term} | {weight:g}")
    return "\n".join(lines)


class CategoryForm(StyledFormMixin, forms.ModelForm):
    keywords_text = forms.CharField(
        label="Classification keywords",
        required=False,
        widget=forms.Textarea(attrs={"rows": 10}),
        help_text="One per line. Optionally add a weight: <code>invoice number | 3</code>. "
        "Matching is case-insensitive.",
    )

    class Meta:
        model = DocumentCategory
        fields = (
            "name",
            "description",
            "extraction_profile",
            "min_score",
            "is_active",
            "is_fallback",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["keywords_text"].initial = format_keywords(self.instance.keywords)
        self.order_fields(
            ["name", "description", "extraction_profile", "keywords_text", "min_score",
             "is_active", "is_fallback"]
        )

    def clean_keywords_text(self):
        return parse_keywords(self.cleaned_data.get("keywords_text", ""))

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.keywords = self.cleaned_data["keywords_text"]
        if commit:
            instance.save()
        return instance
