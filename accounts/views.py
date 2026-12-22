from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Q
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views.generic import CreateView, ListView, UpdateView

from audit.models import AuditLog
from audit.services import log_action
from core.ratelimit import RateLimitMixin
from core.views import QuerystringMixin

from .forms import (
    LoginForm,
    ProfileForm,
    RegistrationForm,
    StyledPasswordChangeForm,
    StyledPasswordResetForm,
    StyledSetPasswordForm,
    UserAdminForm,
)
from .models import User
from .permissions import AdminRequiredMixin


@login_required
def home(request):
    return redirect("dashboard")


class LoginView(RateLimitMixin, auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True
    rate_scope = "login"
    rate_limit = 10
    rate_window = 300


class RegisterView(RateLimitMixin, CreateView):
    template_name = "accounts/register.html"
    form_class = RegistrationForm
    rate_scope = "register"
    rate_limit = 10
    rate_window = 3600

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("home")
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        user = form.save()
        log_action(AuditLog.Action.USER_REGISTERED, user=user, request=self.request)
        login(
            self.request, user, backend="django.contrib.auth.backends.ModelBackend"
        )
        messages.success(self.request, "Welcome to ADPS. Your account has been created.")
        return redirect("home")


class PasswordResetView(RateLimitMixin, auth_views.PasswordResetView):
    template_name = "accounts/auth_form.html"
    form_class = StyledPasswordResetForm
    email_template_name = "accounts/password_reset_email.txt"
    subject_template_name = "accounts/password_reset_subject.txt"
    success_url = reverse_lazy("accounts:password_reset_done")
    extra_context = {
        "title": "Reset your password",
        "subtitle": "Enter your account email and we will send a reset link.",
        "submit_label": "Send reset link",
    }
    rate_scope = "password_reset"
    rate_limit = 5
    rate_window = 3600


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "accounts/auth_message.html"
    extra_context = {
        "title": "Check your email",
        "message": "If an account exists for that address, a reset link is on its way.",
    }


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "accounts/auth_form.html"
    form_class = StyledSetPasswordForm
    success_url = reverse_lazy("accounts:password_reset_complete")
    extra_context = {
        "title": "Choose a new password",
        "submit_label": "Set password",
    }

    def form_valid(self, form):
        response = super().form_valid(form)
        log_action(
            AuditLog.Action.PASSWORD_CHANGED,
            user=self.user,
            request=self.request,
            method="reset",
        )
        return response


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "accounts/auth_message.html"
    extra_context = {
        "title": "Password updated",
        "message": "Your password has been changed. You can now sign in.",
    }


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "accounts/password_change.html"
    form_class = StyledPasswordChangeForm
    success_url = reverse_lazy("accounts:profile")

    def form_valid(self, form):
        response = super().form_valid(form)
        log_action(
            AuditLog.Action.PASSWORD_CHANGED,
            user=self.request.user,
            request=self.request,
            method="change",
        )
        messages.success(self.request, "Your password has been changed.")
        return response


class ProfileView(LoginRequiredMixin, UpdateView):
    template_name = "accounts/profile.html"
    form_class = ProfileForm
    success_url = reverse_lazy("accounts:profile")

    def get_object(self, queryset=None):
        return self.request.user

    def form_valid(self, form):
        response = super().form_valid(form)
        if form.changed_data:
            log_action(
                AuditLog.Action.PROFILE_UPDATED,
                request=self.request,
                fields=form.changed_data,
            )
        messages.success(self.request, "Profile updated.")
        return response


class UserListView(AdminRequiredMixin, QuerystringMixin, ListView):
    template_name = "accounts/user_list.html"
    context_object_name = "users"
    paginate_by = 20

    def get_queryset(self):
        qs = User.objects.all().order_by("-date_joined")
        params = self.request.GET
        q = params.get("q", "").strip()
        if q:
            qs = qs.filter(
                Q(username__icontains=q)
                | Q(email__icontains=q)
                | Q(first_name__icontains=q)
                | Q(last_name__icontains=q)
            )
        if params.get("role") in User.Role.values:
            qs = qs.filter(role=params["role"])
        if params.get("active") in ("1", "0"):
            qs = qs.filter(is_active=params["active"] == "1")
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["roles"] = User.Role.choices
        return context


class UserUpdateView(AdminRequiredMixin, UpdateView):
    model = User
    form_class = UserAdminForm
    template_name = "accounts/user_form.html"
    context_object_name = "target"
    success_url = reverse_lazy("accounts:user_list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["acting_user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        changes = {
            name: [form.initial.get(name), form.cleaned_data[name]]
            for name in form.changed_data
        }
        response = super().form_valid(form)
        if changes:
            log_action(
                AuditLog.Action.USER_UPDATED_BY_ADMIN,
                request=self.request,
                target_user=self.object.username,
                changes=changes,
            )
        messages.success(self.request, f"Updated {self.object.username}.")
        return response
