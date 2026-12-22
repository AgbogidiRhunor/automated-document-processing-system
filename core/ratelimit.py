from django.core.cache import cache
from django.shortcuts import render

from .net import get_client_ip


def is_rate_limited(scope, request, limit, window, identity=None):
    """Count this attempt; return True if the caller is over the limit.

    `identity` defaults to the client IP; pass e.g. the user id for per-user limits.
    """
    who = identity or get_client_ip(request) or "unknown"
    key = f"rl:{scope}:{who}"
    cache.add(key, 0, timeout=window)
    try:
        count = cache.incr(key)
    except ValueError:  # key expired between add and incr
        cache.set(key, 1, timeout=window)
        count = 1
    return count > limit


class RateLimitMixin:
    """Limits POST requests per client IP. Configure on the view class."""

    rate_scope = "default"
    rate_limit = 10
    rate_window = 300  # seconds

    def dispatch(self, request, *args, **kwargs):
        if request.method == "POST" and is_rate_limited(
            self.rate_scope, request, self.rate_limit, self.rate_window
        ):
            return render(request, "429.html", status=429)
        return super().dispatch(request, *args, **kwargs)
