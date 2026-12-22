from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.text import slugify


class DocumentCategory(models.Model):
    class Profile(models.TextChoices):
        INVOICE = "invoice", "Invoice"
        RECEIPT = "receipt", "Receipt"
        CONTRACT = "contract", "Contract"
        ACADEMIC = "academic", "Academic document"
        FINANCIAL = "financial_statement", "Financial statement"
        LETTER = "letter", "Business letter"
        IDENTIFICATION = "identification", "Identification document"
        GENERIC = "generic", "Generic (minimal fields)"

    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=110, unique=True, blank=True)
    description = models.CharField(max_length=255, blank=True)
    # {"term": weight}. Matching is case-insensitive on whole words/phrases.
    keywords = models.JSONField(default=dict, blank=True)
    min_score = models.FloatField(
        default=4.0,
        validators=[MinValueValidator(0.5)],
        help_text="Minimum keyword score required to assign this category.",
    )
    extraction_profile = models.CharField(
        max_length=30, choices=Profile.choices, default=Profile.GENERIC
    )
    is_active = models.BooleanField(default=True)
    is_fallback = models.BooleanField(
        default=False, help_text="Assigned when no other category scores high enough."
    )
    is_system = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "document categories"

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.is_fallback:
            clash = DocumentCategory.objects.filter(is_fallback=True).exclude(pk=self.pk)
            if clash.exists():
                raise ValidationError("Only one category can be the fallback category.")

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name) or "category"
            slug, n = base, 2
            while DocumentCategory.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{n}"
                n += 1
            self.slug = slug
        super().save(*args, **kwargs)
