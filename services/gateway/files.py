"""Files attached to a message: a request names them (FileBlock), the vendor gets what they are.

A file never travels on the bus: the web gateway keeps what the browser uploads (mycelium_sdk.uploads), a caller
puts the file's id in its message, and here, just before the vendor call, each id becomes the block the vendor
takes:

    a picture    ImageBlock      base64, as Anthropic takes it; providers/openai_compat.py makes it an image_url
    a PDF        DocumentBlock   Anthropic reads it; an OpenAI-shaped vendor is told a PDF was attached, by name
    a text file  TextBlock       its words, between <file name="..."> and </file>
    an Excel, Word or PowerPoint file   the same, with the text the web gateway read it into when it was uploaded

A gateway with no uploads folder refuses the call. A file that is gone (an older message's, shown again by Main,
whose file was since removed) becomes a line saying so, so the model says it too instead of the turn failing.
"""

from __future__ import annotations

import base64

from mycelium_sdk.llm import Base64Source, ChatMessage, DocumentBlock, FileBlock, ImageBlock, TextBlock
from mycelium_sdk.uploads import FileKind, UploadError, Uploads

from .schemas import CompletionRequest


def has_files(req: CompletionRequest) -> bool:
    return any(isinstance(b, FileBlock) for m in req.messages if not isinstance(m.content, str) for b in m.content)


def with_files(req: CompletionRequest, uploads: Uploads | None) -> CompletionRequest:
    """`req` with every FileBlock replaced by the file itself. ValueError when one cannot be read."""
    if not has_files(req):
        return req
    if uploads is None:
        raise ValueError("a file was attached, and this gateway has no uploads folder (GATEWAY_UPLOADS)")
    messages = [
        m
        if isinstance(m.content, str)
        else ChatMessage(
            role=m.role, content=[_block(b, uploads) if isinstance(b, FileBlock) else b for b in m.content]
        )
        for m in req.messages
    ]
    return req.model_copy(update={"messages": messages})


def _block(ref: FileBlock, uploads: Uploads) -> TextBlock | ImageBlock | DocumentBlock:
    try:
        meta, data = uploads.read(ref.id)
        if meta.kind in (FileKind.TEXT, FileKind.OFFICE):
            return TextBlock(text=f'<file name="{meta.name}">\n{uploads.text(ref.id)}\n</file>')
    except UploadError:
        return TextBlock(
            text=f"[The attached file {ref.name or 'that was here'} is not kept any more: it cannot be read.]"
        )
    source = Base64Source(media_type=meta.media_type, data=base64.b64encode(data).decode("ascii"))
    if meta.kind == FileKind.IMAGE:
        return ImageBlock(source=source)
    return DocumentBlock(source=source, title=meta.name)
