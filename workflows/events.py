"""Event hooks other apps call to trigger workflows. Never raises."""
import logging

from django.db import transaction

logger = logging.getLogger(__name__)


def fire(event, document, suffix):
    try:
        from workflows.engine.runner import dispatch_event

        return dispatch_event(event, document, suffix)
    except Exception:  # noqa: BLE001
        logger.exception("Could not dispatch workflow event %s for %s", event, document.pk)
        return 0


def fire_on_commit(event, document, suffix):
    transaction.on_commit(lambda: fire(event, document, suffix))
