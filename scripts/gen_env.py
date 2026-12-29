#!/usr/bin/env python3
"""Write .env from .env.example with every secret generated: the two bus passwords, the Postgres password, the web
login token and the connectors secret. Nothing else is changed, so the model keys are still yours to add.

    python scripts/gen_env.py            # ./.env.example -> ./.env, refuses when .env exists
    python scripts/gen_env.py --force    # overwrite .env (a running stack keeps its old passwords: `make down` first,
                                         # and Postgres keeps the one its volume was created with)

Only the standard library, so it runs before `make venv`.
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# name -> bytes of randomness (hex doubles it: CONNECTORS_SECRET must be 32 bytes or more as text)
SECRETS = {
    "POSTGRES_PASSWORD": 24,
    "NATS_CORE_PASSWORD": 24,
    "NATS_MODULE_PASSWORD": 24,
    "NATS_PAGES_PASSWORD": 24,
    "WEB_TOKEN": 24,
    "CONNECTORS_SECRET": 32,
}


def fill(example: str, *, uid: int | None = None, gid: int | None = None) -> tuple[str, list[str]]:
    """The .env text for an example, and the names that were generated. Comments and order are kept."""
    out, made = [], []
    for line in example.splitlines():
        name, sep, _ = line.partition("=")
        if sep and name in SECRETS:
            line = f"{name}={secrets.token_hex(SECRETS[name])}"
            made.append(name)
        elif sep and name == "HOST_UID" and uid is not None:
            line = f"HOST_UID={uid}"
        elif sep and name == "HOST_GID" and gid is not None:
            line = f"HOST_GID={gid}"
        out.append(line)
    return "\n".join(out) + "\n", made


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--example", type=Path, default=ROOT / ".env.example")
    ap.add_argument("--out", type=Path, default=ROOT / ".env")
    ap.add_argument("--force", action="store_true", help="overwrite an existing file")
    args = ap.parse_args(argv)

    if args.out.exists() and not args.force:
        print(f"{args.out} exists: leaving it alone (--force overwrites it)", file=sys.stderr)
        return 1
    uid = os.getuid() if hasattr(os, "getuid") else None
    gid = os.getgid() if hasattr(os, "getgid") else None
    text, made = fill(args.example.read_text(), uid=uid, gid=gid)
    missing = sorted(set(SECRETS) - set(made))
    if missing:
        print(f"{args.example} has no line for {', '.join(missing)}", file=sys.stderr)
        return 1
    # created 0600 from the start: the file is never readable by others, not even for a moment
    fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(args.out, 0o600)
    print(f"wrote {args.out} (mode 600) with generated: {', '.join(made)}")
    print(
        "WEB_TOKEN is your login for the app: `grep ^WEB_TOKEN= .env`. Add ANTHROPIC_API_KEY (or another model) next."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
