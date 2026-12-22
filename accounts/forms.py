from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordChangeForm,
    PasswordResetForm,
    SetPasswordForm,
    UserCreationForm,
)
from django.core.exceptions import ValidationError

from core.forms import StyledFormMixin

from .models import User


class LoginForm(StyledFormMixin, AuthenticationForm):
    pass


class StyledPasswordResetForm(StyledFormMixin, PasswordResetForm):
    pass


class StyledSetPasswordForm(StyledFormMixin, SetPasswordForm):
    pass


class StyledPasswordChangeForm(StyledFormMixin, PasswordChangeForm):
    pass


def _unique_email(value, exclude_pk=None):
    value = value.strip().lower()
    qs = User.objects.filter(email__iexact=value)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    if qs.exists():
        raise ValidationError("An account with this email already exists.")
    return value


class RegistrationForm(StyledFormMixin, UserCreationForm):
    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def clean_email(self):
        return _unique_email(self.cleaned_data["email"])


class ProfileForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "email_notifications")

    def clean_email(self):
        return _unique_email(self.cleaned_data["email"], exclude_pk=self.instance.pk)


class UserAdminForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ("role", "is_active")
        labels = {"is_active": "Account is active"}

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user
        if self.instance.is_superuser:
            self.fields["role"].disabled = True
            self.fields["role"].help_text = "Superusers are always administrators."

    def clean(self):
        cleaned = super().clean()
        if self.acting_user and self.instance.pk == self.acting_user.pk:
            if (
                cleaned.get("role") != User.Role.ADMIN
                or cleaned.get("is_active") is False
            ):
                raise ValidationError(
                    "You cannot demote or deactivate your own account."
                )
        return cleaned
