"""Domain operations on documents (used by views, workflows and tasks)."""
import hashlib
import logging

from django.db import transaction
from django.utils import timezone

from audit.models import AuditLog
from audit.services import log_action
from documents.models import Document
from notifications.models import Notification
from notifications.services import notify
from workflows.events import fire_on_commit

logger = logging.getLogger(__name__)


def change_category(document, category, *, source, user=None, request=None,
                    emit_events=True, reextract=True, score=None):
    """Set a document's category. Returns True if the category actually changed."""
    old = document.category
    old_id = document.category_id
    new_id = category.pk if category else None
    if old_id == new_id and document.category_source == source:
        return False

    document.category = category
    document.category_source = source if category else ""
    document.category_score = score
    document.save(update_fields=["category", "category_source", "category_score", "updated_at"])
    if old_id == new_id:
        return False

    log_action(
        AuditLog.Action.CLASSIFICATION_CHANGED,
        user=user, document=document, request=request,
        old=old.name if old else None, new=category.name if category else None, source=source,
    )
    if emit_events and category:
        fire_on_commit(
            "document_classified", document,
            f"manual:{new_id}:{timezone.now():%Y%m%d%H%M}",
        )
    old_profile = old.extraction_profile if old else None
    if reextract and category and document.extracted_text and not document.is_active:
        if old_profile != category.extraction_profile:
            from extraction.tasks import reextract_document

            transaction.on_commit(
                lambda: reextract_document.delay(
                    str(document.pk), getattr(user, "pk", None), emit_events
                )
            )
    return True


def flag_for_review(document, reason, *, notify_owner=True):
    """Mark a finished document as requiring review. Returns True if changed."""
    document.refresh_from_db(fields=["status", "review_reason"])
    if document.is_active:
        return False
    if document.status == Document.Status.REQUIRES_REVIEW and reason in document.review_reason:
        return False
    parts = [p for p in [document.review_reason, reason] if p and p not in (document.review_reason or "")]
    document.review_reason = "; ".join(parts) if document.review_reason else reason
    document.status = Document.Status.REQUIRES_REVIEW
    document.save(update_fields=["status", "review_reason", "updated_at"])
    if notify_owner:
        notify(
            document.owner, Notification.Type.REVIEW,
            f"Review needed: {document.display_title}", reason, document=document,
        )
    return True


def delete_document(document, *, user=None, request=None):
    name = document.original_filename
    pk = document.pk
    storage_file = document.file
    log_action(
        AuditLog.Action.DOCUMENT_DELETED, user=user, document=document, request=request,
        size=document.size, file_type=document.file_type,
    )
    with transaction.atomic():
        document.delete()
    try:
        storage_file.delete(save=False)
    except Exception:  # noqa: BLE001
        logger.exception("Could not remove stored file for deleted document %s", pk)
    return name


def sha256_of(uploaded):
    digest = hashlib.sha256()
    uploaded.seek(0)
    for chunk in uploaded.chunks():
        digest.update(chunk)
    uploaded.seek(0)
    return digest.hexdigest()
