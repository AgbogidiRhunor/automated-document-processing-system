from django.db import migrations

CATEGORIES = [
    ("Invoices", "invoice", "Bills requesting payment for goods or services.", {
        "invoice": 3, "invoice number": 3, "invoice no": 3, "tax invoice": 3, "bill to": 2,
        "due date": 2, "amount due": 2, "balance due": 2, "subtotal": 1, "vat": 1,
        "purchase order": 1, "payment terms": 1, "remit to": 1}),
    ("Receipts", "receipt", "Proof of payment for a completed purchase.", {
        "receipt": 3, "thank you for your purchase": 2, "cashier": 2, "change due": 2,
        "payment method": 1, "paid by": 1, "transaction id": 1, "card ending": 1, "tendered": 1,
        "amount paid": 1}),
    ("Contracts", "contract", "Agreements between two or more parties.", {
        "agreement": 2, "contract": 2, "hereinafter": 2, "whereas": 2, "governing law": 2,
        "witness whereof": 3, "party of the first part": 2, "termination": 1, "indemnify": 1.5,
        "indemnification": 1.5, "confidentiality": 1, "effective date": 1, "parties": 1,
        "terms and conditions": 1}),
    ("Letters", "letter", "Business and formal correspondence.", {
        "dear": 2, "sincerely": 2, "yours faithfully": 3, "yours sincerely": 3, "kind regards": 1,
        "regards": 1, "to whom it may concern": 3, "subject": 0.5}),
    ("Reports", "generic", "Reports, studies and written analyses.", {
        "executive summary": 3, "methodology": 2, "findings": 2, "table of contents": 2,
        "recommendations": 1, "conclusion": 1, "introduction": 1, "abstract": 1, "references": 1,
        "report": 1}),
    ("Identification Documents", "identification", "Passports, national IDs and licences.", {
        "passport": 3, "national identity": 3, "identity card": 3, "driver's licence": 3,
        "driver's license": 3, "drivers license": 3, "voter's card": 2, "date of birth": 1,
        "nationality": 1, "place of birth": 1, "issuing authority": 2, "document number": 1}),
    ("Academic Documents", "academic", "Transcripts, certificates and results.", {
        "transcript": 3, "academic session": 3, "matriculation": 2, "registration number": 1,
        "grade point": 2, "cgpa": 2, "gpa": 2, "semester": 1, "faculty of": 1, "course code": 2,
        "credit unit": 2, "this is to certify that": 1, "bachelor of": 1, "university": 1,
        "student": 1, "department of": 1}),
    ("Financial Statements", "financial_statement", "Balance sheets, income and cash-flow statements.", {
        "balance sheet": 3, "income statement": 3, "statement of financial position": 3,
        "statement of profit or loss": 3, "cash flow": 2, "total assets": 2, "total liabilities": 2,
        "profit and loss": 2, "retained earnings": 2, "shareholders' equity": 2, "net income": 1,
        "notes to the financial statements": 2, "audited": 1}),
]


def seed(apps, schema_editor):
    Category = apps.get_model("classification", "DocumentCategory")
    for name, profile, description, keywords in CATEGORIES:
        Category.objects.get_or_create(
            slug=name.lower().replace(" ", "-"),
            defaults=dict(name=name, description=description, keywords=keywords, min_score=4.0,
                          extraction_profile=profile, is_system=True),
        )
    Category.objects.get_or_create(
        slug="other-documents",
        defaults=dict(name="Other Documents", description="Anything that does not match another category.",
                      keywords={}, min_score=4.0, extraction_profile="generic",
                      is_system=True, is_fallback=True),
    )


def unseed(apps, schema_editor):
    apps.get_model("classification", "DocumentCategory").objects.filter(is_system=True).delete()


class Migration(migrations.Migration):
    dependencies = [("classification", "0001_initial")]
    operations = [migrations.RunPython(seed, unseed)]
