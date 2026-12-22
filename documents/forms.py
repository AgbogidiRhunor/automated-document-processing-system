from django import forms

from classification.models import DocumentCategory
from core.forms import StyledFormMixin

from .models import Collection, Document


class UploadOptionsForm(StyledFormMixin, forms.Form):
    category = forms.ModelChoiceField(
        queryset=DocumentCategory.objects.filter(is_active=True),
        required=False,
        empty_label="Detect automatically",
        help_text="Leave on automatic to let the classifier decide.",
    )
    collection = forms.ModelChoiceField(
        queryset=Collection.objects.none(), required=False, empty_label="No collection"
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["collection"].queryset = Collection.objects.filter(owner=user)


class DocumentMetadataForm(StyledFormMixin, forms.ModelForm):
    category = forms.ModelChoiceField(
        queryset=DocumentCategory.objects.filter(is_active=True),
        required=False,
        empty_label="— Uncategorized —",
    )

    class Meta:
        model = Document
        fields = ("title", "description", "category", "collection")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["collection"].queryset = Collection.objects.filter(owner=self.instance.owner)
        self.fields["collection"].empty_label = "No collection"
        self.fields["description"].widget.attrs["rows"] = 3
        self.fields["title"].help_text = "Optional display name. The original filename is kept."


class CollectionForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Collection
        fields = ("name",)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if Collection.objects.filter(owner=self.user, name__iexact=name).exists():
            raise forms.ValidationError("You already have a collection with this name.")
        return name
