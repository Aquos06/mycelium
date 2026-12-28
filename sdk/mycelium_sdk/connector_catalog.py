"""Services whose MCP server is known: picked from a list on the settings page, or named to Main ("connect my
Strava"), with no address to look up.

The list is a YAML file, `services/connectors/catalog/services.yaml`, which says at its top what an entry holds. It
is read from `CONNECTORS_CATALOG` (compose mounts the file's folder into the web gateway and Main) or, with that
unset, from this checkout. It is read again whenever the file changes, so an entry added by hand shows up with no
rebuild. An entry that is not valid is left out and logged; a file that cannot be read at all leaves the list as it
last was, or empty.

A catalog entry is a suggestion and nothing more: adding one goes through the same form, the same checks
(`mycelium_sdk.connectors`) and the same file as an address typed by hand.
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from .connectors import Auth, clean_name, clean_url

log = logging.getLogger("mycelium.connectors")

ENV = "CONNECTORS_CATALOG"
IN_CHECKOUT = Path(__file__).resolve().parents[2] / "services" / "connectors" / "catalog" / "services.yaml"
_OWN_APP = "needs an app you register with {who} yourself: its client id and secret go in Settings > Connectors"


class Known(BaseModel):
    name: str  # the connector's name when added
    title: str
    about: str  # what it is for, in a few words
    group: str
    url: str
    auth: Auth = Auth.OAUTH
    note: str = ""  # what to know before adding it
    ready: bool = True  # False: it lets no app register itself, so it is added with an app registered by hand
    also: list[str] = []  # other names it goes by: jira for atlassian
    # its sign-in names itself by an address on another host than the one its MCP server points to (against
    # RFC 8414): let through for this server only. On the same host it is let through without being listed
    lenient_issuer: bool = False
    # reached by its ordinary API, not an MCP server of its own: the connectors service is the MCP server for it
    # (mycelium_sdk.connector_adapters), and `url` is the API's address
    adapter: str = ""


class Catalog(BaseModel):
    """The file as last read, and what it was read from."""

    path: str = ""
    stamp: tuple[int, int] = (0, 0)  # the file's mtime and size: a change in either is a reason to read again
    entries: tuple[Known, ...] = ()
    names: dict[str, str] = {}  # a name as said, or another it goes by -> the entry's name


_read = Catalog()


def _key(name: str) -> str:
    return "_".join(re.sub(r"[^a-z0-9]+", " ", name.strip().lower()).split())


def where() -> Path:
    return Path(os.environ.get(ENV) or IN_CHECKOUT)


def parse(text: str) -> tuple[Known, ...]:
    """The entries of a catalog file, in its order. One that is not valid, or repeats a name or an address, is left
    out and logged. Raises when the text is not a list of groups at all."""
    groups = yaml.safe_load(text) or []
    if not isinstance(groups, list):
        raise ValueError("a catalog is a list of groups, each with `group` and `services`")
    out: list[Known] = []
    names: set[str] = set()
    urls: set[str] = set()
    for g in groups:
        group = str(g.get("group") or "").strip() if isinstance(g, dict) else ""
        for raw in (g.get("services") or []) if isinstance(g, dict) else []:
            try:
                if not group or not isinstance(raw, dict):
                    raise ValueError("an entry is a mapping under a group that has a name")
                k = Known(**{**raw, "group": group})
                k = k.model_copy(update={"name": clean_name(k.name), "url": clean_url(k.url)})
                if not k.title.strip() or not k.about.strip():
                    raise ValueError("an entry needs a title and what it is for")
                if k.name in names or k.url.rstrip("/") in urls:
                    raise ValueError("its name or address is in the catalog already")
            except (ValidationError, ValueError, TypeError) as e:
                log.warning("catalog entry left out (%r): %s", raw.get("name") if isinstance(raw, dict) else raw, e)
                continue
            if not k.ready and not k.note:
                k = k.model_copy(update={"note": _OWN_APP.format(who=k.title)})
            names.add(k.name)
            urls.add(k.url.rstrip("/"))
            out.append(k)
    return tuple(out)


def _current() -> Catalog:
    global _read
    path = where()
    try:
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        if _read.path != str(path) or _read.stamp != (0, 0):
            log.warning("no catalog of known services at %s: none are offered", path)
            _read = Catalog(path=str(path))
        return _read
    if _read.path == str(path) and _read.stamp == stamp:
        return _read
    try:
        entries = parse(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as e:
        log.warning("the catalog at %s cannot be read, so it stays as it was: %s", path, e)
        kept = _read.entries if _read.path == str(path) else ()
        _read = Catalog(path=str(path), stamp=stamp, entries=kept, names=_read.names if kept else {})
        return _read
    names = {k.name: k.name for k in entries}
    for k in entries:
        for other in k.also:
            names.setdefault(_key(other), k.name)
    _read = Catalog(path=str(path), stamp=stamp, entries=entries, names=names)
    return _read


def catalog() -> tuple[Known, ...]:
    """Every known service, as the file has them now."""
    return _current().entries


def known(name: str) -> Known | None:
    """The catalog's entry for a name as someone would say it: `Strava`, `google calendar`, `jira`."""
    now = _current()
    name = now.names.get(_key(name), "")
    return next((k for k in now.entries if k.name == name), None)


def known_at(url: str) -> Known | None:
    """The entry whose server this address is."""
    at = url.strip().rstrip("/")
    return next((k for k in catalog() if k.url.rstrip("/") == at), None)
