from django.conf import settings
from django.db import models


class Workflow(models.Model):
    class Trigger(models.TextChoices):
        DOCUMENT_UPLOADED = "document_uploaded", "Document uploaded"
        DOCUMENT_CLASSIFIED = "document_classified", "Document classified"
        PROCESSING_COMPLETED = "processing_completed", "Document processing completed"
        PROCESSING_FAILED = "processing_failed", "Document processing failed"
        EXTRACTION_UPDATED = "extraction_updated", "Extracted information updated"
        SCHEDULED = "scheduled", "Scheduled date or time"

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="workflows"
    )
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=False)
    is_global = models.BooleanField(
        default=False, help_text="Administrators only: applies to every user's documents."
    )
    trigger_type = models.CharField(max_length=30, choices=Trigger.choices)
    # scheduled: {"mode": "once", "run_at": iso} | {"mode": "interval", "interval_minutes": n}
    trigger_config = models.JSONField(default=dict, blank=True)
    # [{"type": "category_equals", "config": {...}}, ...] (all must match)
    conditions = models.JSONField(default=list, blank=True)
    next_run_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["is_active", "trigger_type"])]

    def __str__(self):
        return self.name


class WorkflowAction(models.Model):
    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="actions")
    order = models.PositiveIntegerField(default=0)
    action_type = models.CharField(max_length=40)
    config = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["workflow", "order"], name="uniq_action_order_per_workflow")
        ]


class WorkflowExecution(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RUNNING = "running", "Running"
        SUCCESS = "success", "Succeeded"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Skipped (conditions not met)"

    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="executions")
    document = models.ForeignKey(
        "documents.Document", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="workflow_executions",
    )
    document_name = models.CharField(max_length=255, blank=True)
    trigger_event = models.CharField(max_length=30)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    is_test = models.BooleanField(default=False)
    idempotency_key = models.CharField(max_length=200, unique=True, null=True, blank=True)
    condition_results = models.JSONField(default=list, blank=True)
    steps = models.JSONField(default=list, blank=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["workflow", "-created_at"])]

    @property
    def duration(self):
        if self.started_at and self.finished_at:
            return (self.finished_at - self.started_at).total_seconds()
        return None


class ScheduledFollowUp(models.Model):
    """A delayed action created by the 'schedule follow-up' workflow action."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="followups")
    document = models.ForeignKey(
        "documents.Document", on_delete=models.CASCADE, related_name="followups"
    )
    source_execution = models.ForeignKey(
        WorkflowExecution, null=True, blank=True, on_delete=models.SET_NULL, related_name="followups"
    )
    action_type = models.CharField(max_length=40)
    config = models.JSONField(default=dict, blank=True)
    run_at = models.DateTimeField(db_index=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    result = models.TextField(blank=True)
    executed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["run_at"]
