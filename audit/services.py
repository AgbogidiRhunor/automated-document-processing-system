import logging

from core.net import get_client_ip

from .models import AuditLog

logger = logging.getLogger(__name__)


def log_action(action, *, user=None, document=None, request=None, **details):
    """Append an audit record.

    `document` may be any object with `pk` and `original_filename`.
    Extra keyword arguments are stored in `details` (must be JSON-serializable).
    Never raises: auditing problems must not break the operation being audited.
    """
    if user is None and request is not None:
        request_user = getattr(request, "user", None)
        if request_user is not None and request_user.is_authenticated:
            user = request_user
    try:
        return AuditLog.objects.create(
            user=user,
            username_snapshot=getattr(user, "username", "") or "",
            action=action,
            document_id=getattr(document, "pk", None),
            document_name=(getattr(document, "original_filename", "") or "")[:255],
            details=details,
            ip_address=get_client_ip(request),
        )
    except Exception:  # noqa: BLE001
        logger.exception("Failed to write audit log entry %s", action)
        return None
