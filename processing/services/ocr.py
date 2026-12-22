"""OCR via Tesseract (pytesseract). Expensive: only ever called from Celery tasks."""
import logging
import time
from dataclasses import dataclass
from functools import lru_cache

from django.conf import settings

logger = logging.getLogger(__name__)


@dataclass
class OcrResult:
    text: str
    confidence: float | None
    duration: float


def _configure():
    import pytesseract
    from PIL import Image

    if settings.TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_CMD
    Image.MAX_IMAGE_PIXELS = settings.MAX_IMAGE_PIXELS
    return pytesseract


@lru_cache(maxsize=1)
def is_available():
    try:
        _configure().get_tesseract_version()
        return True
    except Exception:  # noqa: BLE001
        logger.warning("Tesseract OCR is not available on this server.")
        return False


def _preprocess(image):
    from PIL import ImageOps

    image = ImageOps.exif_transpose(image)
    image = image.convert("L")
    image = ImageOps.autocontrast(image)
    if max(image.size) < 1000:  # tiny images OCR poorly
        image = image.resize((image.width * 2, image.height * 2))
    return image


def ocr_image(image):
    """Run OCR on a PIL image. Raises on engine failure/timeouts."""
    pytesseract = _configure()
    started = time.monotonic()
    prepared = _preprocess(image)
    data = pytesseract.image_to_data(
        prepared,
        lang=settings.OCR_LANGUAGE,
        timeout=settings.OCR_PAGE_TIMEOUT,
        output_type=pytesseract.Output.DICT,
    )
    lines, confidences = {}, []
    for i, word in enumerate(data["text"]):
        word = (word or "").strip()
        if not word:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1
        if conf >= 0:
            confidences.append(conf)
    text = "\n".join(" ".join(words) for words in lines.values())
    mean = sum(confidences) / len(confidences) if confidences else None
    return OcrResult(text=text, confidence=mean, duration=time.monotonic() - started)


def render_pdf_page(page):
    """Rasterize a PyMuPDF page to a PIL image, lowering DPI for huge pages."""
    import pymupdf
    from PIL import Image

    dpi = settings.OCR_DPI
    rect = page.rect
    while dpi > 72 and (rect.width / 72 * dpi) * (rect.height / 72 * dpi) > settings.MAX_IMAGE_PIXELS:
        dpi = int(dpi * 0.75)
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
