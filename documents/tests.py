import io
import unittest

import docx
import openpyxl
from django.test import TestCase, override_settings
from django.urls import reverse

from core.testing import INVOICE_TEXT, make_user, pdf_bytes, scanned_pdf_bytes, upload
from documents.models import Document
from documents.services.upload import handle_upload
from documents.services.validation import UploadValidationError, validate_upload
from processing.models import DocumentPage, ProcessingJob
from processing.services import ocr
from processing.services.retry import retry_document


class UploadValidationTests(TestCase):
    def test_rejects_bad_extension_and_empty_and_mismatch(self):
        with self.assertRaises(UploadValidationError):
            validate_upload(upload("evil.exe", b"MZ..."))
        with self.assertRaises(UploadValidationError):
            validate_upload(upload("empty.txt", b""))
        with self.assertRaises(UploadValidationError):
            validate_upload(upload("fake.pdf", b"this is not a pdf"))
        with self.assertRaises(UploadValidationError):
            validate_upload(upload("fake.png", pdf_bytes("x")))

    def test_rejects_binary_masquerading_as_text(self):
        with self.assertRaises(UploadValidationError):
            validate_upload(upload("data.txt", b"abc\x00\x01\x02binary" * 10))

    @override_settings(MAX_UPLOAD_SIZE=1000)
    def test_size_limit(self):
        with self.assertRaises(UploadValidationError):
            validate_upload(upload("big.txt", b"a" * 2000))

    def test_rejects_macro_enabled_ooxml(self):
        import zipfile

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/document.xml", "<x/>")
            z.writestr("word/vbaProject.bin", "macro")
        with self.assertRaises(UploadValidationError):
            validate_upload(upload("m.docx", buf.getvalue()))

    @override_settings(MAX_PDF_PAGES=2)
    def test_pdf_page_limit(self):
        with self.assertRaises(UploadValidationError):
            validate_upload(upload("long.pdf", pdf_bytes(pages=["a", "b", "c"])))


class PipelineTests(TestCase):
    def setUp(self):
        self.user = make_user("alice")

    def _upload(self, name, data):
        with self.captureOnCommitCallbacks(execute=True):
            outcome = handle_upload(self.user, upload(name, data))
        self.assertTrue(outcome.ok, outcome.error)
        doc = Document.objects.get(pk=outcome.document.pk)
        return doc

    def test_digital_pdf_invoice_end_to_end(self):
        doc = self._upload("invoice.pdf", pdf_bytes(INVOICE_TEXT))
        self.assertEqual(doc.status, Document.Status.REQUIRES_REVIEW if doc.review_reason else Document.Status.COMPLETED)
        self.assertEqual(doc.category.name, "Invoices")
        self.assertFalse(doc.ocr_used)
        self.assertEqual(doc.extracted.data["invoice_number"], "INV-2024-001")
        self.assertEqual(doc.extracted.data["total_amount"], "1075.00")
        self.assertEqual(doc.document_date.isoformat(), "2024-03-15")
        self.assertEqual(doc.pages.get().method, "embedded")
        self.assertIsNotNone(doc.processing_duration)
        job = doc.jobs.get()
        self.assertIn(job.status, ("completed", "requires_review"))
        self.assertEqual(doc.status, job.status)
        self.assertTrue(self.user.notifications.filter(type="upload").exists())
        self.assertTrue(self.user.notifications.filter(type="processing_started").exists())

    def test_duplicate_detection(self):
        data = pdf_bytes(INVOICE_TEXT)
        self._upload("a.pdf", data)
        with self.captureOnCommitCallbacks(execute=True):
            second = handle_upload(self.user, upload("copy.pdf", data))
        self.assertIsNone(second.document)
        self.assertIsNotNone(second.duplicate_of)
        self.assertEqual(Document.objects.count(), 1)

    def test_office_and_text_formats(self):
        d = docx.Document()
        d.add_paragraph("Invoice No: DOCX-77")
        d.add_paragraph("Total Amount Due: 90.00")
        buf = io.BytesIO(); d.save(buf)
        doc = self._upload("x.docx", buf.getvalue())
        self.assertEqual(doc.extracted.data["invoice_number"], "DOCX-77")

        wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Items"
        ws.append(["Invoice No", "XL-1"]); ws.append(["Total Amount Due", 55])
        buf = io.BytesIO(); wb.save(buf)
        doc = self._upload("x.xlsx", buf.getvalue())
        self.assertIn("Items", doc.extracted_text)
        self.assertEqual(doc.pages.count(), 1)

        doc = self._upload("rows.csv", b"name,amount\nfoo,10\nbar,20\n")
        self.assertIn("foo | 10", doc.extracted_text)
        doc = self._upload("note.txt", b"Plain note about parking.")
        self.assertEqual(doc.status, Document.Status.COMPLETED)

    def test_empty_pdf_fails_cleanly_and_can_be_retried(self):
        doc = self._upload("blank.pdf", pdf_bytes(None))
        self.assertEqual(doc.status, Document.Status.FAILED)
        self.assertTrue(doc.last_error)
        with self.captureOnCommitCallbacks(execute=True):
            job = retry_document(doc, self.user)
        self.assertEqual(job.attempt, 2)
        doc.refresh_from_db()
        self.assertEqual(doc.jobs.count(), 2)
        self.assertEqual(doc.status, Document.Status.FAILED)

    def test_cannot_have_two_active_jobs(self):
        from processing.services.jobs import ActiveJobExists, create_job

        outcome = handle_upload(self.user, upload("n.txt", b"hello"))  # job left PENDING (no commit hooks)
        with self.assertRaises(ActiveJobExists):
            create_job(outcome.document)

    def test_job_claim_is_idempotent(self):
        from processing.services.pipeline import run_pipeline

        doc = self._upload("n.txt", b"hello there")
        before = doc.jobs.get().finished_at
        run_pipeline(doc.jobs.get().pk)  # already finished: must be a no-op
        self.assertEqual(doc.jobs.get().finished_at, before)
        self.assertEqual(doc.jobs.count(), 1)

    @unittest.skipUnless(ocr.is_available(), "Tesseract not installed")
    def test_scanned_pdf_uses_ocr(self):
        pdf, _ = scanned_pdf_bytes()
        doc = self._upload("scan.pdf", pdf)
        self.assertTrue(doc.ocr_used)
        page = doc.pages.get()
        self.assertEqual(page.method, "ocr")
        self.assertIsNotNone(page.ocr_confidence)
        self.assertIn("SC-1001", doc.extracted_text.replace(" ", ""))
        self.assertIsNotNone(doc.jobs.get().ocr_duration)

    @unittest.skipUnless(ocr.is_available(), "Tesseract not installed")
    def test_image_upload_uses_ocr(self):
        _, png = scanned_pdf_bytes()
        doc = self._upload("photo.png", png)
        self.assertTrue(doc.ocr_used)
        self.assertIn("INVOICE", doc.extracted_text.upper())

    @unittest.skipUnless(ocr.is_available(), "Tesseract not installed")
    def test_mixed_pdf_combines_digital_and_scanned_pages(self):
        import pymupdf

        digital = pymupdf.open(stream=pdf_bytes("Digital page with plenty of embedded text content here."), filetype="pdf")
        scanned = pymupdf.open(stream=scanned_pdf_bytes()[0], filetype="pdf")
        digital.insert_pdf(scanned)
        doc = self._upload("mixed.pdf", digital.tobytes())
        methods = list(doc.pages.order_by("page_number").values_list("method", flat=True))
        self.assertEqual(methods, ["embedded", "ocr"])

    @override_settings(OCR_ENABLED=False)
    def test_ocr_disabled_records_page_error(self):
        pdf, _ = scanned_pdf_bytes()
        doc = self._upload("scan.pdf", pdf)
        self.assertEqual(doc.status, Document.Status.FAILED)
        self.assertIn("OCR", doc.last_error)


class AccessControlTests(TestCase):
    def setUp(self):
        self.alice, self.bob = make_user("alice"), make_user("bob")
        self.admin = make_user("root", admin=True)
        with self.captureOnCommitCallbacks(execute=True):
            self.doc = handle_upload(self.alice, upload("a.txt", b"alice private note")).document

    def test_other_user_cannot_see_or_download(self):
        self.client.login(username="bob", password="pass12345!")
        for name in ("documents:detail", "documents:download", "documents:preview", "review:results"):
            self.assertEqual(self.client.get(reverse(name, args=[self.doc.pk])).status_code, 404, name)
        self.assertEqual(self.client.post(reverse("documents:delete", args=[self.doc.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse("documents:library")), "a.txt")

    def test_owner_and_admin_can_download(self):
        for who in ("alice", "root"):
            self.client.login(username=who, password="pass12345!")
            response = self.client.get(reverse("documents:download", args=[self.doc.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b"".join(response.streaming_content), b"alice private note")
            self.assertEqual(response["X-Content-Type-Options"], "nosniff")
            self.client.logout()
        from audit.models import AuditLog
        self.assertEqual(AuditLog.objects.filter(action="document_downloaded").count(), 2)

    def test_no_public_media_url(self):
        self.assertEqual(self.client.get("/media/" + self.doc.file.name).status_code, 404)

    def test_delete_removes_file_and_audits(self):
        from audit.models import AuditLog
        path = self.doc.file.path
        self.client.login(username="alice", password="pass12345!")
        self.client.post(reverse("documents:delete", args=[self.doc.pk]))
        import os
        self.assertFalse(os.path.exists(path))
        self.assertTrue(AuditLog.objects.filter(action="document_deleted", document_name="a.txt").exists())

    def test_ajax_upload_endpoint_and_search(self):
        self.client.login(username="alice", password="pass12345!")
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("documents:upload"), {
                "files": upload("inv.pdf", pdf_bytes(INVOICE_TEXT))}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "uploaded")
        library = self.client.get(reverse("documents:library"), {"q": "INV-2024-001"})
        self.assertContains(library, "inv.pdf")
        self.assertNotContains(library, "a.txt")
        self.assertContains(self.client.get(reverse("documents:library")), "a.txt")
