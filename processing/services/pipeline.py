"""The document processing pipeline (runs inside Celery).

  claim job -> extract text (embedded / OCR per page) -> clean -> classify ->
  extract structured fields -> validate -> persist -> notify -> workflows

Idempotent: a job can only be claimed once (row lock + status check), and every
stage overwrites rather than appends, so a retry or redelivery is safe.
"""
import logging
import time
import traceback
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from audit.models import AuditLog
from audit.services import log_action
from classification.services.classifier import get_classifier
from documents.models import Document
from documents.services.storage import local_copy
from extraction.services.engine import extract_structured
from extraction.services.review import apply_status, review_reasons, save_payload
from notifications.models import Notification
from notifications.services import notify
from processing.models import DocumentPage, ProcessingJob, ProcessingLog
from workflows.events import fire_on_commit

from .text_cleaning import clean_text
from .text_extraction import ProcessingError, extract_pages

logger = logging.getLogger(__name__)


class _JobLog:
    def __init__(self, job):
        self.job = job

    def _write(self, level, stage, message):
        ProcessingLog.objects.create(job=self.job, level=level, stage=stage, message=str(message)[:4000])

    def info(self, stage, message):
        self._write("info", stage, message)

    def warning(self, stage, message):
        self._write("warning", stage, message)

    def error(self, stage, message):
        self._write("error", stage, message)


def _set_stage(job, stage):
    job.stage = stage
    ProcessingJob.objects.filter(pk=job.pk).update(stage=stage)


@transaction.atomic
def _claim(job_id):
    job = (ProcessingJob.objects.select_for_update(of=("self",))
           .select_related("document", "document__owner").filter(pk=job_id).first())
    if job is None:
        return None
    stale_cutoff = timezone.now() - timedelta(minutes=settings.STALE_JOB_MINUTES)
    reclaimable = job.status == ProcessingJob.Status.PROCESSING and job.started_at and job.started_at < stale_cutoff
    if job.status not in (ProcessingJob.Status.PENDING, ProcessingJob.Status.QUEUED) and not reclaimable:
        return None
    job.status = ProcessingJob.Status.PROCESSING
    job.started_at = timezone.now()
    job.stage = "starting"
    job.error = ""
    job.save(update_fields=["status", "started_at", "stage", "error"])
    Document.objects.filter(pk=job.document_id).update(
        status=Document.Status.PROCESSING, last_error="", review_reason=""
    )
    job.document.status = Document.Status.PROCESSING
    return job


def run_pipeline(job_id):
    job = _claim(job_id)
    if job is None:
        return
    log = _JobLog(job)
    started = time.monotonic()
    try:
        notify(job.document.owner, Notification.Type.PROCESSING_STARTED,
               f"Processing started: {job.document.display_title}", document=job.document)
        log.info("starting", f"Attempt {job.attempt} started.")
        _execute(job, log, started)
    except ProcessingError as exc:
        _fail(job, str(exc), log, started)
    except Exception:  # noqa: BLE001
        logger.exception("Pipeline crashed for job %s", job.pk)
        try:
            log.error("crash", traceback.format_exc()[-3000:])
        except Exception:  # noqa: BLE001
            pass
        _fail(job, f"Unexpected processing error (job #{job.pk}). Please retry or contact an administrator.",
              log, started)


def _execute(job, log, started):
    document = job.document
    deadline = time.monotonic() + settings.PROCESSING_TIME_BUDGET

    # 1. text (embedded text and/or OCR, per page)
    _set_stage(job, "extract_text")
    with local_copy(document) as path:
        pages, ocr_stats = extract_pages(document, path, deadline)
    text = clean_text("\n\n".join(p.text for p in pages if p.text))[: settings.MAX_STORED_TEXT_CHARS]
    if not text:
        detail = next((p.error for p in pages if p.error), "")
        raise ProcessingError("No text could be extracted from this document." + (f" {detail}" if detail else ""))
    log.info("extract_text", f"{len(pages)} page(s); OCR used on {ocr_stats.pages}; "
             f"{ocr_stats.problem_pages} problem page(s).")
    for page in pages:
        if page.error:
            log.warning("extract_text", f"Page {page.number}: {page.error}")

    with transaction.atomic():
        DocumentPage.objects.filter(document=document).delete()
        DocumentPage.objects.bulk_create([
            DocumentPage(document=document, page_number=p.number, text=p.text, method=p.method,
                         ocr_confidence=p.ocr_confidence, ocr_duration=p.ocr_duration, error=p.error[:300])
            for p in pages
        ])
        Document.objects.filter(pk=document.pk).update(
            extracted_text=text, page_count=len(pages), ocr_used=ocr_stats.used,
            ocr_confidence=ocr_stats.mean_confidence,
        )
    document.extracted_text, document.ocr_confidence = text, ocr_stats.mean_confidence

    # 2. classify (a manually chosen category is respected)
    _set_stage(job, "classify")
    previous_category_id = document.category_id
    category_changed = False
    if document.category_source != Document.CategorySource.MANUAL:
        result = get_classifier().classify(text, document.original_filename)
        new_id = result.category.pk if result.category else None
        category_changed = new_id != previous_category_id
        source = result.method if result.method in Document.CategorySource.values else "rule"
        document.category, document.category_source = result.category, source if result.category else ""
        document.category_score = result.score
        Document.objects.filter(pk=document.pk).update(
            category=result.category, category_source=document.category_source,
            category_score=result.score,
        )
        if category_changed and previous_category_id is not None:
            log_action(AuditLog.Action.CLASSIFICATION_CHANGED, document=document,
                       old=previous_category_id, new=new_id, source=source)
        log.info("classify", f"Category: {result.category.name if result.category else 'none'} "
                 f"(score {result.score}, {result.method}).")
    category = document.category

    # 3. structured extraction + validation
    _set_stage(job, "extract_fields")
    profile_key = category.extraction_profile if category else "generic"
    payload = extract_structured(text, profile_key)
    if payload.llm_error:
        log.warning("extract_fields", f"AI extraction unavailable: {payload.llm_error}")
    extracted = save_payload(document, payload)
    reasons = review_reasons(extracted, ocr_confidence=ocr_stats.mean_confidence,
                             problem_pages=ocr_stats.problem_pages)
    log.info("extract_fields", f"Profile {profile_key}; method {payload.method}; "
             f"{len(reasons)} review reason(s).")

    # 4. persist final state
    _set_stage(job, "finalize")
    duration = time.monotonic() - started
    final_status = (ProcessingJob.Status.REQUIRES_REVIEW if reasons else ProcessingJob.Status.COMPLETED)
    with transaction.atomic():
        apply_status(document, reasons, force=True)
        document.processing_duration = duration
        Document.objects.filter(pk=document.pk).update(processing_duration=duration)
        ProcessingJob.objects.filter(pk=job.pk).update(
            status=final_status, finished_at=timezone.now(), duration=duration, stage="done",
            ocr_used=ocr_stats.used, ocr_pages=ocr_stats.pages,
            ocr_duration=ocr_stats.duration if ocr_stats.used else None,
        )
        log_action(AuditLog.Action.DOCUMENT_PROCESSED, document=document, outcome=final_status,
                   attempt=job.attempt, duration=round(duration, 2), ocr_pages=ocr_stats.pages)
        if reasons:
            notify(document.owner, Notification.Type.REVIEW,
                   f"Review needed: {document.display_title}", "; ".join(reasons), document=document,
                   link=_results_link(document))
        else:
            notify(document.owner, Notification.Type.PROCESSING_COMPLETED,
                   f"Processing completed: {document.display_title}",
                   f"Category: {category.name if category else 'Uncategorized'}.", document=document,
                   link=_results_link(document))
        _fire_events(document, job, category_changed)
    log.info("done", f"Finished as {final_status} in {duration:.1f}s.")


def _results_link(document):
    from django.urls import reverse

    return reverse("review:results", args=[document.pk])


def _fire_events(document, job, category_changed):
    suffix = f"job{job.pk}"
    if job.attempt == 1:
        fire_on_commit("document_uploaded", document, "first-run")
    if category_changed and document.category_id:
        fire_on_commit("document_classified", document, suffix)
    fire_on_commit("processing_completed", document, suffix)


def _fail(job, message, log, started):
    duration = time.monotonic() - started
    with transaction.atomic():
        ProcessingJob.objects.filter(pk=job.pk).update(
            status=ProcessingJob.Status.FAILED, finished_at=timezone.now(), duration=duration,
            error=message[:2000], stage="failed",
        )
        document = job.document
        Document.objects.filter(pk=document.pk).update(
            status=Document.Status.FAILED, last_error=message[:2000], processing_duration=duration,
        )
        document.status, document.last_error = Document.Status.FAILED, message
        try:
            log.error("failed", message)
        except Exception:  # noqa: BLE001
            pass
        log_action(AuditLog.Action.DOCUMENT_PROCESSED, document=document, outcome="failed",
                   attempt=job.attempt, error=message[:300])
        notify(document.owner, Notification.Type.PROCESSING_FAILED,
               f"Processing failed: {document.display_title}", message, document=document)
        if job.attempt == 1:
            fire_on_commit("document_uploaded", document, "first-run")
        fire_on_commit("processing_failed", document, f"job{job.pk}")
