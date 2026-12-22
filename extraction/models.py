import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from classification.models import DocumentCategory

FIELD_TYPES = [
    ("text", "Text"),
    ("date", "Date"),
    ("amount", "Amount"),
    ("currency", "Currency code"),
    ("list", "List"),
]


class ExtractedData(models.Model):
    document = models.OneToOneField(
        "documents.Document", on_delete=models.CASCADE, related_name="extracted"
    )
    profile = models.CharField(max_length=30, choices=DocumentCategory.Profile.choices)
    data = models.JSONField(default=dict)
    # Values exactly as first extracted; never changed by user corrections.
    original_data = models.JSONField(default=dict)
    # {field: {status, method, confidence, confidence_basis, verified}}
    field_meta = models.JSONField(default=dict)
    method = models.CharField(max_length=20, default="rules")
    validation_errors = models.JSONField(default=list)
    llm_error = models.CharField(max_length=300, blank=True)
    is_confirmed = models.BooleanField(default=False)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="confirmed_extractions",
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "extracted data"

    def __str__(self):
        return f"{self.profile} data for {self.document_id}"


class FieldCorrection(models.Model):
    extracted = models.ForeignKey(ExtractedData, on_delete=models.CASCADE, related_name="corrections")
    field = models.CharField(max_length=60)
    old_value = models.JSONField(null=True, blank=True)
    new_value = models.JSONField(null=True, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="field_corrections",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


def validate_field_name(value):
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", value or ""):
        raise ValidationError("Use lowercase letters, digits and underscores (2-41 chars, starting with a letter).")


def validate_regex(value):
    try:
        re.compile(value)
    except re.error as exc:
        raise ValidationError(f"Invalid regular expression: {exc}")


class ExtractionRule(models.Model):
    """Administrator-defined pattern. Tried before the built-in patterns of the
    same field; unknown field names add new fields to the profile."""

    class Pick(models.TextChoices):
        FIRST = "first", "First match"
        LAST = "last", "Last match"

    profile = models.CharField(max_length=30, choices=DocumentCategory.Profile.choices)
    field_name = models.CharField(max_length=60, validators=[validate_field_name])
    label = models.CharField(max_length=80, blank=True)
    field_type = models.CharField(max_length=10, choices=FIELD_TYPES, default="text")
    pattern = models.TextField(
        validators=[validate_regex],
        help_text="Regular expression (case-insensitive, multiline). The first capture group is the value.",
    )
    pick = models.CharField(max_length=5, choices=Pick.choices, default=Pick.FIRST)
    is_required = models.BooleanField(default=False)
    order = models.PositiveIntegerField(default=100)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["profile", "order", "id"]

    def __str__(self):
        return f"{self.profile}.{self.field_name}"
