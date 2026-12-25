"""Request bodies and replies of the chat domain."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from mycelium_sdk.uploads import ID_RE, PER_MESSAGE

from ..schemas import WebSchema


class ChatIn(WebSchema):
    thread: str = Field(default="web", min_length=1, max_length=120)
    text: str = Field(default="", max_length=8000)
    # ids of files uploaded first (POST /chat/uploads): the message carries what they are, never their bytes
    attachments: list[str] = Field(default_factory=list, max_length=PER_MESSAGE)

    @model_validator(mode="after")
    def _something_said(self) -> ChatIn:
        if not self.text.strip() and not self.attachments:
            raise ValueError("a message or a file is needed")
        if any(not ID_RE.match(a) for a in self.attachments):
            raise ValueError("attachments are the ids POST /chat/uploads returned")
        if len(set(self.attachments)) != len(self.attachments):
            raise ValueError("the same file is attached twice")
        return self


class FeedbackIn(WebSchema):
    ref: str = Field(min_length=1, max_length=200)  # the out.ask id (its `ref`) or an out.say id for a vote
    thread: str = Field(default="web", min_length=1, max_length=120)
    answer: str | None = Field(default=None, max_length=2000)
    vote: int | None = Field(default=None, ge=-1, le=1)

    @model_validator(mode="after")
    def _one_of(self) -> FeedbackIn:
        if self.answer is None and self.vote is None:
            raise ValueError("an answer or a vote is needed")
        return self


class Sent(WebSchema):
    ok: Literal[True] = True
    id: str  # the envelope id the bus saw; Main's reply carries it as `cause`
    thread: str
