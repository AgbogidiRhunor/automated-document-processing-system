import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db import OperationalError
from django.utils import timezone

from processing.models import ProcessingJob
from processing.services.jobs import mark_failed
from processing.services.pipeline import run_pipeline

logger = logging.getLogger(__name__)


@shared_task(bind=True, autoretry_for=(OperationalError, ConnectionError), retry_backoff=10,
             retry_kwargs={"max_retries": 2})
def process_document(self, job_id):
    """Idempotent: run_pipeline() claims the job under a row lock and ignores
    jobs that are already running or finished."""
    run_pipeline(job_id)


@shared_task
def cleanup_stale_jobs():
    """Fail jobs that never finished (lost worker, broker outage) so users can retry."""
    cutoff = timezone.now() - timedelta(minutes=settings.STALE_JOB_MINUTES)
    stale = ProcessingJob.objects.filter(status__in=ProcessingJob.ACTIVE).filter(
        created_at__lt=cutoff
    )
    count = 0
    for job in stale:
        started = job.started_at or job.created_at
        if started < cutoff:
            mark_failed(job.pk, "Processing did not finish in time (the worker may have stopped). "
                                "You can retry this document.")
            count += 1
    return count
