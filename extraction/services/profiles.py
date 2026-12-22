"""Built-in extraction profiles (field lists + default regex patterns), merged
with administrator-defined ExtractionRule rows."""
import re
from dataclasses import dataclass, field

DATE = (r"(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
        r"|\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?[A-Za-z]{3,9}\.?,?\s+\d{2,4}"
        r"|[A-Za-z]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{2,4})")
AMT = (r"((?:(?:NGN|USD|EUR|GBP|INR|CAD|AUD|ZAR|GHS|KES|JPY)\s?|[$€£¥₦₹₵]\s?)?"
       r"\d[\d,]*(?:\.\d{1,2})?)(?![\d.,]*\s*%)")
REF = r"([A-Z0-9][A-Z0-9\-/_.]{2,30})"
NAME = r"(?-i:([A-Z][a-zA-Z.'\-]+(?:\s+[A-Z][a-zA-Z.'\-]+){1,4}))"


def _t(pattern):
    return pattern.replace("<DATE>", DATE).replace("<AMT>", AMT).replace("<REF>", REF).replace("<NAME>", NAME)


@dataclass
class Pattern:
    regex: str
    pick: str = "first"
    uncertain: bool = False
    multi: bool = False
    flags: int = re.MULTILINE
    source: str = "builtin"


@dataclass
class FieldSpec:
    name: str
    label: str
    type: str = "text"
    required: bool = False
    patterns: list = field(default_factory=list)
    heuristic: str = ""  # "first_line_company" | "first_date" | "currency"


@dataclass
class ProfileSpec:
    key: str
    label: str
    fields: list
    date_field: str = ""

    def field(self, name):
        return next((f for f in self.fields if f.name == name), None)

    @property
    def required_fields(self):
        return [f.name for f in self.fields if f.required]


def P(regex, pick="first", uncertain=False, multi=False):
    return Pattern(_t(regex), pick, uncertain, multi)


def F(name, label, ftype="text", patterns=(), required=False, heuristic=""):
    pats = [p if isinstance(p, Pattern) else P(p) for p in patterns]
    return FieldSpec(name, label, ftype, required, pats, heuristic)


TOTAL_PATTERNS = [
    P(r"(?i)\bgrand\s+total\b[^\d\n]{0,25}<AMT>"),
    P(r"(?i)\b(?:total\s+(?:amount\s+)?due|amount\s+due|balance\s+due|total\s+payable|amount\s+payable)\b[^\d\n]{0,25}<AMT>"),
    P(r"(?i)\btotal\s+amount\b[^\d\n]{0,25}<AMT>"),
    P(r"(?i)\b(?:amount\s+paid|total\s+paid)\b[^\d\n]{0,25}<AMT>"),
    P(r"(?i)(?<!sub)(?<!sub )(?<!sub-)\btotal\b[^\d\n]{0,25}<AMT>", pick="last"),
]
SUBTOTAL = P(r"(?i)\bsub[\s\-]?total\b[^\d\n]{0,25}<AMT>")
TAX = P(r"(?i)\b(?:vat|sales\s+tax|gst|hst|tax)\b(?!\s+(?:invoice|id\b|no\b|number|reg|code|rate))"
        r"(?:[^\d\n]{0,20}\d{1,2}(?:\.\d+)?\s*%)?[^\d\n]{0,20}<AMT>")


def _build():
    profiles = {}

    profiles["invoice"] = ProfileSpec("invoice", "Invoice", [
        F("invoice_number", "Invoice number", "text", [
            r"(?i)\binvoice\s*(?:no\.?|number|num\.?|#|id)\s*[:#\-]?\s*<REF>",
            r"(?i)\binvoice\s*[:#]\s*<REF>",
            r"(?i)\binv[\-\s#:]+<REF>",
        ], required=True),
        F("vendor_name", "Vendor name", "text", [
            r"(?im)^\s*(?:vendor|supplier|seller|billed\s+by|sold\s+by|from)\s*[:\-]\s*(.+?)\s*$",
        ], heuristic="first_line_company"),
        F("invoice_date", "Invoice date", "date", [
            r"(?i)\b(?:invoice\s+date|date\s+of\s+issue|issue\s+date|date\s+issued)\s*[:\-]?\s*<DATE>",
            r"(?i)(?<!due )\bdate\s*[:\-]\s*<DATE>",
        ]),
        F("due_date", "Due date", "date", [
            r"(?i)\b(?:due\s+date|payment\s+due|due\s+on|due\s+by|pay\s+by)\s*[:\-]?\s*<DATE>",
        ]),
        F("subtotal", "Subtotal", "amount", [SUBTOTAL]),
        F("tax_amount", "Tax", "amount", [TAX]),
        F("total_amount", "Total amount", "amount", TOTAL_PATTERNS, required=True),
        F("currency", "Currency", "currency", heuristic="currency"),
    ], date_field="invoice_date")

    profiles["receipt"] = ProfileSpec("receipt", "Receipt", [
        F("merchant_name", "Merchant name", "text", [
            r"(?im)^\s*(?:merchant|store|shop|vendor|outlet)\s*[:\-]\s*(.+?)\s*$",
        ], required=True, heuristic="first_line_company"),
        F("transaction_date", "Transaction date", "date", [
            r"(?i)\b(?:transaction\s+date|date(?:\s*/\s*time)?|purchased|paid\s+on)\s*[:\-]?\s*<DATE>",
            Pattern(_t(r"<DATE>"), uncertain=True),
        ]),
        F("total_amount", "Total amount", "amount", TOTAL_PATTERNS, required=True),
        F("payment_method", "Payment method", "text", [
            r"(?i)\b(?:paid\s+(?:by|with|via)|payment\s+(?:method|type|mode)|tender)\s*[:\-]?\s*"
            r"(cash|credit\s+card|debit\s+card|card|visa|master\s*card|amex|american\s+express|bank\s+transfer|transfer|mobile\s+money|pos|paypal|apple\s+pay|google\s+pay|cheque|check)\b",
            P(r"(?i)\b(visa|master\s*card|amex|cash|bank\s+transfer|paypal)\b", uncertain=True),
        ]),
        F("currency", "Currency", "currency", heuristic="currency"),
    ], date_field="transaction_date")

    profiles["contract"] = ProfileSpec("contract", "Contract", [
        F("contract_title", "Contract title", "text", [
            r"(?im)^\s*(?:title|agreement\s+title|contract\s+title)\s*[:\-]\s*(.+?)\s*$",
            P(r"(?im)^\s*([^\n]{0,60}?\b(?:agreement|contract)\b[^\n]{0,40})$", uncertain=True),
        ], required=True),
        F("parties", "Parties involved", "list", [
            Pattern(_t(r"(?is)\bbetween\s+(.{3,160}?)\s+and\s+(.{3,160}?)(?:\s*\(|,?\s+(?:hereinafter|dated|effective|made)\b|\.\s)")),
            Pattern(_t(r"(?im)^\s*(?:party\s+(?:a|b|1|2)|first\s+party|second\s+party|client|contractor|employer|employee|landlord|tenant|licensor|licensee|service\s+provider|supplier|customer)\s*[:\-]\s*(.+?)\s*$"),
                    multi=True),
        ], required=True),
        F("effective_date", "Effective date", "date", [
            r"(?i)\b(?:effective\s+date|commencement\s+date|start\s+date|made\s+(?:and\s+entered\s+into\s+)?(?:on|as\s+of)|dated|effective\s+(?:as\s+of|from|on))\s*[:\-]?\s*(?:the\s+)?<DATE>",
        ]),
        F("expiration_date", "Expiration date", "date", [
            r"(?i)\b(?:expir(?:ation|y)\s+date|end\s+date|termination\s+date|expires?(?:\s+on)?|terminates?\s+on|valid\s+(?:until|till|through))\s*[:\-]?\s*<DATE>",
        ]),
        F("contract_reference", "Contract reference", "text", [
            r"(?i)\b(?:contract|agreement)\s*(?:no\.?|number|#|ref(?:erence)?)\s*[:#\-]?\s*<REF>",
            r"(?i)\bref(?:erence)?\.?\s*(?:no\.?)?\s*[:#]\s*<REF>",
        ]),
    ], date_field="effective_date")

    profiles["academic"] = ProfileSpec("academic", "Academic document", [
        F("student_name", "Student name", "text", [
            r"(?im)^\s*(?:student(?:'s)?\s+name|name\s+of\s+student|candidate(?:'s)?\s+name|full\s+name|name)\s*[:\-]\s*(.+?)\s*$",
            r"(?i)\bcertify\s+that\s+(?:(?:Mr|Mrs|Ms|Miss|Dr)\.?\s+)?<NAME>",
        ], required=True),
        F("institution", "Institution", "text", [
            r"(?im)^\s*(?:institution|university|college|school)\s*[:\-]\s*(.+?)\s*$",
            P(r"(?im)^\s*([^\n]{0,80}?\b(?:university|college|institute|polytechnic|academy)\b[^\n]{0,60})\s*$", uncertain=True),
        ], required=True),
        F("registration_number", "Registration number", "text", [
            r"(?i)\b(?:reg(?:istration)?\.?|matric(?:ulation)?|student|admission|index|candidate)\s*(?:no\.?|number|num\.?|#|id)\s*[:#\-]?\s*<REF>",
        ]),
        F("academic_session", "Academic session", "text", [
            r"(?i)\b(?:academic\s+)?(?:session|year)\s*[:\-]?\s*(\d{4}\s*[/\-]\s*\d{2,4})",
            P(r"\b(20\d{2}\s*/\s*20\d{2})\b", uncertain=True),
        ]),
        F("document_type", "Document type", "text", [
            r"(?i)\b(transcript|certificate|statement\s+of\s+result|result\s+slip|diploma|admission\s+letter|degree|report\s+card|testimonial)\b",
        ]),
    ])

    profiles["financial_statement"] = ProfileSpec("financial_statement", "Financial statement", [
        F("entity_name", "Entity name", "text", [
            r"(?im)^\s*(?:company|entity|name\s+of\s+(?:company|entity))\s*[:\-]\s*(.+?)\s*$",
            P(r"(?im)^\s*([^\n]{2,70}?\b(?:limited|ltd\.?|plc|inc\.?|llc|corporation|corp\.?)\b[^\n]{0,20})\s*$", uncertain=True),
        ], required=True),
        F("statement_type", "Statement type", "text", [
            r"(?i)\b(balance\s+sheet|income\s+statement|statement\s+of\s+(?:profit\s+or\s+loss|comprehensive\s+income|cash\s+flows?|financial\s+position|changes\s+in\s+equity)|profit\s+and\s+loss|cash\s+flow\s+statement)\b",
        ], required=True),
        F("period_end", "Period end date", "date", [
            r"(?i)\b(?:for\s+the\s+(?:year|period|quarter)\s+ended|as\s+(?:at|of)|year\s+ended|period\s+ending)\s*[:\-]?\s*<DATE>",
        ], required=True),
        F("currency", "Currency", "currency", heuristic="currency"),
        F("total_assets", "Total assets", "amount", [r"(?i)\btotal\s+assets\b[^\d\n]{0,25}<AMT>"]),
        F("total_liabilities", "Total liabilities", "amount", [r"(?i)\btotal\s+liabilities\b[^\d\n]{0,25}<AMT>"]),
        F("revenue", "Revenue", "amount", [r"(?i)\b(?:total\s+)?(?:revenue|turnover|net\s+sales)\b[^\d\n]{0,25}<AMT>"]),
        F("net_income", "Net income", "amount", [
            r"(?i)\b(?:net\s+(?:income|profit|loss)|profit\s+for\s+the\s+(?:year|period))\b[^\d\n]{0,25}<AMT>",
        ]),
    ], date_field="period_end")

    profiles["letter"] = ProfileSpec("letter", "Business letter", [
        F("sender", "Sender", "text", [
            r"(?im)^\s*from\s*[:\-]\s*(.+?)\s*$",
            r"(?is)(?:sincerely|regards|yours\s+(?:faithfully|sincerely|truly))[,\s]*\n+\s*([A-Z][^\n]{2,60})",
        ]),
        F("recipient", "Recipient", "text", [
            r"(?im)^\s*to\s*[:\-]\s*(.+?)\s*$",
            r"(?im)^\s*dear\s+(.+?)\s*[,:]?\s*$",
        ]),
        F("letter_date", "Letter date", "date", [
            r"(?im)^\s*date\s*[:\-]\s*<DATE>",
            r"(?im)^\s*<DATE>\s*$",
        ]),
        F("subject", "Subject", "text", [r"(?im)^\s*(?:subject|sub|re)\s*[:\-]\s*(.+?)\s*$"]),
        F("reference", "Reference", "text", [
            r"(?i)\b(?:our\s+ref|your\s+ref|ref(?:erence)?)\s*(?:no\.?)?\s*[:#\-]\s*<REF>",
        ]),
    ], date_field="letter_date")

    profiles["identification"] = ProfileSpec("identification", "Identification document", [
        F("full_name", "Full name", "text", [
            r"(?im)^\s*(?:full\s+name|name|surname)\s*[:\-]\s*(.+?)\s*$",
        ], required=True),
        F("id_number", "ID / document number", "text", [
            r"(?i)\b(?:id|identity|passport|licen[cs]e|document|card|national\s+id|nin)\s*(?:no\.?|number|num\.?|#)\s*[:#\-]?\s*<REF>",
        ], required=True),
        F("date_of_birth", "Date of birth", "date", [
            r"(?i)\b(?:date\s+of\s+birth|dob|born)\s*[:\-]?\s*<DATE>",
        ]),
        F("expiry_date", "Expiry date", "date", [
            r"(?i)\b(?:expiry\s+date|date\s+of\s+expiry|expires?|valid\s+(?:until|till|through))\s*[:\-]?\s*<DATE>",
        ]),
        F("issuing_authority", "Issuing authority", "text", [
            r"(?im)^\s*(?:issuing\s+authority|issued\s+by)\s*[:\-]\s*(.+?)\s*$",
        ]),
    ])

    profiles["generic"] = ProfileSpec("generic", "Generic document", [
        F("document_title", "Title", "text", heuristic="first_line_company"),
        F("document_date", "Document date", "date", heuristic="first_date"),
    ], date_field="document_date")
    return profiles


BUILTIN_PROFILES = _build()
PROFILE_KEYS = list(BUILTIN_PROFILES)


def get_profile(key):
    """Built-in profile merged with active administrator rules (fresh each call)."""
    import copy

    from extraction.models import ExtractionRule

    base = BUILTIN_PROFILES.get(key) or BUILTIN_PROFILES["generic"]
    profile = copy.deepcopy(base)
    rules = ExtractionRule.objects.filter(profile=profile.key, is_active=True).order_by("order", "id")
    for rule in rules:
        pattern = Pattern(rule.pattern, rule.pick, flags=re.MULTILINE | re.IGNORECASE, source="custom")
        spec = profile.field(rule.field_name)
        if spec is None:
            spec = FieldSpec(rule.field_name, rule.label or rule.field_name.replace("_", " ").capitalize(),
                             rule.field_type, rule.is_required, [])
            profile.fields.append(spec)
        if rule.is_required:
            spec.required = True
        spec.patterns.insert(sum(1 for p in spec.patterns if p.source == "custom"), pattern)
    return profile
