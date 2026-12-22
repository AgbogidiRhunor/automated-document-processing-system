from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Administrator"
        USER = "user", "Regular user"

    email = models.EmailField("email address", unique=True)
    role = models.CharField(
        max_length=10, choices=Role.choices, default=Role.USER, db_index=True
    )
    email_notifications = models.BooleanField(
        default=False,
        help_text="Also send my notifications by email (when the server has email enabled).",
    )

    class Meta:
        ordering = ["username"]

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        if self.is_superuser:
            self.role = self.Role.ADMIN
        super().save(*args, **kwargs)

    @property
    def is_administrator(self):
        return self.is_active and (self.role == self.Role.ADMIN or self.is_superuser)

    @property
    def display_name(self):
        return self.get_full_name() or self.username
