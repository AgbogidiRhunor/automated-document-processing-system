"""Turns a stored file into page-numbered text.

PDFs are handled per page: pages with embedded text use it directly, pages that
are (nearly) empty are treated as scans and sent to OCR. Digital and scanned
pages can therefore be mixed in a single document.
"""
import csv
import io
import logging
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from dataclasses import dataclass, field

from django.conf import settings

from . import ocr
from .text_cleaning import clean_text

logger = logging.getLogger(__name__)


class ProcessingError(Exception):
    """Failure whose message is safe to show to users."""


@dataclass
class PageResult:
    number: int
    text: str = ""
    method: str = "embedded"  # embedded | ocr | none
    ocr_confidence: float | None = None
    ocr_duration: float | None = None
    error: str = ""


@dataclass
class OcrStats:
    pages: int = 0
    duration: float = 0.0
    confidences: list = field(default_factory=list)
    problem_pages: int = 0

    @property
    def used(self):
        return self.pages > 0

    @property
    def mean_confidence(self):
        return sum(self.confidences) / len(self.confidences) if self.confidences else None


def extract_pages(document, path, deadline):
    """Return (pages, OcrStats). `deadline` is a time.monotonic() timestamp."""
    ftype = document.file_type
    stats = OcrStats()
    if ftype == "pdf":
        pages = _pdf(path, deadline, stats)
    elif document.is_image:
        pages = _image(path, deadline, stats)
    elif ftype == "docx":
        pages = [PageResult(1, clean_text(_docx_text(path)), "embedded")]
    elif ftype == "doc":
        pages = [PageResult(1, clean_text(_doc_text(path)), "embedded")]
    elif ftype == "xlsx":
        pages = _xlsx(path)
    elif ftype == "csv":
        pages = [PageResult(1, clean_text(_csv_text(path)), "embedded")]
    elif ftype == "txt":
        pages = [PageResult(1, clean_text(_read_text(path)), "embedded")]
    else:
        raise ProcessingError(f"Unsupported file type: .{ftype}")
    return pages, stats


# ---------------------------------------------------------------- OCR helper
def _ocr_page(render, number, stats, deadline, fallback_text=""):
    """OCR one page with all limits applied. Never raises."""
    method = "embedded" if fallback_text else "none"
    if not settings.OCR_ENABLED:
        stats.problem_pages += 1
        return PageResult(number, fallback_text, method, error="OCR is disabled on this server.")
    if not ocr.is_available():
        stats.problem_pages += 1
        return PageResult(number, fallback_text, method, error="OCR engine (Tesseract) is not installed.")
    if stats.pages >= settings.OCR_MAX_PAGES:
        stats.problem_pages += 1
        return PageResult(number, fallback_text, method,
                          error=f"Skipped: OCR page limit ({settings.OCR_MAX_PAGES}) reached.")
    if time.monotonic() > deadline:
        stats.problem_pages += 1
        return PageResult(number, fallback_text, method, error="Skipped: processing time budget exceeded.")
    try:
        result = ocr.ocr_image(render())
    except Exception as exc:  # noqa: BLE001
        logger.warning("OCR failed on page %s: %s", number, exc)
        stats.problem_pages += 1
        return PageResult(number, fallback_text, method, error=f"OCR failed: {str(exc)[:200]}")
    stats.pages += 1
    stats.duration += result.duration
    text = clean_text(result.text)
    if result.confidence is not None:
        stats.confidences.append(result.confidence)
    if not text:
        stats.problem_pages += 1
        return PageResult(number, fallback_text, method, ocr_confidence=result.confidence,
                          ocr_duration=result.duration, error="No readable text found on this page.")
    if fallback_text and len(fallback_text) > len(text):
        text = fallback_text
    return PageResult(number, text, "ocr", result.confidence, result.duration)


# ---------------------------------------------------------------- PDF / images
def _pdf(path, deadline, stats):
    import pymupdf

    try:
        doc = pymupdf.open(path)
    except Exception:  # noqa: BLE001
        raise ProcessingError("The PDF could not be opened (it may be corrupted).")
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise ProcessingError("The PDF is password-protected.")
        if doc.page_count == 0:
            raise ProcessingError("The PDF has no pages.")
        if doc.page_count > settings.MAX_PDF_PAGES:
            raise ProcessingError(
                f"The PDF has {doc.page_count} pages; the limit is {settings.MAX_PDF_PAGES}."
            )
        pages = []
        for index in range(doc.page_count):
            page = doc[index]
            text = clean_text(page.get_text("text"))
            if len(text) >= settings.MIN_TEXT_CHARS_PER_PAGE:
                pages.append(PageResult(index + 1, text, "embedded"))
                continue
            pages.append(
                _ocr_page(lambda p=page: ocr.render_pdf_page(p), index + 1, stats, deadline, text)
            )
        return pages
    finally:
        doc.close()


def _image(path, deadline, stats):
    from PIL import Image, ImageSequence

    Image.MAX_IMAGE_PIXELS = settings.MAX_IMAGE_PIXELS
    if not settings.OCR_ENABLED:
        raise ProcessingError("OCR is disabled on this server, so images cannot be processed.")
    if not ocr.is_available():
        raise ProcessingError("OCR engine (Tesseract) is not installed on this server.")
    try:
        img = Image.open(path)
        frames = [f.copy() for f in ImageSequence.Iterator(img)][: settings.OCR_MAX_PAGES]
    except Exception:  # noqa: BLE001
        raise ProcessingError("The image could not be read (it may be corrupted).")
    pages = []
    for number, frame in enumerate(frames, start=1):
        pages.append(_ocr_page(lambda f=frame: f, number, stats, deadline))
    return pages


# ---------------------------------------------------------------- office / text
def _guard_zip(path):
    try:
        with zipfile.ZipFile(path) as archive:
            total = sum(i.file_size for i in archive.infolist())
    except zipfile.BadZipFile:
        raise ProcessingError("The file is not a valid Office document.")
    if total > settings.MAX_ZIP_UNCOMPRESSED_MB * 1024 * 1024:
        raise ProcessingError("The document expands to an unsafe size.")


def _docx_text(path):
    import docx

    _guard_zip(path)
    try:
        document = docx.Document(path)
    except Exception:  # noqa: BLE001
        raise ProcessingError("The Word document could not be read.")
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def _doc_text(path):
    """Legacy .doc: antiword (no macro execution) first, then LibreOffice text conversion."""
    if shutil.which("antiword"):
        try:
            out = subprocess.run(["antiword", path], capture_output=True, timeout=60, check=True)
            return out.stdout.decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            logger.warning("antiword failed: %s", exc)
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                subprocess.run(
                    [soffice, "--headless", "--norestore", "--convert-to", "txt:Text",
                     "--outdir", tmp, path],
                    capture_output=True, timeout=120, check=True,
                    env={**os.environ, "HOME": tmp},
                )
                target = os.path.join(tmp, os.path.splitext(os.path.basename(path))[0] + ".txt")
                with open(target, "rb") as handle:
                    return handle.read().decode("utf-8", "replace")
            except Exception as exc:  # noqa: BLE001
                logger.warning("LibreOffice conversion failed: %s", exc)
    raise ProcessingError(
        "Legacy .doc files could not be converted on this server. Please upload a .docx instead."
    )


def _xlsx(path):
    from openpyxl import load_workbook

    _guard_zip(path)
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception:  # noqa: BLE001
        raise ProcessingError("The Excel workbook could not be read.")
    pages = []
    try:
        for number, sheet in enumerate(workbook.worksheets, start=1):
            lines = []
            for row_index, row in enumerate(sheet.iter_rows(values_only=True)):
                if row_index >= settings.MAX_SPREADSHEET_ROWS:
                    lines.append(f"[truncated after {settings.MAX_SPREADSHEET_ROWS} rows]")
                    break
                cells = ["" if v is None else str(v) for v in row]
                if any(cells):
                    lines.append(" | ".join(cells).rstrip(" |"))
            text = clean_text(f"Sheet: {sheet.title}\n" + "\n".join(lines))
            pages.append(PageResult(number, text, "embedded"))
    finally:
        workbook.close()
    return pages or [PageResult(1, "", "none", error="The workbook has no sheets.")]


def _read_text(path):
    with open(path, "rb") as handle:
        raw = handle.read(settings.MAX_STORED_TEXT_CHARS * 2)
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _csv_text(path):
    text = _read_text(path)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    lines = []
    for index, row in enumerate(csv.reader(io.StringIO(text), dialect)):
        if index >= settings.MAX_SPREADSHEET_ROWS:
            lines.append(f"[truncated after {settings.MAX_SPREADSHEET_ROWS} rows]")
            break
        if any(cell.strip() for cell in row):
            lines.append(" | ".join(cell.strip() for cell in row))
    return "\n".join(lines)
