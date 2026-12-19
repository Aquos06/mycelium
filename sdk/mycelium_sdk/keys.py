"""Model keys set from the settings page: one small file, shared by the two services that may touch it.

The web gateway writes it (PUT /api/v1/keys/{env}) and the model gateway reads it, on a volume only those
two mount. A key never travels on the bus: the web gateway only tells the model gateway to read the file
again (rpc.llm.keys.reload, an empty message). A key here wins over the same name in the environment
(.env), because it is the one typed last.

    {"keys": {"ANTHROPIC_API_KEY": "sk-..."}}

Written whole to a temporary file and renamed over the old one, mode 0600, so a reader never sees half a
file and nobody but the service's own user can read it.
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

KEY_NAME_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]{0,63}$"
)  # any environment variable's name: providers.yaml may name its own
KEY_MAX = 512

log = logging.getLogger("mycelium.keys")


class KeyFileError(RuntimeError):
    """The file is there and cannot be read as ours, or cannot be written. Never carries its contents."""


class StoredKeys(BaseModel):
    keys: dict[str, str] = Field(default_factory=dict)


def clean_key(value: str) -> str:
    """The key as it will be sent to the vendor, or ValueError. The message never repeats the value."""
    value = value.strip()
    if not value:
        raise ValueError("the key is empty")
    if len(value) > KEY_MAX:
        raise ValueError(f"the key is longer than {KEY_MAX} characters")
    if not value.isascii() or not value.isprintable() or " " in value:
        raise ValueError("the key has a space, a line break or a character no API key has")
    return value


class KeyFile:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> dict[str, str]:
        """Every stored key by its env name. No file is no keys; a file that is there and is not ours, or cannot
        be read, is KeyFileError: whoever writes next must not replace it with less than it held."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeDecodeError) as e:
            raise KeyFileError(f"the keys file cannot be read ({type(e).__name__})") from None
        try:
            return dict(StoredKeys.model_validate_json(text).keys)
        except ValidationError:
            raise KeyFileError(
                "the keys file is not in the shape this page writes"
            ) from None  # no `from e`: it quotes input

    def read(self) -> dict[str, str]:
        """`load` for a reader that must keep running (the gateway): a file it cannot use is no keys, and a warning."""
        try:
            return self.load()
        except KeyFileError as e:
            log.warning("%s: %s; using the environment's keys only", self.path, e)
            return {}

    def set(self, name: str, value: str) -> None:
        if not KEY_NAME_RE.match(name):
            raise ValueError(f"not a key's name: {name!r}")
        keys = self.load()
        keys[name] = clean_key(value)
        self.write(keys)

    def remove(self, name: str) -> bool:
        """Forget one key. False when it was not stored."""
        keys = self.load()
        if name not in keys:
            return False
        del keys[name]
        self.write(keys)
        return True

    def write(self, keys: dict[str, str]) -> None:
        """Replace the whole file (also how a change that did not take is put back)."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(StoredKeys(keys=keys).model_dump_json())
            os.chmod(tmp, 0o600)  # the mode above is ignored when the file was already there
            os.replace(tmp, self.path)
        except OSError as e:
            raise KeyFileError(f"the keys file cannot be written ({type(e).__name__})") from None
