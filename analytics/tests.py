import csv
import io
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.testing import INVOICE_TEXT, make_user, pdf_bytes, upload
from documents.models import Document
from documents.services.upload import handle_upload
from analytics import selectors


class AnalyticsTests(TestCase):
    def setUp(self):
        self.alice, self.bob = make_user("alice"), make_user("bob")
        self.admin = make_user("root", admin=True)
        with self.captureOnCommitCallbacks(execute=True):
            handle_upload(self.alice, upload("inv.pdf", pdf_bytes(INVOICE_TEXT)))
            handle_upload(self.alice, upload("blank.pdf", pdf_bytes(None)))
            handle_upload(self.bob, upload("n.txt", b"bob note"))

    def test_range_parsing(self):
        r = selectors.parse_range({"range": "7d"})
        self.assertEqual(len(r.days), 7)
        r = selectors.parse_range({"range": "custom", "start": "2024-01-10", "end": "2024-01-01"})
        self.assertEqual((r.start.isoformat(), r.end.isoformat()), ("2024-01-01", "2024-01-10"))
        self.assertEqual(selectors.parse_range({"range": "custom", "start": "nope"}).preset, "30d")
        self.assertEqual(selectors.parse_range({"range": "bogus"}).preset, "30d")

    def test_user_stats_come_from_database(self):
        r = selectors.parse_range({})
        stats = selectors.user_stats(self.alice, r)
        o = stats["overview"]
        self.assertEqual(o["total"], 2)
        self.assertEqual(o["failed"], 1)
        self.assertEqual(o["completed"] + o["review"], 1)
        self.assertEqual(sum(stats["uploads_series"]), 2)
        self.assertEqual(sum(stats["failed_series"]), 1)
        self.assertEqual({c["label"] for c in stats["by_file_type"]}, {"pdf"})
        self.assertEqual(sum(c["value"] for c in stats["by_category"]), 2)
        self.assertEqual(selectors.user_stats(self.bob, r)["overview"]["total"], 1)

    def test_range_filter_excludes_old_documents(self):
        Document.objects.filter(owner=self.alice, original_filename="blank.pdf").update(
            uploaded_at=timezone.now() - timedelta(days=60))
        self.assertEqual(selectors.user_stats(self.alice, selectors.parse_range({"range": "30d"}))["overview"]["total"], 1)
        self.assertEqual(selectors.user_stats(self.alice, selectors.parse_range({"range": "90d"}))["overview"]["total"], 2)

    def test_admin_stats(self):
        stats = selectors.admin_stats(selectors.parse_range({}))
        self.assertEqual(stats["users_total"], 3)
        self.assertEqual(stats["overview"]["total"], 3)
        self.assertEqual(stats["failing_types"][0]["label"], "pdf")
        self.assertTrue(any(u["label"] == "alice" for u in stats["top_users"]))

    def test_pages_render_and_exports_work(self):
        self.client.login(username="alice", password="pass12345!")
        for name in ("dashboard", "analytics:report"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        response = self.client.get(reverse("analytics:export", args=["csv"]), {"report": "documents"})
        rows = list(csv.reader(io.StringIO(response.content.decode())))
        self.assertEqual(len(rows), 3)  # header + alice's 2 docs (not bob's)
        self.assertEqual(rows[0][0], "Filename")
        response = self.client.get(reverse("analytics:export", args=["csv"]))
        self.assertIn("Overview", response.content.decode())
        response = self.client.get(reverse("analytics:export", args=["pdf"]), {"range": "7d"})
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))
        self.assertEqual(self.client.get(reverse("analytics:export", args=["xml"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("analytics:admin_export", args=["csv"])).status_code, 403)

    def test_admin_dashboard_and_exports(self):
        self.client.login(username="root", password="pass12345!")
        self.assertEqual(self.client.get(reverse("analytics:admin_dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("analytics:admin_dashboard"), {"range": "custom", "start": "2024-01-01", "end": "2024-02-01"}).status_code, 200)
        response = self.client.get(reverse("analytics:admin_export", args=["pdf"]))
        self.assertTrue(response.content.startswith(b"%PDF"))
        response = self.client.get(reverse("analytics:admin_export", args=["csv"]), {"report": "documents"})
        self.assertEqual(len(list(csv.reader(io.StringIO(response.content.decode())))), 4)

    def test_csv_formula_injection_is_neutralised(self):
        from analytics.exports import _safe_csv

        self.assertEqual(_safe_csv("=cmd|' /C calc'!A0"), "'=cmd|' /C calc'!A0")
        self.assertEqual(_safe_csv("-12.5"), "-12.5")
        self.assertEqual(_safe_csv("normal"), "normal")


class NotificationTests(TestCase):
    def test_notification_flow_and_dedupe(self):
        from notifications.models import Notification
        from notifications.services import notify

        user = make_user("alice")
        n = notify(user, "workflow", "Hello", "msg", dedupe_key="k1")
        self.assertIsNotNone(n)
        self.assertIsNone(notify(user, "workflow", "Hello again", dedupe_key="k1"))
        self.client.login(username="alice", password="pass12345!")
        self.assertEqual(self.client.get(reverse("notifications:count")).json(), {"unread": 1})
        self.client.post(reverse("notifications:mark_read", args=[n.pk]))
        self.assertEqual(self.client.get(reverse("notifications:count")).json(), {"unread": 0})
        bob = make_user("bob")
        other = notify(bob, "workflow", "Private")
        self.assertEqual(self.client.post(reverse("notifications:mark_read", args=[other.pk])).status_code, 404)

    def test_contract_expiry_notifications_are_sent_once(self):
        from datetime import date

        from extraction.models import ExtractedData
        from notifications.tasks import check_contract_expirations, expiry_bucket

        self.assertEqual(expiry_bucket(-3, 30), "expired")
        self.assertEqual(expiry_bucket(10, 30), "14")
        self.assertIsNone(expiry_bucket(90, 30))
        user = make_user("alice")
        with self.captureOnCommitCallbacks(execute=True):
            doc = handle_upload(user, upload("c.txt", b"Contract No: C-1 agreement")).document
        soon = (date.today() + timedelta(days=10)).isoformat()
        ExtractedData.objects.update_or_create(document=doc, defaults={
            "profile": "contract", "data": {"expiration_date": soon}, "original_data": {}, "field_meta": {}})
        self.assertEqual(check_contract_expirations(), 1)
        self.assertEqual(check_contract_expirations(), 0)  # deduplicated
