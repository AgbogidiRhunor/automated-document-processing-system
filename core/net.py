import ipaddress

from django.conf import settings


def get_client_ip(request):
    """Best-effort client IP.

    With TRUSTED_PROXY_COUNT=n, the n-th entry from the right of X-Forwarded-For
    is used (entries further left are client-supplied and spoofable).
    """
    if request is None:
        return None
    candidate = request.META.get("REMOTE_ADDR")
    count = getattr(settings, "TRUSTED_PROXY_COUNT", 0)
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if count and forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if parts:
            candidate = parts[-count] if len(parts) >= count else parts[0]
    try:
        return str(ipaddress.ip_address(candidate))
    except (ValueError, TypeError):
        return None
