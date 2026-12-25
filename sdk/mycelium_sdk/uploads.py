"""Files attached to a chat message: one folder, shared by the two services that may touch it.

A file is far too big for the bus (one NATS message is 1 MB), so it never travels on it. The web gateway
writes what the browser uploads (POST /api/v1/chat/uploads) on a volume only it and the model gateway mount,
and what goes on the bus is the file's `Attachment`: its id, name, kind and size. The model gateway reads the
bytes when a request names the file (a FileBlock in rpc.llm.complete) and hands the model what its kind is:
a picture, a PDF, or words: a text file's own, or an Excel, Word or PowerPoint file's as the web gateway read
them when it was uploaded (`convert`, its services/web/convert.py: this package parses nothing itself).

    <dir>/<id>         the bytes, as uploaded
    <dir>/<id>.json    its Attachment
    <dir>/<id>.txt     an office file as text (markdown: a table per sheet), cut to what a prompt takes; and a
                       text file that was not UTF-8 (Big5 from Excel on Windows, UTF-16), read into it

What a file is is read from its bytes, never from the name or the browser's Content-Type: a picture is one of
four formats, a PDF starts with %PDF-, an office file is a zip with that format's main part in it, and anything
else must be text (UTF-8, no NUL), so nothing that is not one of the four is kept. An id is random and is the only way to a file; it is checked against
its own shape before it is ever joined to a path.
"""

from __future__ import annotations

import io
import os
import re
import secrets
import zipfile
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

ID_RE = re.compile(r"^[0-9a-f]{32}$")
NAME_MAX = 120
# A picture or a PDF reaches the vendor as base64, a third larger than the file: the limits here are the file's,
# set so that what is sent fits (Anthropic: 5 MB a picture as sent, 32 MB a request).
IMAGE_MAX = 3_750_000  # 5 MB once encoded; the app makes a larger photo smaller before it uploads it
PDF_MAX = 10 * 1024 * 1024
MESSAGE_MAX = 20 * 1024 * 1024  # the pictures and PDFs of one message together: about 27 MB as sent
TEXT_MAX = 256 * 1024  # a text file is read whole into the prompt: about 64k tokens at the very most
OFFICE_MAX = 10 * 1024 * 1024  # the file itself; what the model reads of it is its text, cut to TEXT_MAX
UNZIPPED_MAX = 64 * 1024 * 1024  # an office file is a zip: one that unpacks to more than this is not opened
UPLOAD_MAX = max(IMAGE_MAX, PDF_MAX, TEXT_MAX, OFFICE_MAX)
PER_MESSAGE = 4
PDF_TYPE = "application/pdf"
_OOXML = "application/vnd.openxmlformats-officedocument."
# the part every file of that format has -> (its media type, its extension, what it is called in a sentence)
OFFICE = {
    "xl/workbook.xml": (_OOXML + "spreadsheetml.sheet", ".xlsx", "a spreadsheet"),
    "word/document.xml": (_OOXML + "wordprocessingml.document", ".docx", "a Word document"),
    "ppt/presentation.xml": (_OOXML + "presentationml.presentation", ".pptx", "slides"),
}
CUT = "\n\n[The file goes on: only its first part fits here. Say so if the answer may be further down.]"
ACCEPTED = "a picture (PNG, JPEG, GIF, WebP), a PDF, an Excel, Word or PowerPoint file, or a text file"

#: Reads an office file into text: (name, bytes, media type) -> markdown, or UploadError in words for whoever
#: attached it. The web gateway's (services/web/convert.py); None where office files are not read.
Converter = Callable[[str, bytes, str], str]


class FileKind(StrEnum):
    IMAGE = "image"
    PDF = "pdf"
    TEXT = "text"
    OFFICE = "office"  # .xlsx, .docx, .pptx: kept as uploaded, read by the model as text


class UploadError(ValueError):
    """The file is not one that can be attached, or is not there. Its words are for whoever attached it."""


class Attachment(BaseModel):
    """A stored file as the bus and the app know it. Never its bytes."""

    id: str = Field(pattern=ID_RE.pattern)
    name: str = Field(min_length=1, max_length=NAME_MAX)
    kind: FileKind
    media_type: str
    size: int = Field(ge=1)

    @property
    def what(self) -> str:
        """The file in a sentence: "a picture", "a spreadsheet"."""
        if self.kind == FileKind.OFFICE:
            return next((words for media, _, words in OFFICE.values() if media == self.media_type), "a document")
        return {FileKind.IMAGE: "a picture", FileKind.PDF: "a PDF", FileKind.TEXT: "a text file"}[self.kind]


def clean_name(name: str) -> str:
    """The file's own name, without a folder and without anything a header or a prompt would trip on."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(c for c in base if c.isprintable() and c not in '"<>').strip() or "file"
    if len(base) <= NAME_MAX:
        return base
    stem, dot, ext = base.rpartition(".")
    return f"{stem[: NAME_MAX - len(ext) - 1]}.{ext}" if dot and len(ext) < 12 else base[:NAME_MAX]


def sniff(data: bytes) -> tuple[FileKind, str]:
    """What these bytes are, or UploadError: a picture a model can look at, a PDF, or text."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return FileKind.IMAGE, "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return FileKind.IMAGE, "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return FileKind.IMAGE, "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return FileKind.IMAGE, "image/webp"
    if data.startswith(b"%PDF-"):
        return FileKind.PDF, PDF_TYPE
    if data.startswith(b"PK\x03\x04"):
        return FileKind.OFFICE, _office(data)
    if as_text(data) is not None:
        return FileKind.TEXT, "text/plain"
    raise UploadError(f"only {ACCEPTED} can be attached")


# A text file's encoding is not written in it. UTF-8 is tried first and says so itself (bytes that are not UTF-8
# almost never decode as it); a byte-order mark says UTF-16 (Excel's "Unicode Text"); after that, the code pages a
# file saved by Excel on Windows is likely in here, strictest first: Big5 (Traditional Chinese), then Western.
LEGACY = ("cp950", "cp1252")
_CONTROL = bytes(set(range(32)) - {9, 10, 12, 13})  # what text does not hold: a binary file has plenty


def as_text(data: bytes) -> str | None:
    """The file's words if it is a text file, in whichever encoding it was saved; None if it is not one."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            text = data.decode("utf-16")
        except UnicodeDecodeError:
            return None
        return None if any(ord(c) in _CONTROL for c in text) else text
    if any(c in data for c in _CONTROL):
        return None
    for encoding in ("utf-8-sig", *LEGACY):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def _office(data: bytes) -> str:
    """Which office format this zip is, by the part that format always has. UploadError for any other zip, an
    old-style or password-protected file (neither is a zip of parts), and one that unpacks too large: measured
    by unpacking it, since the sizes a zip states about itself are whatever its writer put there."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
            media_type = next((media for part, (media, _, _) in OFFICE.items() if part in names), None)
            if media_type is None:
                raise UploadError(f"only {ACCEPTED} can be attached")
            unpacked = 0
            for info in z.infolist():
                with z.open(info) as part:
                    while piece := part.read(1024 * 1024):
                        unpacked += len(piece)
                        if unpacked > UNZIPPED_MAX:
                            raise UploadError("this file unpacks to more than can be read here")
    except UploadError:
        raise
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError, RuntimeError):  # RuntimeError: encrypted
        raise UploadError(f"only {ACCEPTED} can be attached") from None
    return media_type


def cut_text(text: str, limit: int = TEXT_MAX) -> str:
    """`text` if it fits in `limit` bytes of UTF-8, else its start up to a line's end, and a line saying it goes on."""
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    kept = raw[: limit - len(CUT.encode())].decode("utf-8", errors="ignore")
    return kept[: kept.rfind("\n") + 1 or len(kept)].rstrip() + CUT


LIMITS = {FileKind.IMAGE: IMAGE_MAX, FileKind.PDF: PDF_MAX, FileKind.TEXT: TEXT_MAX, FileKind.OFFICE: OFFICE_MAX}
WHAT = {
    FileKind.IMAGE: "a picture",
    FileKind.PDF: "a PDF",
    FileKind.TEXT: "a text file",
    FileKind.OFFICE: "an office file",
}


def _mb(n: int) -> str:
    return f"{round(n / 1024 / 1024, 1):g} MB" if n >= 1024 * 1024 else f"{n // 1024} KB"


class Uploads:
    def __init__(self, directory: str | Path, convert: Converter | None = None) -> None:
        self.dir = Path(directory)
        self.convert = convert  # reads an office file into text; only the service that keeps files has one

    def save(self, name: str, data: bytes) -> Attachment:
        """Keep one uploaded file. UploadError when it is empty, too big for what it is, not a kind we take, or
        an office file that cannot be read (then nothing is kept: a file Main could not read is not attached)."""
        if not data:
            raise UploadError("the file is empty")
        kind, media_type = sniff(data)
        if len(data) > LIMITS[kind]:
            raise UploadError(f"{WHAT[kind]} can be {_mb(LIMITS[kind])} at most; this one is {_mb(len(data))}")
        meta = Attachment(
            id=secrets.token_hex(16), name=clean_name(name), kind=kind, media_type=media_type, size=len(data)
        )
        parts = [(self._path(meta.id), data), (self._meta(meta.id), meta.model_dump_json().encode())]
        if kind == FileKind.OFFICE:
            if self.convert is None:
                raise UploadError(f"{meta.what} cannot be read here: only a picture, a PDF or a text file")
            text = self.convert(meta.name, data, media_type).strip()
            if not text:
                raise UploadError(f"nothing could be read in {meta.name}: it looks empty")
            parts.append((self._text(meta.id), cut_text(text).encode("utf-8")))
        elif kind == FileKind.TEXT:
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:  # saved in another encoding: kept as it is, and read once into UTF-8
                parts.append((self._text(meta.id), cut_text(as_text(data) or "").encode("utf-8")))
        self.dir.mkdir(parents=True, exist_ok=True)
        for path, content in parts:
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_bytes(content)
            os.replace(tmp, path)  # a reader never sees half a file
        return meta

    def text(self, file_id: str) -> str:
        """A text or office file's words: what it was read into when it was kept, or the file itself (UTF-8)."""
        try:
            return self._text(file_id).read_text(encoding="utf-8")
        except FileNotFoundError:
            if self.get(file_id).kind != FileKind.TEXT:
                raise UploadError("that file is not here any more") from None
            return self._path(file_id).read_bytes().decode("utf-8", errors="replace")
        except OSError:
            raise UploadError("that file is not here any more") from None

    def delete(self, file_id: str) -> bool:
        """Forget a file (one removed from a message before it was sent). False when there was none."""
        found = False
        for path in (self._path(file_id), self._meta(file_id), self._text(file_id)):
            try:
                path.unlink()
                found = True
            except FileNotFoundError:
                pass
        return found

    def get(self, file_id: str) -> Attachment:
        """What a stored file is. UploadError when there is none by that id."""
        try:
            return Attachment.model_validate_json(self._meta(file_id).read_text(encoding="utf-8"))
        except (OSError, ValidationError):
            raise UploadError("that file is not here any more") from None

    def read(self, file_id: str) -> tuple[Attachment, bytes]:
        meta = self.get(file_id)
        try:
            return meta, self._path(file_id).read_bytes()
        except OSError:
            raise UploadError("that file is not here any more") from None

    def _path(self, file_id: str) -> Path:
        if not ID_RE.match(file_id):  # before it is part of any path
            raise UploadError("that file is not here any more")
        return self.dir / file_id

    def _meta(self, file_id: str) -> Path:
        return self._path(file_id).with_name(file_id + ".json")

    def _text(self, file_id: str) -> Path:
        return self._path(file_id).with_name(file_id + ".txt")
