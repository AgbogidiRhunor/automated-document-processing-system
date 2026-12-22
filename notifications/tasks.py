import logging
from datetime import date

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse

from .models import Notification
from .services import notify

logger = logging.getLogger(__name__)

EXPIRY_THRESHOLDS = (30, 14, 7, 1)


@shared_task
def send_notification_email(notification_id):
    notification = Notification.objects.select_related("recipient").filter(pk=notification_id).first()
    if not notification:
        return
    user = notification.recipient
    if not (settings.NOTIFICATION_EMAIL_ENABLED and user.email_notifications and user.email):
        return
    try:
        send_mail(
            subject=f"[ADPS] {notification.title}",
            message=notification.message or notification.title,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception:  # noqa: BLE001
        logger.exception("Could not send notification email %s", notification_id)


def expiry_bucket(days_left, warning_days):
    """Smallest threshold (<= warning window) that `days_left` has crossed."""
    if days_left < 0:
        return "expired"
    thresholds = sorted({t for t in EXPIRY_THRESHOLDS if t <= warning_days} | {warning_days})
    for threshold in thresholds:
        if days_left <= threshold:
            return str(threshold)
    return None


@shared_task
def check_contract_expirations():
    """Daily: notify owners about contracts nearing (or past) their expiration date.

    Each document/threshold pair notifies once (dedupe_key), so reruns are safe.
    """
    from extraction.models import ExtractedData

    today = date.today()
    sent = 0
    qs = ExtractedData.objects.filter(profile="contract").select_related("document", "document__owner")
    for extracted in qs.iterator():
        raw = (extracted.data or {}).get("expiration_date")
        if not raw:
            continue
        try:
            expires = date.fromisoformat(raw)
        except ValueError:
            continue
        days_left = (expires - today).days
        bucket = expiry_bucket(days_left, settings.CONTRACT_EXPIRY_WARNING_DAYS)
        if bucket is None:
            continue
        document = extracted.document
        if days_left < 0:
            title = f"Contract expired: {document.display_title}"
            message = f"This contract expired on {expires:%d %b %Y}."
        else:
            title = f"Contract expires in {days_left} day{'s' if days_left != 1 else ''}"
            message = f"“{document.display_title}” expires on {expires:%d %b %Y}."
        created = notify(
            document.owner,
            Notification.Type.CONTRACT_EXPIRY,
            title,
            message,
            document=document,
            dedupe_key=f"contract-expiry:{document.pk}:{expires.isoformat()}:{bucket}",
        )
        sent += 1 if created else 0
    return sent
