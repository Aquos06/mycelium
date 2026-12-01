"""The kinds of note in memory's vault, and how a note may be named. Memory files notes by type and refuses any
other name; Main's `remember` tool offers the same list and checks the same name before it asks."""

from __future__ import annotations

import re
from enum import StrEnum

# a note's name is its file stem: a lowercase slug or CJK, nothing that could leave its folder (no spaces, no /)
NOTE_NAME = re.compile(r"^[a-z0-9\u3040-\u30ff\u4e00-\u9fff][a-z0-9\u3040-\u30ff\u4e00-\u9fff_-]{0,63}$")


class NoteType(StrEnum):
    SELF = "self"  # hansen.md
    PERSON = "person"
    PLACE = "place"
    PROJECT = "project"
    THING = "thing"
    ROUTINE = "routine"
    MODULE = "module"
