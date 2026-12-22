from django.contrib.auth.mixins import UserPassesTestMixin
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied


class AdminRequiredMixin(UserPassesTestMixin):
    """Administrators only. Anonymous users go to login; others get 403."""

    def test_func(self):
        user = self.request.user
        return user.is_authenticated and user.is_administrator

    def handle_no_permission(self):
        if not self.request.user.is_authenticated:
            return redirect_to_login(self.request.get_full_path())
        raise PermissionDenied


def admin_required(view_func):
    """Decorator version of AdminRequiredMixin for function views."""
    from functools import wraps

    from django.contrib.auth.views import redirect_to_login as _redirect

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return _redirect(request.get_full_path())
        if not request.user.is_administrator:
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return wrapper
