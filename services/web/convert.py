"""An Excel, Word or PowerPoint file as text a model can read: docling's office backends, to markdown.

    .xlsx   a table per sheet, under the sheet's name; a formula as the value Excel last computed for it
    .docx   its headings, paragraphs, lists and tables
    .pptx   a slide after another: its title, what is on it, its notes

Run once, when the file is uploaded (mycelium_sdk.uploads keeps the text beside the file), so a file that
cannot be read is refused then, in words, and never attached. Each file is read in a process of its own
(office_child.py), TIMEOUT seconds at most and with a memory limit it sets itself: a workbook that is too much
ends that process, not this gateway, and two at a time at most. Only docling's office formats are installed
(`docling-slim[format-office]`: openpyxl, python-docx, python-pptx; no PDF pipeline, no models, no torch).
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
from pathlib import Path

from mycelium_sdk.uploads import OFFICE, TEXT_MAX, UploadError

log = logging.getLogger("mycelium.web.convert")

CHILD = Path(__file__).with_name("office_child.py")
TIMEOUT = 60.0  # seconds one file may take
EXTENSION = {media: ext for media, ext, _ in OFFICE.values()}
_slots = threading.BoundedSemaphore(2)  # uploads are converted in threads: the rest wait their turn


def office_text(name: str, data: bytes, media_type: str, timeout: float = TIMEOUT) -> str:
    """The file as markdown. UploadError when it cannot be opened (damaged, protected with a password) or is
    more than can be read in the time and memory one file gets."""
    ext = EXTENSION[media_type]
    with _slots:
        try:
            # what it is was read from the bytes: the child is told that, whatever the file was called
            done = subprocess.run([sys.executable, str(CHILD), ext], input=data, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            log.warning("gave up reading %s (%s) after %gs", name, ext, timeout)
            raise UploadError(f"{name} is too large to read: it took more than {timeout:g} seconds") from None
    if done.returncode != 0:
        last = done.stderr.decode("utf-8", errors="replace").strip().splitlines()[-1:] or [""]
        log.warning("could not read %s (%s): exit %s: %s", name, ext, done.returncode, last[0][:200])
        if "No module named" in last[0]:
            raise UploadError("office files cannot be read here: the web gateway was built without docling")
        if done.returncode < 0 or "MemoryError" in last[0]:
            raise UploadError(f"{name} is too large to read here")
        raise UploadError(f"{name} could not be opened: it may be damaged or protected with a password")
    # more than is kept anyway is not decoded whole: the store cuts it at a line
    return done.stdout[: 4 * TEXT_MAX].decode("utf-8", errors="ignore")
