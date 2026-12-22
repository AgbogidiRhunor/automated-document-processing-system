import os
import shutil
import tempfile
from contextlib import contextmanager


@contextmanager
def local_copy(document):
    """Yield a local filesystem path for the document's file.

    Uses the real path for local storage; for remote storage (S3, ...) the file
    is copied to a temporary file that is removed afterwards.
    """
    storage = document.file.storage
    try:
        path = storage.path(document.file.name)
    except (NotImplementedError, AttributeError):
        path = None
    if path and os.path.exists(path):
        yield path
        return

    suffix = os.path.splitext(document.file.name)[1]
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    try:
        with document.file.open("rb") as src:
            shutil.copyfileobj(src, tmp)
        tmp.close()
        yield tmp.name
    finally:
        try:
            tmp.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
