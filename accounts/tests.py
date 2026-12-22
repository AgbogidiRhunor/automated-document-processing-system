from django.test import TestCase
from django.urls import reverse

from core.testing import make_user


class AccessTests(TestCase):
    def test_anonymous_redirected_to_login(self):
        for name in ("dashboard", "documents:library", "workflows:list", "notifications:list"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302, name)
            self.assertIn("/login/", response["Location"])

    def test_admin_pages_forbidden_for_regular_users(self):
        make_user("bob")
        self.client.login(username="bob", password="pass12345!")
        for name in ("analytics:admin_dashboard", "accounts:user_list", "audit:log_list",
                     "classification:category_list", "extraction:rule_list", "processing:monitor"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)

    def test_admin_can_open_admin_pages(self):
        make_user("root", admin=True)
        self.client.login(username="root", password="pass12345!")
        for name in ("analytics:admin_dashboard", "accounts:user_list", "audit:log_list",
                     "classification:category_list", "extraction:rule_list", "processing:monitor"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_registration_and_login_flow(self):
        response = self.client.post(reverse("accounts:register"), {
            "username": "newbie", "first_name": "N", "last_name": "B", "email": "n@example.com",
            "password1": "Str0ng-pass-123", "password2": "Str0ng-pass-123"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_audit_log_is_immutable(self):
        from audit.models import AuditLog, ImmutableAuditError
        from audit.services import log_action

        entry = log_action(AuditLog.Action.LOGIN, user=make_user("carol"))
        entry.details = {"x": 1}
        with self.assertRaises(ImmutableAuditError):
            entry.save()
        with self.assertRaises(ImmutableAuditError):
            entry.delete()
        with self.assertRaises(ImmutableAuditError):
            AuditLog.objects.all().delete()
