from .services import unread_count as _unread_count


def unread_count(request):
    user = getattr(request, "user", None)
    return {"unread_notifications": _unread_count(user) if user else 0}
