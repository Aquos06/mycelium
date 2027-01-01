"""What every coder is told, whichever it is: the contract, the SDK in a page, a working module, the spec.

The contract is template/CONTRACT.md, the same file a module folder carries; the example is hello, the
hand-written module (its code and its tests). A coder that reads only this brief has everything it needs.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

SDK = """\
## The SDK in a page (`from mycelium_sdk import Module`)

```python
def build(**kwargs) -> Module:            # keep this shape: tests call build(manifest_path=..., bus=..., data_dir=...)
    mod = Module(**kwargs)
    mod.data_dir                          # Path: your folder, kept across restarts; put SQLite here
    mod.now(), mod.today()                # datetime / date in the user's time zone

    @mod.on("sense.chat")                 # an event; msg.data is a dict
    async def on_chat(msg): ...

    @mod.on_request("summary")            # answers rpc.mod.<name>.summary (described under `requests`); return a
                                          # dict, raise ValueError for bad input
    async def summary(data: dict) -> dict: ...

    @mod.every(3600)                      # every N seconds (declared under hooks.interval_seconds)
    async def hourly(): ...

    @mod.at("21:00")                      # every day at 21:00 in the user's zone (declared under hooks.daily)
    async def evening(): ...

    await mod.emit("expense.logged", {...})                           # publishes mod.<name>.expense.logged
    await mod.observe("expense_added", "Added 350 for dinner.", {...})   # info: for the record, nobody is told
    await mod.observe("budget_passed", "NT$31,200 spent in November, over your NT$30,000 budget.",
                      {"spent": 31200, "budget": 30000, "month": "2026-11"}, severity="notice", once="2026-11")
    # notice/alert only for what the spec asks (CONTRACT.md 6); `once` = the same news (a period, an entry): Main
    # tells it once, so observe it each time it is true. alert: interrupts now; never for money, goals or routine
    return mod

if __name__ == "__main__":
    build().run()
```

In tests: `bus = InMemoryBus()`, `mod = build(manifest_path=ROOT / "manifest.yaml", bus=bus, data_dir=tmp_path)`,
`await mod.start()`, then `await bus.publish("sense.chat", {"text": "dinner 350"})`,
`reply = await bus.request("rpc.mod.<name>.summary", {})` (the SDK adds `"ok": True`, or gives
`{"ok": False, "error": ...}` when the handler raised), `bus.events("mod.<name>.expense.logged")` lists
`(subject, data)` pairs (`bus.events("brain.observe")`: what was observed), `await mod.run_at("21:00")` runs a
daily time's handlers now, and `await mod.stop()` at the end. Use `Module(..., tz="Asia/Taipei")` when a test
depends on the day. asyncio mode is auto: `async def test_...` needs no decorator.
"""

RULES = """\
## The rules of this build

- Standard library only: no packages to install.
- You may write only `manifest.yaml`, `app/<x>.py` (app/main.py is the entry point) and `tests/test_<x>.py`.
  Dockerfile, requirements.txt, CONTRACT.md, pytest.ini, tests/conftest.py, SPEC.md and tests/test_contract.py
  are the builder's and are put back after you.
- The builder sets the manifest's name, version, permissions and resources: no actuation, and no network unless
  Hansen approved it for this module (then the task below has a part "This module may reach the internet").
- Every request is described in manifest.yaml: `description`, `params` and `returns`, each field `name: type`
  (`optional <type>` when it may be left out), and `writes: true` on one that changes the data or `writes: false`
  on one that only reads. Main calls the module from these alone; the build fails without a description.
- Declare two to four `views` in manifest.yaml (CONTRACT.md): how Hansen sees the data on the module's page and in
  the chat. Each reads with a request that only reads, takes only the args that request takes, and its `path` is a
  field that request returns; the build fails on one that does not fit.
- Not allowed in the code: subprocess, socket, http/urllib and other network libraries (unless the task below says
  this module may reach the internet: then `urllib.request`, and still nothing else), raw nats, the module's
  `.bus`, eval/exec, dynamic imports. A module talks to the rest of the system only through `mod`.
- tests/test_contract.py (the builder's) checks that the module starts, answers health, answers every
  declared request with a reply instead of hanging, and survives a chat message that is not for it.
- Tests run in a container with no network and nothing in the environment but TZ.
"""


NETWORK = """\
## This module may reach the internet

Hansen approved it on the module's card: SPEC.md says what it reads out there. The builder sets
`permissions.network: true`. For this module:

- Use `urllib.request` from the standard library (with `json`) and nothing else: no packages. Every call has a
  `timeout` of 10 seconds or less and runs off the event loop (`await asyncio.to_thread(fetch_json, url)`), so a
  slow site never stops the module answering.
- Only read (GET), only from what SPEC.md names, and send nothing of Hansen's beyond what the lookup needs (a
  ticker, a city). No key, login or token in the code: a module cannot hold one yet.
- A site that is down, slow, rate-limited or answers something else is an ordinary day: catch it, keep the last
  good data with the time it is from, say so in the reply (`as_of`, and `stale: true` when the last try failed),
  and try again at the next hook. Never crash and never retry in a tight loop.
- It works from its hooks and its requests: `@mod.every(seconds)` is its loop (declare it under
  `hooks.interval_seconds`; as often as SPEC.md asks, and no site more often than once a minute), `@mod.at("HH:MM")`
  for a time of day. It subscribes to nothing: the build fails on a module that reaches the internet and also
  listens to events, so that nothing said in the chat can leave through it.
- Keep what it fetched in SQLite in `mod.data_dir`, and answer requests from there at once: a request never waits
  for a site.
- When it finds what SPEC.md says Hansen wants to hear about (a signal, a level crossed), `mod.observe(...,
  severity="notice", once=<what makes it the same news>)`, as CONTRACT.md 6 says.
- Keep the fetching in one small function the rest calls (`fetch_json(url) -> dict`), passed in or replaced in
  tests: tests run with no network, so each test gives it a saved sample of the real answer, and one test makes it
  raise and checks the module carries on.
"""

NETWORK_AGENT = """\
You can reach the internet while you work here. Before you write the parser, call the real endpoint once
(`python -c` with urllib) and read what it answers: the field names, the units, the time zone of its times, what
an unknown symbol gives. Put a cut-down copy of a real answer in the tests as the sample. Fetch only from the
source SPEC.md names: Hansen read it on the card, so never swap in another site. If it does not answer, wants a
key or lacks the data, write the module for it as SPEC.md describes it anyway, and start the manifest's `purpose`
with "Not checked against the live source: <why>." so that it is seen."""


class Brief(BaseModel):
    contract: str
    example_manifest: str
    example_code: str
    example_tests: str

    @classmethod
    def load(cls, template: Path, example: Path) -> Brief:
        tests = sorted((example / "tests").glob("test_*.py"))
        return cls(
            contract=(template / "CONTRACT.md").read_text(),
            example_manifest=(example / "manifest.yaml").read_text(),
            example_code=(example / "app" / "main.py").read_text(),
            example_tests="\n\n".join(p.read_text() for p in tests),
        )

    def text(self) -> str:
        """The part of every prompt that never changes within a build (a local model's prefix cache keeps it)."""
        return "\n\n".join(
            [
                self.contract.strip(),
                SDK.strip(),
                RULES.strip(),
                "## A module that works: hello\n\n"
                f"manifest.yaml\n```yaml\n{self.example_manifest.strip()}\n```\n\n"
                f"app/main.py\n```python\n{self.example_code.strip()}\n```\n\n"
                f"tests/test_hello.py\n```python\n{self.example_tests.strip()}\n```",
            ]
        )


def coder_test_file(name: str) -> str:
    """The coder's own test file: tests/test_<name>.py, with a hyphen as an underscore."""
    return f"tests/test_{name.replace('-', '_')}.py"


KEEP_DATA = """\
It is running now with Hansen's data in its data folder (`mod.data_dir`), and the new version starts on that same
data: keep it readable. Keep the tables and files the module has and the meaning of their columns; add what the
change needs (`CREATE TABLE IF NOT EXISTS`, `ALTER TABLE ... ADD COLUMN` when the column is missing, a default for
the old rows), and never drop, rename or recreate a table or a file. Keep every request it answers unless the change
says otherwise; a request may take new optional fields. Update its description in manifest.yaml when it changes.
Before it replaces the version that runs now, both are tried on a copy of that data: the requests the module was
really sent, then each of its hooks once. A request the old version answered that the new one cannot, or a hook that
fails, fails the round."""

UPGRADE_TEST = (
    "Add tests for the change, and one that writes a data folder the way the old code did (its tables, a row or two), "
    "starts the new module on it and checks the old entries still read."
)


def spec_text(name: str, spec: str, change: bool = False, network: bool = False) -> str:
    """The task: the spec, and for a module approved for the internet how it may use it (NETWORK)."""
    net = f"\n\n{NETWORK.strip()}" if network else ""
    if change:
        return (
            f"## The module to change: `{name}`\n\nSPEC.md, what Hansen approved and each change since, oldest "
            f"first; the last section is the change this build makes:\n\n{spec.strip()}{net}"
        )
    return f"## The module to write: `{name}`\n\nSPEC.md, what Hansen approved:\n\n{spec.strip()}{net}"


def files_text(files: dict[str, str]) -> str:
    if not files:
        return "(no files yet)"
    return "\n\n".join(f"{rel}\n```{_lang(rel)}\n{text.rstrip()}\n```" for rel, text in files.items())


def _lang(rel: str) -> str:
    return "python" if rel.endswith(".py") else "yaml" if rel.endswith((".yaml", ".yml")) else ""
