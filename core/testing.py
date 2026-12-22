"""Shared helpers for tests."""
import io

import pymupdf
from django.core.files.uploadedfile import SimpleUploadedFile

from accounts.models import User

INVOICE_TEXT = """Acme Supplies Ltd
Invoice No: INV-2024-001
Invoice Date: 15 March 2024
Due Date: 14 April 2024
Bill To: Jane Doe
Subtotal: 1,000.00
VAT (7.5%): 75.00
Total Amount Due: NGN 1,075.00
Payment terms: 30 days
"""

CONTRACT_TEXT = """SERVICE AGREEMENT
This agreement is made between Alpha Corp and Beta Ltd (hereinafter the parties).
Contract No: CTR-778
Effective Date: 1 January 2024
Expiration Date: 31 December 2024
Governing law: Nigeria. Termination clauses apply. Whereas the parties agree.
"""


def make_user(username="alice", admin=False, password="pass12345!"):
    user = User.objects.create_user(username, f"{username}@example.com", password)
    if admin:
        user.role = User.Role.ADMIN
        user.save()
    return user


def pdf_bytes(text=None, pages=None):
    doc = pymupdf.open()
    for body in (pages or [text]):
        page = doc.new_page()
        if body:
            page.insert_text((60, 80), body, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def scanned_pdf_bytes(text="SCANNED INVOICE\nInvoice No: SC-1001\nTotal 500.00"):
    """A PDF whose only content is an image of text (forces the OCR path)."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1200, 500), "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 44)
    except OSError:
        font = ImageFont.load_default()
    draw.multiline_text((40, 40), text, fill="black", font=font, spacing=18)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=250)
    page.insert_image(page.rect, stream=buf.getvalue())
    data = doc.tobytes()
    doc.close()
    return data, buf.getvalue()


def upload(name, data, content_type="application/octet-stream"):
    return SimpleUploadedFile(name, data, content_type=content_type)
