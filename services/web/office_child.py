"""The process that reads one office file: `python office_child.py .xlsx < file > markdown`.

Its own process so that a workbook of a few million cells takes this one down and not the web gateway: the parent
(convert.py) gives it a time limit, and it gives itself a memory limit before it opens anything. It imports
nothing of ours. Exit 0 with the markdown on stdout, or non-zero.

    .xlsx   a table per sheet under "## Sheet: <name>"; a hidden sheet is read too and marked as hidden
    .docx   headings, paragraphs, lists, tables
    .pptx   slide after slide, with the speaker notes
"""

from __future__ import annotations

import io
import sys

MEMORY = 1536 * 1024 * 1024  # bytes of address space; openpyxl builds the whole workbook in memory


def limit_memory() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    except (ImportError, ValueError, OSError):
        pass  # not Linux (a Mac's dev run): the parent's time limit still holds


def sheets(data: bytes) -> list[tuple[str, bool]]:
    """(name, hidden) per sheet, in the workbook's order; [] when they cannot be listed."""
    try:
        from openpyxl import load_workbook

        book = load_workbook(io.BytesIO(data), read_only=True)
        try:
            return [(s.title, s.sheet_state != "visible") for s in book.worksheets]
        finally:
            book.close()
    except Exception:
        return []


def main(ext: str) -> int:
    limit_memory()
    data = sys.stdin.buffer.read()
    from docling.datamodel.base_models import DocumentStream, InputFormat
    from docling.document_converter import DocumentConverter
    from docling_core.types.doc import ContentLayer

    everything = set(ContentLayer)  # a hidden sheet and a slide's notes are on layers the default leaves out
    converter = DocumentConverter(allowed_formats=[InputFormat.XLSX, InputFormat.DOCX, InputFormat.PPTX])
    doc = converter.convert(DocumentStream(name="file" + ext, stream=io.BytesIO(data))).document
    if ext != ".xlsx":
        text = doc.export_to_markdown(included_content_layers=everything)
    else:
        pages, named = sorted(doc.pages), sheets(data)
        parts = []
        for i, page in enumerate(pages):
            name, hidden = named[i] if len(named) == len(pages) else (str(i + 1), False)
            body = doc.export_to_markdown(page_no=page, included_content_layers=everything).strip()
            parts.append(f"## Sheet: {name}{' (hidden)' if hidden else ''}\n\n{body or '(empty)'}")
        text = "\n\n".join(parts)
    sys.stdout.buffer.write(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
