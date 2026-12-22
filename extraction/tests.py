from django.test import TestCase

from core.testing import CONTRACT_TEXT, INVOICE_TEXT, make_user
from extraction.models import ExtractionRule
from extraction.services import normalize
from extraction.services.engine import extract_structured, validate_data


class NormalizeTests(TestCase):
    def test_dates(self):
        self.assertEqual(normalize.parse_date("15 March 2024").isoformat(), "2024-03-15")
        self.assertEqual(normalize.parse_date("March 15, 2024").isoformat(), "2024-03-15")
        self.assertEqual(normalize.parse_date("2024-03-15").isoformat(), "2024-03-15")
        self.assertEqual(normalize.parse_date("1st of May 2023").isoformat(), "2023-05-01")
        self.assertEqual(normalize.parse_date("25/12/2023").isoformat(), "2023-12-25")
        self.assertEqual(normalize.parse_date("03/04/2024").isoformat(), "2024-04-03")  # day first
        self.assertIsNone(normalize.parse_date("32/13/2024"))

    def test_amounts(self):
        self.assertEqual(str(normalize.parse_amount("NGN 1,075.00")), "1075.00")
        self.assertEqual(str(normalize.parse_amount("$1,234.5")), "1234.50")
        self.assertEqual(str(normalize.parse_amount("1.234,56")), "1234.56")
        self.assertEqual(str(normalize.parse_amount("12,5")), "12.50")
        self.assertIsNone(normalize.parse_amount("abc"))


class EngineTests(TestCase):
    def test_invoice_extraction(self):
        payload = extract_structured(INVOICE_TEXT, "invoice")
        d = payload.data
        self.assertEqual(d["invoice_number"], "INV-2024-001")
        self.assertEqual(d["invoice_date"], "2024-03-15")
        self.assertEqual(d["due_date"], "2024-04-14")
        self.assertEqual(d["subtotal"], "1000.00")
        self.assertEqual(d["tax_amount"], "75.00")
        self.assertEqual(d["total_amount"], "1075.00")
        self.assertEqual(d["currency"], "NGN")
        self.assertEqual(d["vendor_name"], "Acme Supplies Ltd")
        self.assertEqual(payload.meta["vendor_name"]["status"], "uncertain")  # heuristic
        self.assertIsNone(payload.meta["invoice_number"]["confidence"])  # regex has no confidence
        self.assertFalse(payload.meta["invoice_number"]["verified"])

    def test_contract_extraction(self):
        d = extract_structured(CONTRACT_TEXT, "contract").data
        self.assertEqual(d["contract_reference"], "CTR-778")
        self.assertEqual(d["effective_date"], "2024-01-01")
        self.assertEqual(d["expiration_date"], "2024-12-31")
        self.assertEqual(d["parties"][0], "Alpha Corp")
        self.assertTrue(d["parties"][1].startswith("Beta Ltd"))

    def test_missing_required_fields_are_flagged(self):
        payload = extract_structured("nothing useful here", "invoice")
        issues = validate_data("invoice", payload.data, payload.meta)
        fields = {i["field"] for i in issues if i["severity"] == "error"}
        self.assertEqual(fields, {"invoice_number", "total_amount"})

    def test_tax_percentage_is_not_mistaken_for_amount(self):
        d = extract_structured("Invoice No: A-100\nVAT 7.5%\nTotal: 200.00", "invoice").data
        self.assertNotEqual(d["tax_amount"], "7.50")

    def test_custom_rule_adds_field_and_overrides(self):
        ExtractionRule.objects.create(profile="invoice", field_name="po_number", label="PO number",
                                      pattern=r"PO\s*#\s*(\d+)")
        d = extract_structured("Invoice No: A-1\nPO # 4455\nTotal: 10.00", "invoice").data
        self.assertEqual(d["po_number"], "4455")

    def test_llm_parser_rejects_unknown_fields(self):
        from extraction.services.llm_provider import LLMError, parse_llm_json

        out = parse_llm_json('```json\n{"a": {"value": "x", "confidence": 0.9}, "zzz": "no"}\n```', {"a"})
        self.assertEqual(out, {"a": {"value": "x", "confidence": 0.9}})
        with self.assertRaises(LLMError):
            parse_llm_json("no json here", {"a"})


class ReviewFlowTests(TestCase):
    """Corrections, confirmation, original values and workflow events."""

    def setUp(self):
        from core.testing import pdf_bytes, upload
        from documents.services.upload import handle_upload

        self.user = make_user("alice")
        with self.captureOnCommitCallbacks(execute=True):
            self.doc = handle_upload(self.user, upload("i.pdf", pdf_bytes(
                "Invoice No: R-1\nTotal Amount Due: 50.00\nInvoice\nBill to"))).document
        self.doc.refresh_from_db()
        self.client.login(username="alice", password="pass12345!")

    def test_corrections_preserve_original_and_are_logged(self):
        from django.urls import reverse
        from audit.models import AuditLog

        self.assertEqual(self.doc.extracted.data["invoice_number"], "R-1")
        response = self.client.post(reverse("review:save", args=[self.doc.pk]), {
            "f_invoice_number": "R-1-FIXED", "f_total_amount": "75.5", "f_due_date": "2024-02-30"})
        self.assertEqual(response.status_code, 400)  # invalid date -> nothing saved
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.extracted.data["invoice_number"], "R-1")

        self.client.post(reverse("review:save", args=[self.doc.pk]), {
            "f_invoice_number": "R-1-FIXED", "f_total_amount": "75.5"})
        extracted = self.doc.extracted.__class__.objects.get(document=self.doc)
        self.assertEqual(extracted.data["invoice_number"], "R-1-FIXED")
        self.assertEqual(extracted.data["total_amount"], "75.50")
        self.assertEqual(extracted.original_data["invoice_number"], "R-1")  # preserved
        self.assertTrue(extracted.field_meta["invoice_number"]["verified"])
        self.assertEqual(extracted.corrections.count(), 2)
        self.assertTrue(AuditLog.objects.filter(action="extraction_edited").exists())

    def test_corrections_survive_reprocessing(self):
        from django.urls import reverse

        self.client.post(reverse("review:save", args=[self.doc.pk]), {"f_invoice_number": "KEEP-ME"})
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("documents:reprocess", args=[self.doc.pk]))
        self.doc.refresh_from_db()
        self.assertEqual(self.doc.extracted.data["invoice_number"], "KEEP-ME")
        self.assertEqual(self.doc.extracted.original_data["invoice_number"], "R-1")  # first extraction kept

    def test_confirm_requires_required_fields(self):
        from django.urls import reverse

        self.client.post(reverse("review:save", args=[self.doc.pk]), {"f_invoice_number": ""})
        self.client.post(reverse("review:confirm", args=[self.doc.pk]))
        self.doc.refresh_from_db()
        self.assertFalse(self.doc.extracted.is_confirmed)

        self.client.post(reverse("review:save", args=[self.doc.pk]), {"f_invoice_number": "OK-1"})
        self.client.post(reverse("review:confirm", args=[self.doc.pk]))
        self.doc.refresh_from_db()
        self.assertTrue(self.doc.extracted.is_confirmed)
        self.assertEqual(self.doc.status, "completed")

    def test_results_page_renders(self):
        from django.urls import reverse

        response = self.client.get(reverse("review:results", args=[self.doc.pk]))
        self.assertContains(response, "Invoice number")
        self.assertContains(response, "R-1")
        self.assertContains(response, "Extracted text by page")
