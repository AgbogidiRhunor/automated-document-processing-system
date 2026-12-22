"""Single entry point for turning an uploaded file into a Document + job."""
import logging
import uuid
from dataclasses import dataclass

from django.db import IntegrityError, transaction

from audit.models import AuditLog
from audit.services import log_action
from documents.models import Document
from notifications.models import Notification
from notifications.services import notify
from processing.services.jobs import create_job, enqueue_job

from .documents import sha256_of
from .validation import UploadValidationError, validate_upload

logger = logging.getLogger(__name__)


@dataclass
class UploadOutcome:
    filename: str
    document: Document | None = None
    duplicate_of: Document | None = None
    error: str = ""

    @property
    def ok(self):
        return self.document is not None


def handle_upload(user, uploaded, *, category=None, collection=None, request=None):
    filename = getattr(uploaded, "name", "file")
    try:
        info = validate_upload(uploaded)
    except UploadValidationError as exc:
        return UploadOutcome(filename=filename, error=str(exc))
    filename = info["filename"]

    digest = sha256_of(uploaded)
    existing = Document.objects.filter(owner=user, sha256=digest).first()
    if existing:
        return UploadOutcome(filename=filename, duplicate_of=existing)

    doc_id = uuid.uuid4()
    document = Document(
        id=doc_id,
        owner=user,
        original_filename=filename,
        file_type=info["ext"],
        mime_type=info["mime"],
        size=info["size"],
        sha256=digest,
        page_count=info["pages"],
        collection=collection,
    )
    if category is not None:
        document.category = category
        document.category_source = Document.CategorySource.MANUAL
    document.file.save(f"{doc_id}.{info['ext']}", uploaded, save=False)

    try:
        with transaction.atomic():
            document.save()
            job = create_job(document, user=user)
            log_action(
                AuditLog.Action.DOCUMENT_UPLOADED, user=user, document=document, request=request,
                size=info["size"], file_type=info["ext"],
            )
            notify(
                user, Notification.Type.UPLOAD, "Upload successful",
                f"“{filename}” was uploaded and queued for processing.", document=document,
            )
            transaction.on_commit(lambda: enqueue_job(job.pk))
    except IntegrityError:
        _discard_file(document)
        existing = Document.objects.filter(owner=user, sha256=digest).first()
        if existing:
            return UploadOutcome(filename=filename, duplicate_of=existing)
        logger.exception("Upload failed for %s", filename)
        return UploadOutcome(filename=filename, error="The file could not be saved.")
    except Exception:  # noqa: BLE001
        _discard_file(document)
        logger.exception("Upload failed for %s", filename)
        return UploadOutcome(filename=filename, error="The file could not be saved.")
    return UploadOutcome(filename=filename, document=document)


def _discard_file(document):
    try:
        if document.file and document.file.name:
            document.file.delete(save=False)
    except Exception:  # noqa: BLE001
        logger.exception("Could not clean up stored file %s", document.file.name)
