"""Upload validation. Uploaded files are untrusted input: extension, size,
real content type (magic bytes), archive sanity and page limits are checked
before anything is stored. Nothing here executes content from the file."""
import os
import re
import shutil
import zipfile

from django.conf import settings

ALLOWED_EXTENSIONS = {
    "pdf", "docx", "doc", "xlsx", "csv", "txt",
    "png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp",
}

_TEXT_MIME_OK = ("text/",)
_ALLOWED_MIMES = {
    "pdf": {"application/pdf"},
    "docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip", "application/octet-stream",
    },
    "xlsx": {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/zip", "application/octet-stream",
    },
    "doc": {
        "application/msword", "application/x-ole-storage", "application/CDFV2",
        "application/vnd.ms-office", "application/octet-stream",
    },
    "png": {"image/png"},
    "jpg": {"image/jpeg"}, "jpeg": {"image/jpeg"},
    "tif": {"image/tiff"}, "tiff": {"image/tiff"},
    "bmp": {"image/bmp", "image/x-ms-bmp"},
    "webp": {"image/webp"},
}
_PIL_FORMATS = {
    "png": {"PNG"}, "jpg": {"JPEG"}, "jpeg": {"JPEG"}, "tif": {"TIFF"},
    "tiff": {"TIFF"}, "bmp": {"BMP"}, "webp": {"WEBP"},
}


class UploadValidationError(Exception):
    """Message is safe to show to the user."""


def sanitize_filename(name):
    name = os.path.basename((name or "").replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    stem, ext = os.path.splitext(name)
    stem = stem[: 255 - len(ext)] or "document"
    return f"{stem}{ext}"


def get_extension(name):
    return os.path.splitext(name)[1].lower().lstrip(".")


def doc_converter_available():
    return bool(shutil.which("antiword") or shutil.which("soffice") or shutil.which("libreoffice"))


def _sniff_mime(head, ext):
    """Signature-based fallback when python-magic / libmagic is unavailable."""
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/tiff"
    if head.startswith(b"BM"):
        return "image/bmp"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"PK\x03\x04"):
        return "application/zip"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "application/msword"
    if b"\x00" not in head:
        return "text/plain"
    return "application/octet-stream"


def detect_mime(head, ext):
    try:
        import magic

        return magic.from_buffer(head, mime=True)
    except Exception:  # noqa: BLE001  (ImportError, or libmagic missing)
        return _sniff_mime(head, ext)


def _check_ooxml(uploaded, required_name, label):
    uploaded.seek(0)
    try:
        with zipfile.ZipFile(uploaded) as archive:
            infos = archive.infolist()
            if len(infos) > 5000:
                raise UploadValidationError(f"This {label} file contains too many parts.")
            total = sum(i.file_size for i in infos)
            if total > settings.MAX_ZIP_UNCOMPRESSED_MB * 1024 * 1024:
                raise UploadValidationError(f"This {label} file expands to an unsafe size.")
            names = {i.filename for i in infos}
    except zipfile.BadZipFile:
        raise UploadValidationError(f"This file is not a valid {label} document.")
    finally:
        uploaded.seek(0)
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        raise UploadValidationError("Documents containing macros are not accepted.")
    if required_name not in names:
        raise UploadValidationError(f"This file is not a valid {label} document.")


def _check_image(uploaded, ext):
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = settings.MAX_IMAGE_PIXELS
    uploaded.seek(0)
    try:
        with Image.open(uploaded) as img:
            fmt = img.format
            width, height = img.size
            img.verify()
    except Image.DecompressionBombError:
        raise UploadValidationError("This image is too large to process safely.")
    except Exception:  # noqa: BLE001
        raise UploadValidationError("This image file is corrupted or unreadable.")
    finally:
        uploaded.seek(0)
    if fmt not in _PIL_FORMATS.get(ext, set()):
        raise UploadValidationError("The file content does not match its extension.")
    if width * height > settings.MAX_IMAGE_PIXELS:
        raise UploadValidationError("This image is too large to process safely.")


def _check_pdf(uploaded):
    import pymupdf

    uploaded.seek(0)
    data = uploaded.read()
    uploaded.seek(0)
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:  # noqa: BLE001
        raise UploadValidationError("This PDF is corrupted or unreadable.")
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise UploadValidationError("Password-protected PDFs are not supported.")
        pages = doc.page_count
    finally:
        doc.close()
    if pages < 1:
        raise UploadValidationError("This PDF has no pages.")
    if pages > settings.MAX_PDF_PAGES:
        raise UploadValidationError(
            f"This PDF has {pages} pages; the limit is {settings.MAX_PDF_PAGES}."
        )
    return pages


def validate_upload(uploaded):
    """Validate an UploadedFile. Returns dict(filename, ext, mime, size, pages).

    Raises UploadValidationError with a user-presentable message."""
    filename = sanitize_filename(uploaded.name)
    ext = get_extension(filename)
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise UploadValidationError(f"“.{ext or '?'}” files are not supported. Allowed: {allowed}.")
    size = uploaded.size or 0
    if size <= 0:
        raise UploadValidationError("The file is empty.")
    if size > settings.MAX_UPLOAD_SIZE:
        raise UploadValidationError(
            f"The file is larger than the {settings.MAX_UPLOAD_SIZE_MB} MB limit."
        )

    uploaded.seek(0)
    head = uploaded.read(8192)
    uploaded.seek(0)
    mime = detect_mime(head, ext)

    if ext in ("txt", "csv"):
        if not mime.startswith(_TEXT_MIME_OK) and mime not in ("application/csv", "application/json"):
            raise UploadValidationError("The file content does not look like plain text.")
        if b"\x00" in head:
            raise UploadValidationError("The file content does not look like plain text.")
        mime = "text/csv" if ext == "csv" else "text/plain"
    elif mime not in _ALLOWED_MIMES[ext]:
        raise UploadValidationError("The file content does not match its extension.")

    pages = 0
    if ext == "pdf":
        pages = _check_pdf(uploaded)
    elif ext == "docx":
        _check_ooxml(uploaded, "word/document.xml", "Word")
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif ext == "xlsx":
        _check_ooxml(uploaded, "xl/workbook.xml", "Excel")
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif ext == "doc":
        if not head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            raise UploadValidationError("This file is not a valid legacy Word document.")
        if not doc_converter_available():
            raise UploadValidationError(
                "Legacy .doc files need antiword or LibreOffice on the server. "
                "Please save the document as .docx and upload it again."
            )
        mime = "application/msword"
    elif ext in _PIL_FORMATS:
        _check_image(uploaded, ext)

    return {"filename": filename, "ext": ext, "mime": mime, "size": size, "pages": pages}
