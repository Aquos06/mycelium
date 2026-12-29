<p align="center">
  <img src="docs/assets/banner.svg" alt="mycelium: a personal assistant that grows its own software" width="100%">
</p>

<p align="center">
  <a href="https://github.com/Aquos06/mycelium/actions/workflows/cd.yml"><img alt="build" src="https://github.com/Aquos06/mycelium/actions/workflows/cd.yml/badge.svg?branch=dev"></a>
  <img alt="status: research" src="https://img.shields.io/badge/status-research-1f8a52">
  <a href="LICENSE"><img alt="license: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-1f8a52"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776ab?logo=python&logoColor=white">
  <img alt="NATS JetStream" src="https://img.shields.io/badge/bus-NATS%20JetStream-27aae1?logo=natsdotio&logoColor=white">
  <img alt="Postgres with pgvector" src="https://img.shields.io/badge/postgres-pgvector-4169e1?logo=postgresql&logoColor=white">
  <img alt="Next.js" src="https://img.shields.io/badge/app-Next.js-000000?logo=nextdotjs&logoColor=white">
</p>

<p align="center">
  <a href="#what-makes-it-different">Why</a> ·
  <a href="#benchmark">Benchmark</a> ·
  <a href="#how-a-module-grows">How it grows</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/VISION.md">Vision</a>
</p>

---

**mycelium** is a personal assistant that grows. It watches what you do, remembers it, and when it
notices something it can't handle yet, it **builds itself a new module**: a small service with its
own data, tests and event hooks, plugged into the same bus as everything else.

Ask it to track your expenses and it doesn't take better notes. It writes an expense tracker,
verifies it in a sealed container, deploys it, and from then on the totals come from a table.

## What makes it different

Assistants today grow by adding *skills*: prompts and tools the model can call. The bet here is that
some needs should become real *software* instead.

<p align="center">
  <img src="docs/assets/compare.svg" alt="The same question answered from notes, and by a grown module" width="100%">
</p>

| | A skill | A mycelium module |
|---|---|---|
| **What grows** | what the model knows | what the system *is* |
| **Runs** | only when the model is called | on its own: schedules, events, all day |
| **Data** | notes the model re-reads | its own tables and volume |
| **Numbers** | recalled, then added up by the model | computed by code |
| **Trust** | taken as written | tests run in a sealed container before it ever starts; the builder never grades itself |
| **Cost of one more** | a longer prompt | code to maintain, so one is built only when it earns its place |

Not every need becomes a module. Software for what must be exact, repeatable or always running;
memory for context and connections; a plain answer for a one-off question. More in
[`docs/VISION.md`](docs/VISION.md).

### It plays to what models are good at today

Ask a model to keep a month of expenses in its head and add them up, and you are using it for the
thing it is worst at: exact recall and arithmetic over a long history. Ask it to *write a small
program with tests*, and you are using it for the thing models and coding agents are strongest at
right now.

mycelium moves the work to that side. The model is used once, to write the module; tests it cannot
grade itself decide whether the module is right; and from then on plain code does the exact part.
Better coding models make better modules, with no change to the host. In the benchmark below, all
four builds passed their sealed tests on the first round, each in under two minutes.

## Benchmark

One scripted month of chat (164 messages: expenses and water logged day by day, a few corrections,
and one change asked for mid-month), then 45 questions with one right number each. The same month
goes to three systems on the same planner. They differ only in the tools Main gets.

**Why these three.** Each arm answers a different question.

- **memory** is the floor: an assistant that only remembers. It shows what you get without software.
- **store** is the control: the module a developer would write by hand, in place before day one. It
  shows what careful human engineering gets you.
- **grown** is ours: nothing written beforehand. It has to notice the need, write the module, pass
  verification and keep its data through two changes, all inside the month.

The hand-written store is the bar to reach, not the thing to beat. A tie means the system got to
where a developer would have put it, without the developer. And a store only exists for needs
somebody thought of in advance; the grown system gets the same result for a need nobody prepared for.

<p align="center">
  <img src="docs/assets/month.svg" alt="Timeline of the simulated month for the grown, store and memory systems" width="100%">
</p>

<p align="center">
  <img src="docs/assets/benchmark.svg" alt="Right answers out of 45: grown 43, store 43, memory 4" width="100%">
</p>

| | grown | store | memory |
|---|---|---|---|
| **Right answers** | **43/45 (96%)** | **43/45 (96%)** | **4/45 (9%)** |
| Modules at the end | expenses v0.3.0, water-log v0.1.0 | store v0.1.0 | none |
| Written beforehand | nothing | the store module | nothing |
| Old data still there after the change | yes | yes | no |
| Minutes for the month | 15 | 12 | 11 |
| Planner cost, USD | 12.90 | 11.47 | 6.95 |

What the run does and does not show:

- **The grown system ties the hand-written one**, with no module written beforehand: four builds
  (two new, two changes), each passing on its first round in under two minutes, with its data kept
  through both changes.
- **The misses are not the same kind.** The grown system's two are the right number with the sum
  written out, which the grading rule rejects. The store's two are wrong numbers.
- **Grown modules are specific, the store is generic.** Asked to be told when a day's spending goes
  over 1000 TWD, only the grown system sent any notice at all: its expenses module was built with
  that rule in it. This run could not score those notices, so it is not in the numbers.
- **Notes alone stay low with a fair setup.** The notes hold every entry with the right day, but
  recall hands Main at most three facts of a note, so a month cannot be added up from them.
- **It is one seed, one run, one model** (Claude Sonnet 5.5 as planner, Claude Code as coder).
  Nothing here is about a local model yet, and the coding agent's own spend is not in the cost row.

Full write-ups: [`docs/bench/`](docs/bench). Reproduce with:

```bash
.venv/bin/python scripts/bench_grow.py --print       # the month, as it would be said
.venv/bin/python scripts/bench_grow_run.py --arms grown,store,memory --planner claude --coder claude_code --max-cost 38
```

Two smaller benchmarks live next to it: `scripts/bench_tools.py` (does the planner call the right
tool, first, with the right arguments) and `scripts/bench_decide.py` (which scorer ranks the right
note first, how fast, at what cost).

## How a module grows

<p align="center">
  <img src="docs/assets/grow.svg" alt="How a module grows: ask, write, verify in a sealed container, deploy, live" width="100%">
</p>

- **A coder writes it.** Ours by default, or a coding agent (`opencode`, `codex`, `aider`,
  `claude_code`), on whichever model the gateway's `coder` slot names.
- **The supervisor verifies it** in a container with no network, no environment and a read-only
  filesystem. The builder never runs what it builds.
- **Changing a module** keeps its data and bumps its version. A system that can only create grows by
  making copies.
- **When a build fails on a spec**, the fix goes into the contract, the template or the builder's
  prompt, never into a hand-written module. That loop is the core experiment.

## Architecture

A small host written by hand once, and modules that are the only part that grows. Everything talks
through events on a bus; a sender does not know who is listening.

<p align="center">
  <img src="docs/assets/architecture.svg" alt="Architecture: inputs and channels around a NATS bus, the hand-written host, and the grown modules" width="100%">
</p>

<details>
<summary><b>Every piece, where it lives and what it does</b></summary>

<br>

| Piece | Where | What it does |
|---|---|---|
| SDK | `sdk/` | `Module` runtime, bus (`NatsBus`, `InMemoryBus`), KV (`NatsKV`, `InMemoryKV`), envelope, manifest validation, subject rules |
| Supervisor | `services/supervisor/` | the only thing with Docker access; validates manifests, builds + runs modules, reconciles on start |
| Tracer | `services/tracer/` | records every bus message into Postgres `events` and every `trace.*` into `traces`; owns the JetStream `EVENTS` stream |
| Memory | `services/memory/` | markdown vault (the truth) + Postgres index (pg_trgm, pgvector) + recall by dates, periods, names, links and, for the vague rest, a decide step (a small scorer picks from the catalogue, recall hops) with embeddings as the fallback; nightly consolidation and rollups; `rpc.memory.*` |
| Gateway | `services/gateway/` | `rpc.llm.complete`, `rpc.llm.embed` and `rpc.llm.decide` behind slots and providers (`providers.yaml`): Claude, OpenAI, Ollama, vLLM, TEI, OpenRouter, Groq, DeepSeek, Mistral, Gemini, xAI or any OpenAI-compatible endpoint; shadow mode, monthly budget, `trace.llm` |
| Main | `services/main/` | on `sense.chat`: recall pack + thread → planner with tools (`remember`, `recall`, `ask_module`, `ask`) → `out.say` / `out.ask` + `trace.plan` |
| Telegram | `services/telegram/` | your phone ↔ `sense.chat` / `out.say`; `out.ask` as buttons, taps back as `sense.feedback` (optional profile) |
| Web | `services/web/` + `frontend/` | the web gateway (FastAPI, `/api/v1`, the bus over one websocket, chat on channel `web`) on `:8080`, and the app (Next.js, ARCHITECTURE §10: home, chat, modules, settings) on `http://localhost:3000` |
| Template | `template/` | what every new module starts from, incl. **`CONTRACT.md`** (the builder's rulebook) |
| Example | `modules/hello/` | reference module: counts chat messages, answers `stats` |
| Builder | `services/builder/` | spec → module: a coder writes it (ours by default, through the gateway's `coder` slot), the supervisor verifies it in a sealed container, then a commit in `grown/` and a deploy; `rpc.build.*` |

**Subjects**

- **Events** go in the JetStream stream (replayable): `sense.*`, `brain.observe`, `mod.<name>.<event>`,
  `sys.*`, `build.*`, `out.*`, `trace.*`
- **Requests** live under `rpc.*` and are deliberately *not* in the stream — otherwise JetStream answers
  them with a PubAck before the real responder does. `rpc.sys.*` supervisor, `rpc.mod.<name>.*` modules,
  `rpc.memory.*` memory, `rpc.llm.*` gateway.

</details>

Design docs: [`VISION.md`](docs/VISION.md) · [`ARCHITECTURE.md`](docs/ARCHITECTURE.md) · [`MEMORY.md`](docs/MEMORY.md)

## Quick start

```bash
make env                        # writes .env with generated passwords and your login token; add ANTHROPIC_API_KEY for the planner and builder
make venv                       # local tools: sdk, pytest, ruff
make up                         # nats, postgres, tracer, supervisor, memory, gateway, main, web gateway, frontend
open http://localhost:3000      # the app: chat, the live bus, modules, settings; it asks for WEB_TOKEN from .env
```

Talk to it, then grow something:

```bash
.venv/bin/python scripts/mctl.py chat "remember that 小美 is moving to Tainan in December"
.venv/bin/python scripts/mctl.py chat "what did 小美 tell me?"
make build-module NAME=expenses SPEC=specs/expenses.md      # follows the build round by round
```

<details>
<summary><b>More commands</b></summary>

<br>

```bash
make backend-dev                # the backend alone, waits until it answers (services/Makefile: dev, down, logs, restart, dev-web for a hot gateway loop)
make frontend-dev               # the app with hot reload on :3000
make deploy-hello               # supervisor builds + starts modules/hello
.venv/bin/python scripts/mctl.py usage                      # gateway spend this month
.venv/bin/python scripts/mctl.py ask hello stats
.venv/bin/python scripts/mctl.py list
.venv/bin/python scripts/mctl.py remember mei "moving to Tainan in December" --type person --alias 小美
.venv/bin/python scripts/mctl.py recall "what did 小美 say about Tainan?"
.venv/bin/python scripts/mctl.py consolidate 2026-10-14                   # (re)run the nightly consolidation for a day
.venv/bin/python scripts/mctl.py rollup 2026-W42                          # (re)write a week or month summary from its days
.venv/bin/python scripts/mctl.py embed                                    # embed notes and summaries that have no vector yet
.venv/bin/python scripts/mctl.py recall "that place with the good shoyu"   # no name, no date: the decide step answers
.venv/bin/python scripts/bench_decide.py --vault tests/fixtures/vault --questions tests/fixtures/bench/decide.yaml --scorer tei=http://localhost:8102 --scorer embed   # which scorer should decide

make build-module NAME=expenses SPEC=specs/expenses.md CODER=opencode
.venv/bin/python scripts/mctl.py coders                     # who can write it now, and what each still needs
.venv/bin/python scripts/mctl.py builds                     # the latest builds
```

</details>

<details>
<summary><b>Models: Claude, a local model, or any other vendor</b></summary>

<br>

Without `ANTHROPIC_API_KEY`, `chat` still works end to end but Main answers that it cannot reach its
model; the message and a `trace.plan` with the error are recorded. To run a local model instead,
`make local` (starts Ollama next to the stack and pulls `qwen2.5:14b`) and set `planner.active: ollama`
in `services/gateway/providers.yaml`; on a GPU box `docker compose --profile gpu up -d vllm` and `vllm`.
Any other vendor is a `kind` (`openai`, `openrouter`, `groq`, `deepseek`, `mistral`, `gemini`, `xai`,
or `openai_compat` with an `endpoint`) plus its key in `.env`.

Our coder uses the gateway's `coder` slot (`CODER_PROVIDER`, vLLM by default, which needs
`--max-model-len 32768`); a coding agent can write a module instead (`opencode`, `codex`, `aider`,
`claude_code`), on that same slot: the model chosen in Settings → Models is the model of whichever
coder writes. The build verifies, commits into `grown/` and deploys on its own.

</details>

<details>
<summary><b>Phone (Telegram)</b></summary>

<br>

Create a bot with @BotFather, put `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` in `.env`,
then `docker compose --profile telegram up -d`.

</details>

## Safety rails

Enforced in code, not just docs. What the system is and is not built to withstand, and how to report a problem:
[`SECURITY.md`](SECURITY.md).

- **No default passwords, no open door.** `make env` generates every secret. Compose refuses to start without the
  database and bus passwords, and the web gateway refuses to start without a login token.

- **One container has Docker.** Only the supervisor mounts the Docker socket. The builder only sees
  `grown/`, `template/` and hello, never runs what it builds, and holds no model keys: the supervisor
  runs a build's tests in a sealed container (no network, no environment, read-only).
- **Modules are offline by default.** They run on an **internal** network (bus only, no internet)
  unless `permissions.network: true`.
- **Acting on the world needs approval.** `permissions.actuation: true` modules refuse to deploy until
  listed in `APPROVED_ACTUATORS`.
- **The manifest is the whole truth.** The SDK raises `ContractViolation` for any subscribe / emit /
  request / interval not declared in it, and manifests can't subscribe to `>`, `rpc.*`, `_INBOX` or
  their own events (loops).
- **Each module is fenced.** Its own volume, memory and CPU limit.

## Status and roadmap

The chatbot core works end to end: bus, event log, supervisor, module SDK + contract, one example
module, the builder, the memory service (markdown vault + index + recall), the model gateway, Main v0
(recall → plan with tools → reply, threads in NATS KV, a trace per answer) and nightly memory
consolidation.

- [x] **Skeleton:** bus, event log, supervisor, module SDK and contract, example module, builder, CI/CD
- [x] **Prove the builder:** a spec becomes a module that deploys without human edits
- [x] **Memory:** markdown vault, index, recall, embeddings, rollups, nightly consolidation
- [ ] **Main:** the chat path, notices, check-ins and asking for a module are in; the gate and state snapshot are next
- [ ] **Growth:** the goals list and proposals, canary → promote / retire, earned autonomy
- [ ] **Perception and devices:** cloud connectors, screen, voice, camera, Home Assistant
- [ ] **Dashboard:** a host shell where modules mount their own panels, plus a trace viewer

<details>
<summary><b>Branches, CI and CD</b></summary>

<br>

```
feature/* ──PR──► dev ──PR──► stage ──PR──► main
                   │           │            │
             development    staging     production (needs approval)
```

- **ci.yml** (every PR): `lint` → `unit` (+ each module's own tests + template smoke) →
  `integration` (real NATS with JetStream + pgvector Postgres) → `e2e` (whole compose stack:
  supervisor builds and runs `hello`, events flow, tracer records them).
- **cd.yml** (every push to dev/stage/main): reruns CI, pushes images to GHCR
  (`ghcr.io/<owner>/<repo>/<image>:<branch>` and `:sha-xxxxxxx`), then deploys to the matching
  environment on your self-hosted runner. The new supervisor reconciles on start, so every running
  module is rebuilt from the new commit.
- dev, staging and production can share one box: everything is namespaced by `STACK`
  (containers, networks, volumes, module images) and ports come from environment variables.

One-time setup after the first push:

```bash
gh auth login
./scripts/setup_github.sh <owner>/<repo>   # branches, protection, environments + their variables
```

then add environment secrets (`POSTGRES_PASSWORD`, `NATS_CORE_PASSWORD` and `WEB_TOKEN` are required),
register a self-hosted runner labelled `mycelium`, and set
`DEPLOY_ENABLED=true`. Until then CD stops after pushing images.

</details>

<details>
<summary><b>Tests</b></summary>

<br>

| Command | Needs | Covers |
|---|---|---|
| `make test-unit` | nothing | SDK, manifest rules, module runtime, supervisor logic (fake Docker), tracer, scaffolding, memory (fixture vault + events, consolidation with a scripted model), gateway (fake providers), Main (scripted planner), Telegram (fake API) |
| `make test-modules` | nothing | every `modules/*/tests` in isolation + a freshly scaffolded template |
| `make test-integration` | NATS + Postgres | real bus, real module over the wire, JetStream stream and KV, registry, tracer, memory index + recall on Postgres |
| `make test-e2e` | `make up` | the deployed system |

</details>

<details>
<summary><b>Repository layout</b></summary>

<br>

```
sdk/                 mycelium_sdk package + module base image Dockerfile
services/            supervisor, tracer, telegram
services/memory/     vault (markdown notes) + index + recall + nightly consolidation; rpc.memory.*: schemas/, index/, events/ like the gateway
services/gateway/    model gateway; rpc.llm.*: schemas/ (config, wire shapes, usage, traces), providers/ (claude, openai_compat), service.py
services/main/       the planner: thread (KV) + recall pack -> tools/ (pydantic args + handler each) -> out.say / out.ask, trace.plan
services/connectors/ outside services as MCP servers; rpc.conn.*: lists their tools, runs the ones that read or were allowed
services/pages/      a page a model wrote is run in a headless browser before you see it; rpc.page.check says what is wrong
template/            new-module template + CONTRACT.md
modules/             hand-written modules (hello, the example every coder is shown)
grown/               grown modules, their own git repo (gitignored; GROWN_DIR)
services/builder/    spec -> module: rounds of coder, checks, sealed verify; then commit and deploy
specs/               needs written as specs (the builder's input)
sdk/mycelium_sdk/db/ SQLAlchemy async engine + Alembic runner; the core tables (events, modules, traces) and their migrations
tests/               unit, integration, e2e
scripts/             mctl (CLI), new_module, test_modules, setup_github
docs/assets/         the README's figures (banner, comparison, benchmark, architecture, how a module grows)
```

</details>

## License

[Apache License 2.0](LICENSE). You may use, change and share it, including commercially, as long as you keep the
licence and notices and say what you changed. It comes with no warranty.

---

<p align="center">
  <sub>A hobby and research project by <a href="https://github.com/Aquos06">@Aquos06</a>. The question it exists to answer: can a system grow its own abilities and still stay small, trustworthy and quiet?</sub>
</p>
