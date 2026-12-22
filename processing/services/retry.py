from django.db import transaction

from audit.models import AuditLog
from audit.services import log_action

from .jobs import create_job, enqueue_job


def retry_document(document, user, request=None, *, reason="manual"):
    """Queue a fresh processing attempt. Raises ActiveJobExists if one is running."""
    with transaction.atomic():
        job = create_job(document, user=user)
        log_action(
            AuditLog.Action.PROCESSING_RETRIED, user=user, document=document, request=request,
            attempt=job.attempt, reason=reason,
        )
        transaction.on_commit(lambda: enqueue_job(job.pk))
    return job
