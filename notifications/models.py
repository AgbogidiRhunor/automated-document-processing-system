from django.conf import settings
from django.db import models
from django.db.models import Q


class Notification(models.Model):
    class Type(models.TextChoices):
        UPLOAD = "upload", "Upload"
        PROCESSING_STARTED = "processing_started", "Processing started"
        PROCESSING_COMPLETED = "processing_completed", "Processing completed"
        PROCESSING_FAILED = "processing_failed", "Processing failed"
        REVIEW = "review", "Review required"
        CONTRACT_EXPIRY = "contract_expiry", "Contract expiry"
        WORKFLOW = "workflow", "Workflow"

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    type = models.CharField(max_length=30, choices=Type.choices)
    title = models.CharField(max_length=200)
    message = models.TextField(blank=True)
    link = models.CharField(max_length=300, blank=True)
    document = models.ForeignKey(
        "documents.Document", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="notifications",
    )
    dedupe_key = models.CharField(max_length=200, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["recipient", "is_read", "-created_at"])]
        constraints = [
            models.UniqueConstraint(
                fields=["recipient", "dedupe_key"],
                condition=~Q(dedupe_key=""),
                name="uniq_notification_dedupe",
            )
        ]

    def __str__(self):
        return f"{self.recipient_id}: {self.title}"
