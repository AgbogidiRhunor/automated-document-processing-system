"""Notification entry point. Channels (in-app, email) are fanned out from `notify`."""
import logging

from django.db import IntegrityError, transaction
from django.urls import reverse

from .models import Notification

logger = logging.getLogger(__name__)


def notify(recipient, ntype, title, message="", *, document=None, link="", dedupe_key=""):
    """Create an in-app notification (and queue email if the user opted in).

    With `dedupe_key`, a recipient never receives the same key twice.
    Returns the notification, or None if it was a duplicate / could not be stored.
    """
    if recipient is None or not recipient.is_active:
        return None
    if not link and document is not None:
        link = reverse("documents:detail", args=[document.pk])
    try:
        with transaction.atomic():
            notification = Notification.objects.create(
                recipient=recipient,
                type=ntype,
                title=title[:200],
                message=message,
                link=link,
                document=document,
                dedupe_key=dedupe_key,
            )
    except IntegrityError:
        return None  # duplicate dedupe_key
    except Exception:  # noqa: BLE001
        logger.exception("Could not create notification")
        return None
    _dispatch_extra_channels(notification)
    return notification


def _dispatch_extra_channels(notification):
    """Hook for additional channels. Email is sent only if enabled server-side
    and opted in by the user."""
    from django.conf import settings

    user = notification.recipient
    if settings.NOTIFICATION_EMAIL_ENABLED and user.email_notifications and user.email:
        from .tasks import send_notification_email

        transaction.on_commit(lambda: send_notification_email.delay(notification.pk))


def unread_count(user):
    if not getattr(user, "is_authenticated", False):
        return 0
    return Notification.objects.filter(recipient=user, is_read=False).count()
