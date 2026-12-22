import os
import uuid

from django.conf import settings
from django.db import models
from django.urls import reverse

IMAGE_TYPES = {"png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp"}
PREVIEW_TYPES = {"pdf", "png", "jpg", "jpeg", "bmp", "webp"}


def document_upload_path(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    return f"documents/{instance.owner_id}/{instance.pk}{ext}"


class Collection(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="collections"
    )
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name"], name="uniq_collection_per_owner")
        ]

    def __str__(self):
        return self.name


class Document(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        QUEUED = "queued", "Queued"
        PROCESSING = "processing", "Processing"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        REQUIRES_REVIEW = "requires_review", "Requires review"

    class CategorySource(models.TextChoices):
        RULE = "rule", "Rule-based classifier"
        MANUAL = "manual", "Set manually"
        WORKFLOW = "workflow", "Workflow"
        AI = "ai", "AI classifier"

    ACTIVE_STATUSES = (Status.PENDING, Status.QUEUED, Status.PROCESSING)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="documents"
    )
    original_filename = models.CharField(max_length=255)
    title = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    file = models.FileField(upload_to=document_upload_path, max_length=255)
    file_type = models.CharField(max_length=10, db_index=True)
    mime_type = models.CharField(max_length=100, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    sha256 = models.CharField(max_length=64)

    category = models.ForeignKey(
        "classification.DocumentCategory",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="documents",
    )
    category_source = models.CharField(
        max_length=10, choices=CategorySource.choices, blank=True
    )
    category_score = models.FloatField(null=True, blank=True)
    collection = models.ForeignKey(
        Collection, null=True, blank=True, on_delete=models.SET_NULL, related_name="documents"
    )

    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    review_reason = models.TextField(blank=True)
    last_error = models.TextField(blank=True)
    extracted_text = models.TextField(blank=True)
    page_count = models.PositiveIntegerField(default=0)
    ocr_used = models.BooleanField(default=False)
    ocr_confidence = models.FloatField(null=True, blank=True)
    processing_duration = models.FloatField(null=True, blank=True)
    document_date = models.DateField(null=True, blank=True, db_index=True)

    uploaded_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-uploaded_at"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "sha256"], name="uniq_document_hash_per_owner")
        ]
        indexes = [
            models.Index(fields=["owner", "status"]),
            models.Index(fields=["owner", "-uploaded_at"]),
        ]

    def __str__(self):
        return self.title or self.original_filename

    def get_absolute_url(self):
        return reverse("documents:detail", args=[self.pk])

    @property
    def display_title(self):
        return self.title or self.original_filename

    @property
    def is_active(self):
        return self.status in self.ACTIVE_STATUSES

    @property
    def is_image(self):
        return self.file_type in IMAGE_TYPES

    @property
    def is_previewable(self):
        return self.file_type in PREVIEW_TYPES
