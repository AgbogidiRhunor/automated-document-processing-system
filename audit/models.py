from django.conf import settings
from django.db import models


class ImmutableAuditError(RuntimeError):
    pass


class AuditQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ImmutableAuditError("Audit records cannot be modified.")

    def delete(self):
        raise ImmutableAuditError("Audit records cannot be deleted.")


class AuditLog(models.Model):
    class Action(models.TextChoices):
        USER_REGISTERED = "user_registered", "User registered"
        LOGIN = "login", "Login"
        LOGOUT = "logout", "Logout"
        LOGIN_FAILED = "login_failed", "Login failed"
        PASSWORD_CHANGED = "password_changed", "Password changed"
        PROFILE_UPDATED = "profile_updated", "Profile updated"
        USER_UPDATED_BY_ADMIN = "user_updated_by_admin", "User updated by admin"
        DOCUMENT_UPLOADED = "document_uploaded", "Document uploaded"
        DOCUMENT_PROCESSED = "document_processed", "Document processed"
        CLASSIFICATION_CHANGED = "classification_changed", "Classification changed"
        EXTRACTION_EDITED = "extraction_edited", "Extracted information edited"
        DOCUMENT_DOWNLOADED = "document_downloaded", "Document downloaded"
        PROCESSING_RETRIED = "processing_retried", "Processing retried"
        DOCUMENT_DELETED = "document_deleted", "Document deleted"
        DOCUMENT_UPDATED = "document_updated", "Document details updated"
        CATEGORY_MANAGED = "category_managed", "Category managed"
        RULE_MANAGED = "rule_managed", "Extraction rule managed"
        WORKFLOW_CHANGED = "workflow_changed", "Workflow changed"
        WORKFLOW_EXECUTED = "workflow_executed", "Workflow executed"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
    )
    # Snapshot so attribution survives user deletion.
    username_snapshot = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=40, choices=Action.choices)
    # Plain UUID + name snapshot (not a FK): records must outlive documents.
    document_id = models.UUIDField(null=True, blank=True, db_index=True)
    document_name = models.CharField(max_length=255, blank=True)
    details = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = AuditQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["action", "-created_at"])]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action} {self.username_snapshot}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableAuditError("Audit records cannot be modified.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableAuditError("Audit records cannot be deleted.")
