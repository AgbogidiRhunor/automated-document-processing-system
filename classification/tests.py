from django.test import TestCase

from classification.models import DocumentCategory
from classification.services.classifier import RuleBasedClassifier
from core.testing import CONTRACT_TEXT, INVOICE_TEXT


class ClassifierTests(TestCase):
    def test_invoice_is_classified(self):
        result = RuleBasedClassifier().classify(INVOICE_TEXT, "scan.pdf")
        self.assertEqual(result.category.name, "Invoices")
        self.assertEqual(result.method, "rule")

    def test_contract_is_classified(self):
        self.assertEqual(RuleBasedClassifier().classify(CONTRACT_TEXT).category.name, "Contracts")

    def test_unknown_text_falls_back(self):
        result = RuleBasedClassifier().classify("hello world, a grocery list: eggs milk")
        self.assertTrue(result.is_fallback)
        self.assertEqual(result.category.name, "Other Documents")

    def test_single_weak_mention_does_not_classify(self):
        result = RuleBasedClassifier().classify("Please see my previous invoice for details.")
        self.assertTrue(result.is_fallback)

    def test_admin_configured_keywords_are_used(self):
        DocumentCategory.objects.create(name="Memos", keywords={"memorandum": 5}, min_score=4,
                                        extraction_profile="generic")
        result = RuleBasedClassifier().classify("Internal memorandum about parking")
        self.assertEqual(result.category.name, "Memos")
