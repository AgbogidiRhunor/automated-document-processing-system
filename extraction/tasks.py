import logging

from celery import shared_task

from documents.models import Document

logger = logging.getLogger(__name__)


@shared_task
def reextract_document(document_id, user_id=None, emit_events=True):
    from accounts.models import User
    from extraction.services.review import reextract

    document = Document.objects.select_related("category", "owner").filter(pk=document_id).first()
    if document is None or not document.extracted_text or document.is_active:
        return None
    user = User.objects.filter(pk=user_id).first() if user_id else None
    try:
        return reextract(document, user=user, emit_events=emit_events)
    except Exception:  # noqa: BLE001
        logger.exception("Re-extraction failed for %s", document_id)
        return None
