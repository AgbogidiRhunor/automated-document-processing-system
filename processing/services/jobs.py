"""Creating and queueing processing jobs."""
import logging

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from documents.models import Document
from processing.models import ProcessingJob

logger = logging.getLogger(__name__)


class ActiveJobExists(Exception):
    pass


@transaction.atomic
def create_job(document, *, user=None):
    """Create a PENDING job for the document (one active job per document)."""
    if ProcessingJob.objects.filter(document=document, status__in=ProcessingJob.ACTIVE).exists():
        raise ActiveJobExists("This document is already being processed.")
    last = ProcessingJob.objects.filter(document=document).aggregate(m=Max("attempt"))["m"] or 0
    try:
        with transaction.atomic():
            job = ProcessingJob.objects.create(
                document=document, attempt=last + 1, triggered_by=user
            )
    except IntegrityError:
        raise ActiveJobExists("This document is already being processed.")
    Document.objects.filter(pk=document.pk).update(
        status=Document.Status.PENDING, last_error="", review_reason=""
    )
    return job


def choose_queue(document):
    """OCR-heavy inputs go to the `ocr` queue so they cannot starve quick jobs."""
    if document.is_image:
        return "ocr"
    if document.file_type == "pdf" and document.size > settings.OCR_QUEUE_PDF_SIZE_MB * 1024 * 1024:
        return "ocr"
    return "default"


def enqueue_job(job_id):
    """Send the job to Celery. Safe to call more than once."""
    from processing.tasks import process_document

    job = ProcessingJob.objects.select_related("document").filter(pk=job_id).first()
    if job is None or job.status != ProcessingJob.Status.PENDING:
        return
    try:
        result = process_document.apply_async(args=[job.pk], queue=choose_queue(job.document))
    except Exception:  # noqa: BLE001
        logger.exception("Could not queue job %s", job.pk)
        mark_failed(job.pk, "The job could not be queued. Please retry in a moment.")
        return
    task_id = getattr(result, "id", "") or ""
    updated = ProcessingJob.objects.filter(pk=job.pk, status=ProcessingJob.Status.PENDING).update(
        status=ProcessingJob.Status.QUEUED, celery_task_id=task_id
    )
    if updated:
        Document.objects.filter(pk=job.document_id, status=Document.Status.PENDING).update(
            status=Document.Status.QUEUED
        )


def mark_failed(job_id, message):
    """Fail a job that has not (successfully) finished. Used outside the pipeline."""
    from notifications.models import Notification
    from notifications.services import notify

    job = ProcessingJob.objects.select_related("document", "document__owner").filter(pk=job_id).first()
    if job is None or not job.is_active:
        return
    now = timezone.now()
    job.status = ProcessingJob.Status.FAILED
    job.error = message
    job.finished_at = now
    job.save(update_fields=["status", "error", "finished_at"])
    Document.objects.filter(pk=job.document_id).update(
        status=Document.Status.FAILED, last_error=message
    )
    notify(
        job.document.owner,
        Notification.Type.PROCESSING_FAILED,
        f"Processing failed: {job.document.display_title}",
        message,
        document=job.document,
    )
