from django.conf import settings
from django.db import models
from django.db.models import Q


class ProcessingJob(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        QUEUED = "queued", "Queued"
        PROCESSING = "processing", "Processing"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
        REQUIRES_REVIEW = "requires_review", "Requires review"

    ACTIVE = (Status.PENDING, Status.QUEUED, Status.PROCESSING)

    document = models.ForeignKey(
        "documents.Document", on_delete=models.CASCADE, related_name="jobs"
    )
    attempt = models.PositiveIntegerField(default=1)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    stage = models.CharField(max_length=40, blank=True)
    celery_task_id = models.CharField(max_length=64, blank=True)
    triggered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="triggered_jobs",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True, db_index=True)
    duration = models.FloatField(null=True, blank=True)
    ocr_used = models.BooleanField(default=False)
    ocr_pages = models.PositiveIntegerField(default=0)
    ocr_duration = models.FloatField(null=True, blank=True)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["document"],
                condition=Q(status__in=["pending", "queued", "processing"]),
                name="one_active_job_per_document",
            ),
            models.UniqueConstraint(
                fields=["document", "attempt"], name="uniq_job_attempt_per_document"
            ),
        ]
        indexes = [models.Index(fields=["status", "-created_at"])]

    def __str__(self):
        return f"Job #{self.pk} ({self.document_id}, attempt {self.attempt})"

    @property
    def is_active(self):
        return self.status in self.ACTIVE


class ProcessingLog(models.Model):
    class Level(models.TextChoices):
        INFO = "info", "Info"
        WARNING = "warning", "Warning"
        ERROR = "error", "Error"

    job = models.ForeignKey(ProcessingJob, on_delete=models.CASCADE, related_name="logs")
    level = models.CharField(max_length=10, choices=Level.choices, default=Level.INFO)
    stage = models.CharField(max_length=40, blank=True)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


class DocumentPage(models.Model):
    class Method(models.TextChoices):
        EMBEDDED = "embedded", "Embedded text"
        OCR = "ocr", "OCR"
        NONE = "none", "No text"

    document = models.ForeignKey(
        "documents.Document", on_delete=models.CASCADE, related_name="pages"
    )
    page_number = models.PositiveIntegerField()
    text = models.TextField(blank=True)
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.EMBEDDED)
    ocr_confidence = models.FloatField(null=True, blank=True)
    ocr_duration = models.FloatField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["page_number"]
        constraints = [
            models.UniqueConstraint(fields=["document", "page_number"], name="uniq_page_per_document")
        ]


class ProcessingReport(models.Model):
    document = models.ForeignKey(
        "documents.Document", on_delete=models.CASCADE, related_name="reports"
    )
    source = models.CharField(max_length=150, blank=True)
    content = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
