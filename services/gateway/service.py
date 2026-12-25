"""The gateway on the bus.

    rpc.llm.complete   CompletionRequest -> {"ok": true, **CompletionReply}
    rpc.llm.embed      EmbedRequest      -> {"ok": true, **EmbedReply}
    rpc.llm.decide     DecideRequest     -> {"ok": true, **DecideReply}
    rpc.llm.usage      {}                -> {"ok": true, **UsageReply}
    rpc.llm.config     {}                -> {"ok": true, **ConfigReply}
    rpc.llm.keys.reload {}               -> {"ok": true, **ConfigReply}   read the keys file again
    rpc.llm.models     ModelsRequest     -> {"ok": true, **ModelsReply}    the vendor's own list, asked live
    rpc.llm.config.set ConfigChange      -> {"ok": true, **ConfigReply}    who answers a slot, on which model

providers.yaml is the seed. What Settings chooses (rpc.llm.config.set) is kept in KV under `config/choices` and
laid over the seed at start; an embed slot takes no choice, because the index holds one model's vectors.

Every call publishes an LlmTrace on trace.llm (metadata and cost, never the content: Main's
trace.plan has the content). A slot with a shadow provider runs it after replying: the shadow call
is billed and traced like any other (rule 7 has no exceptions), then compared in a ShadowTrace on
trace.llm.shadow. Over the monthly budget, every call fails fast with ok=false: callers go log-only.
Requests carry the caller's `timeout`; the gateway cancels the vendor call before the caller gives up,
so nothing is billed for a reply nobody receives. Each request runs as its own task, so a slow local
model never queues the cloud calls behind it.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError

from mycelium_sdk import KV, Bus, Message, validation_message
from mycelium_sdk.keys import KeyFile
from mycelium_sdk.uploads import Uploads

from .files import with_files
from .prices import known_price
from .providers import ProviderError, build_provider
from .providers.base import StreamSink
from .schemas import (
    Choices,
    CompletionReply,
    CompletionRequest,
    CompletionResult,
    ConfigChange,
    ConfigReply,
    DecideReply,
    DecideRequest,
    EmbedReply,
    EmbedRequest,
    GatewayConfig,
    KeySource,
    KeyState,
    LlmTrace,
    ModelChoice,
    ModelInfo,
    ModelsReply,
    ModelsRequest,
    ProviderConfig,
    ProviderInfo,
    ShadowResult,
    ShadowSide,
    ShadowTrace,
    SlotChoice,
    SlotConfig,
    SlotInfo,
    SlotTask,
    Usage,
    UsageRecord,
    UsageReply,
)
from .stream import TextStreamer

log = logging.getLogger("mycelium.gateway")

AnyRequest = CompletionRequest | EmbedRequest | DecideRequest

CHOICES_KEY = "config/choices"
MODELS_TIMEOUT = 20.0  # a vendor's model list is one small GET; past this the page says so and keeps the current model
EMBED_LOCKED = (
    "memory's vectors all come from one model, so this slot is not changed here: "
    "set EMBED_PROVIDER or providers.yaml and restart"
)


class BudgetExceeded(RuntimeError):
    pass


def _adopt_client(old: Any, new: Any) -> None:
    """Hand the replaced provider's open HTTP client to its successor (same vendor, same key), so a model
    change opens no second connection pool and calls still out on the old provider keep theirs."""
    for attr in ("_http", "_client"):
        if getattr(old, attr, None) is not None and hasattr(new, attr) and getattr(new, attr) is None:
            setattr(new, attr, getattr(old, attr))
    if hasattr(old, "inner") and hasattr(new, "inner"):  # a decide slot's chat model, wrapped
        _adopt_client(old.inner, new.inner)


def _ms(t0: float) -> int:
    return int((time.monotonic() - t0) * 1000)


class GatewayService:
    def __init__(
        self,
        bus: Bus,
        config: GatewayConfig,
        kv: KV,
        providers: Mapping[tuple[str, str], Any] | None = None,
        env: Mapping[str, str] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        keys: KeyFile | None = None,
        build: Callable[..., Any] = build_provider,
        uploads: Uploads | None = None,
    ) -> None:
        self.bus = bus
        self.seed = config.model_copy(deep=True)  # providers.yaml as loaded: what a choice is measured against
        self.config = config
        self.choices = Choices()
        self._build = build
        self._listed: dict[tuple[str, str], dict[str, ModelInfo]] = {}  # the last list per provider, for its prices
        self._config_lock = asyncio.Lock()
        self.kv = kv
        self.now = now
        self.keys = keys  # keys set from the settings page; they win over the environment's
        self.uploads = uploads  # files attached to a chat message: read here, written by the web gateway (files.py)
        self._base_env: Mapping[str, str] = os.environ if env is None else env
        self._given = set(providers or {})  # handed in (tests): never rebuilt
        self.providers: dict[tuple[str, str], Any] = dict(providers or {})
        self._load_keys()
        self._tasks: set[asyncio.Task] = set()
        self._usage_lock = asyncio.Lock()  # the counter is read-modify-write; calls finish concurrently

    async def start(self) -> None:
        await self.bus.connect()
        await self._load_choices()
        await self.bus.subscribe("rpc.llm.complete", self._wrap(self.complete), queue="gateway")
        await self.bus.subscribe("rpc.llm.embed", self._wrap(self.embed), queue="gateway")
        await self.bus.subscribe("rpc.llm.decide", self._wrap(self.decide), queue="gateway")
        await self.bus.subscribe("rpc.llm.usage", self._wrap(self.usage), queue="gateway")
        await self.bus.subscribe("rpc.llm.config", self._wrap(self.describe), queue="gateway")
        await self.bus.subscribe("rpc.llm.keys.reload", self._wrap(self.reload))  # no queue: every gateway reads it
        await self.bus.subscribe("rpc.llm.models", self._wrap(self.models), queue="gateway")
        # no queue group: every gateway instance holds the config in memory, so each one applies the change
        await self.bus.subscribe("rpc.llm.config.set", self._wrap(self.set_config))

    def _load_keys(self) -> None:
        """The environment with the settings page's keys over it, and every provider built from that."""
        before: Mapping[str, str] = getattr(self, "env", {})
        self._stored = self.keys.read() if self.keys else {}
        self.env: Mapping[str, str] = {**self._base_env, **self._stored}
        for slot_name, slot in self.config.slots.items():
            for pname, pcfg in slot.providers.items():
                at = (slot_name, pname)
                if at in self._given:
                    continue
                # only a provider whose own key changed is built again: the others keep their open connections
                changed = bool(pcfg.key_env) and before.get(pcfg.key_env) != self.env.get(pcfg.key_env)
                if at not in self.providers or changed:
                    self.providers[at] = self._build(pname, pcfg, self.env, slot.task)

    def _key_source(self, p: ProviderConfig) -> KeySource | None:
        if not p.key_env:  # a kind that needs none may still read one (a vLLM started with --api-key)
            return None
        if self._stored.get(p.key_env):
            return KeySource.SETTINGS
        return KeySource.ENV if self._base_env.get(p.key_env) else None

    # ---- dispatch ------------------------------------------------------------------------

    def _wrap(self, fn: Callable[[dict[str, Any]], Coroutine[Any, Any, BaseModel]]):
        async def handler(msg: Message) -> None:
            self._spawn(self._handle(fn, msg))  # return at once: NATS delivers callbacks one at a time

        return handler

    def _spawn(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _handle(self, fn: Callable[[dict[str, Any]], Coroutine[Any, Any, BaseModel]], msg: Message) -> None:
        try:
            payload = {"ok": True, **(await fn(msg.data)).model_dump(mode="json")}
        except ValidationError as e:
            payload = {"ok": False, "error": validation_message(e)}
        except (BudgetExceeded, ProviderError, KeyError, ValueError) as e:
            payload = {"ok": False, "error": str(e)}
        except Exception as e:  # never let a handler take the service down
            log.exception("gateway handler failed on %s", msg.subject)
            payload = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        if msg.reply:
            await msg.respond(payload)

    async def drain(self) -> None:
        """Wait for everything in flight, shadow runs included (tests, shutdown)."""
        while pending := [t for t in self._tasks if not t.done()]:  # done tasks leave the set a tick later
            await asyncio.gather(*pending, return_exceptions=True)

    # ---- handlers ------------------------------------------------------------------------

    async def complete(self, data: dict[str, Any]) -> CompletionReply:
        req = CompletionRequest.model_validate(data)
        slot, provider, pcfg = self._resolve(req.slot, "complete")
        active = slot.active  # read once: Settings may switch the slot while this call is out

        month = self._month()
        used = await self._usage(month)
        budget = self.config.budget_usd_month
        if used.over(budget):
            await self._trace(req, active, ok=False, error="budget exceeded")
            raise BudgetExceeded(f"budget exceeded: ${used.usd:.2f} of ${budget:.2f} this month")

        # the text as it is written, for whoever is watching this message's reply (the web app, by cause)
        streamer = (
            TextStreamer(self.bus, cause=req.cause, slot=req.slot, provider=active)
            if req.stream and req.cause
            else None
        )
        try:
            # the files a message names, read now: what the bus carried was only their ids (files.py)
            req = with_files(req, self.uploads)
            result, latency_ms = await self._call(provider, req, active, sink=streamer)
        finally:
            if streamer:
                await streamer.close()
        cost = pcfg.cost(result.usage.input_tokens, result.usage.output_tokens)
        await self._bill(month, cost, result.usage)
        await self._trace(req, active, ok=True, result=result, cost=cost, latency_ms=latency_ms)

        if slot.shadow:
            self._spawn(self._shadow(req, result, slot))

        return CompletionReply(**result.model_dump(), provider=active, cost_usd=cost)

    async def embed(self, data: dict[str, Any]) -> EmbedReply:
        req = EmbedRequest.model_validate(data)
        slot, provider, pcfg = self._resolve(req.slot, "embed")
        active = slot.active

        def check(result) -> str | None:
            if pcfg.dimensions and result.dimensions != pcfg.dimensions:
                return f"{active}: {result.dimensions} dimensions, the slot expects {pcfg.dimensions}"
            return None

        result, cost = await self._scored(
            req, active, pcfg, lambda: provider.embed(req), "embed", len(req.texts), check
        )
        return EmbedReply(**result.model_dump(), provider=active, cost_usd=cost)

    async def decide(self, data: dict[str, Any]) -> DecideReply:
        req = DecideRequest.model_validate(data)
        slot, provider, pcfg = self._resolve(req.slot, "decide")
        active = slot.active
        result, cost = await self._scored(
            req, active, pcfg, lambda: provider.decide(req), "decide", len(req.candidates)
        )
        return DecideReply(**result.model_dump(), provider=active, cost_usd=cost, floor=pcfg.floor)

    async def usage(self, _data: dict[str, Any]) -> UsageReply:
        month = self._month()
        used = await self._usage(month)
        return UsageReply(**used.model_dump(), month=month, budget_usd_month=self.config.budget_usd_month)

    async def reload(self, _data: dict[str, Any]) -> ConfigReply:
        """The keys file changed (the web gateway wrote it): read it and rebuild the providers. The message
        carries no key. A call already with its vendor finishes on the key it started with."""
        self._load_keys()
        log.info("keys reloaded: %s from the settings page", sorted(self._stored) or "none")
        return await self.describe({})

    async def describe(self, _data: dict[str, Any]) -> ConfigReply:
        """The loaded providers.yaml for the settings page: which provider serves each slot, whether its key is set."""
        return ConfigReply(
            budget_usd_month=self.config.budget_usd_month,
            slots={
                name: SlotInfo(
                    task=slot.task,
                    active=slot.active,
                    shadow=slot.shadow,
                    seed_active=self.seed.slots[name].active,
                    locked=EMBED_LOCKED if slot.task == SlotTask.EMBED else None,
                    providers={
                        pname: ProviderInfo(
                            kind=p.kind,
                            protocol=p.protocol,
                            extras=bool(p.headers or p.extra_body),
                            model=p.model,
                            endpoint=p.endpoint,
                            key_env=p.key_env,
                            key_state=p.key_state(self.env),
                            key_source=self._key_source(p),
                            max_tokens=p.max_tokens,
                            price_in_per_m=p.price_in_per_m,
                            price_out_per_m=p.price_out_per_m,
                            price_known=self._price_known(name, pname),
                            seed_model=self.seed.slots[name].providers[pname].model,
                        )
                        for pname, p in slot.providers.items()
                    },
                )
                for name, slot in self.config.slots.items()
            },
        )

    async def models(self, data: dict[str, Any]) -> ModelsReply:
        """Every model the provider's vendor lists, asked now. A vendor with no list answers its one model."""
        req = ModelsRequest.model_validate(data)
        slot, pcfg = self._provider(req.slot, req.provider)
        lister = getattr(self.providers[(req.slot, req.provider)], "models", None)
        if lister is None or slot.task == SlotTask.EMBED:
            return ModelsReply(
                slot=req.slot,
                provider=req.provider,
                current=pcfg.model,
                models=[ModelInfo(id=pcfg.model)],
                listed=False,
            )
        try:
            listed: list[ModelInfo] = await asyncio.wait_for(lister(), timeout=MODELS_TIMEOUT)
        except TimeoutError:
            raise ProviderError(f"{req.provider}: no model list after {MODELS_TIMEOUT:g}s") from None
        if pcfg.info.local:  # a local server lists no price: every model on it costs what the seed says the box costs
            seed = self.seed.slots[req.slot].providers[req.provider]
            box = {"price_in_per_m": seed.price_in_per_m, "price_out_per_m": seed.price_out_per_m}
            listed = [m.model_copy(update=box) for m in listed]
        self._listed[(req.slot, req.provider)] = {m.id: m for m in listed}
        if pcfg.model not in self._listed[(req.slot, req.provider)]:
            listed = [ModelInfo(id=pcfg.model), *listed]  # an alias or a retired id: still what answers today
        return ModelsReply(slot=req.slot, provider=req.provider, current=pcfg.model, models=listed)

    async def set_config(self, data: dict[str, Any]) -> ConfigReply:
        """Make a provider the active one, give a provider another model, or both. Kept across restarts."""
        change = ConfigChange.model_validate(data)
        async with self._config_lock:
            slot = self.config.slots.get(change.slot)
            if slot is None:
                raise ValueError(f"unknown slot {change.slot!r}; configured: {sorted(self.config.slots)}")
            if slot.task == SlotTask.EMBED:
                raise ValueError(EMBED_LOCKED)
            for name in (change.active, change.provider):
                if name is not None and name not in slot.providers:
                    raise ValueError(f"slot {change.slot!r} has no provider {name!r}; one of {sorted(slot.providers)}")
            if change.active is not None and change.active == slot.shadow:
                raise ValueError(f"{change.active!r} shadows this slot; a provider cannot be both")
            if change.active is not None and slot.providers[change.active].key_state(self.env) == KeyState.MISSING:
                raise ValueError(
                    f"{change.active!r} has no API key: set {slot.providers[change.active].key_env} for the gateway first"
                )
            seed = self.seed.slots[change.slot]
            choices = self.choices.model_copy(deep=True)  # decided and stored first; memory changes only after
            choice = choices.slots.setdefault(change.slot, SlotChoice())
            prepared: tuple[ProviderConfig, Any] | None = None
            if change.provider is not None and change.model is not None:
                picked = ModelChoice(model=change.model)
                if change.model == seed.providers[change.provider].model:
                    choice.models.pop(change.provider, None)
                else:
                    listed = await self._listing(change.slot, change.provider)
                    if listed and change.model not in listed:
                        raise ValueError(f"{change.provider!r} does not list a model {change.model!r}")
                    price = self._price(change.slot, change.provider, change.model)
                    if price:
                        picked.price_in_per_m, picked.price_out_per_m = price
                    choice.models[change.provider] = picked
                prepared = self._prepare(change.slot, change.provider, picked)
            if change.active is not None:
                choice.active = None if change.active == seed.active else change.active
            if choice.empty:
                del choices.slots[change.slot]
            await self.kv.put(CHOICES_KEY, choices.model_dump())
            self.choices = choices  # nothing from here on can fail
            if prepared and change.provider is not None:
                slot.providers[change.provider], self.providers[(change.slot, change.provider)] = prepared
            if change.active is not None:
                slot.active = change.active
            log.info(
                "slot %s: active=%s model=%s (chosen in settings)",
                change.slot,
                slot.active,
                slot.providers[slot.active].model,
            )
        return await self.describe({})

    # ---- choices over the seed -----------------------------------------------------------

    async def _load_choices(self) -> None:
        """Lay what Settings chose over providers.yaml. A choice the yaml no longer has room for is skipped."""
        try:
            choices = Choices.model_validate(await self.kv.get(CHOICES_KEY) or {})
        except ValidationError as e:
            log.warning("ignoring unreadable %s: %s", CHOICES_KEY, validation_message(e))
            return
        for slot_name, choice in choices.slots.items():
            slot = self.config.slots.get(slot_name)
            if slot is None or slot.task == SlotTask.EMBED:
                continue
            kept = SlotChoice()
            for pname, picked in choice.models.items():
                if pname not in slot.providers or picked.model == self.seed.slots[slot_name].providers[pname].model:
                    continue
                if picked.price_in_per_m is None and (price := self._price(slot_name, pname, picked.model)):
                    # chosen before anyone knew its price, and prices.py has learned it since
                    picked = picked.model_copy(update={"price_in_per_m": price[0], "price_out_per_m": price[1]})
                try:
                    slot.providers[pname], self.providers[(slot_name, pname)] = self._prepare(slot_name, pname, picked)
                except Exception as e:  # one unusable choice is not a reason to stay down
                    log.warning("slot %s: dropping the choice %s=%s: %s", slot_name, pname, picked.model, e)
                    continue
                kept.models[pname] = picked
            usable = choice.active in slot.providers and choice.active not in (slot.shadow, slot.active)
            if usable and slot.providers[choice.active].key_state(self.env) == KeyState.MISSING:
                log.warning(
                    "slot %s: %s was chosen but has no key now; staying on %s", slot_name, choice.active, slot.active
                )
            elif usable:
                slot.active = kept.active = choice.active
            if not kept.empty:
                self.choices.slots[slot_name] = kept
                log.info("slot %s: settings chose active=%s models=%s", slot_name, kept.active, kept.models)

    def _provider(self, slot_name: str, pname: str) -> tuple[SlotConfig, ProviderConfig]:
        slot = self.config.slots.get(slot_name)
        if slot is None:
            raise ValueError(f"unknown slot {slot_name!r}; configured: {sorted(self.config.slots)}")
        if pname not in slot.providers:
            raise ValueError(f"slot {slot_name!r} has no provider {pname!r}; one of {sorted(slot.providers)}")
        return slot, slot.providers[pname]

    async def _listing(self, slot_name: str, pname: str) -> dict[str, ModelInfo]:
        """The vendor's list for a choice to be checked and priced against: the last one, else asked now.

        Empty when the vendor has no list or does not answer; the choice is then taken as given.
        """
        if (slot_name, pname) not in self._listed:
            try:
                await self.models({"slot": slot_name, "provider": pname})
            except ProviderError as e:
                log.warning("no model list from %s to check a choice against: %s", pname, e)
        return self._listed.get((slot_name, pname), {})

    def _prepare(self, slot_name: str, pname: str, picked: ModelChoice) -> tuple[ProviderConfig, Any]:
        """`picked.model` on one provider, built but not installed: the seed's entry, the model and its price replaced."""
        slot = self.config.slots[slot_name]
        seed = self.seed.slots[slot_name].providers[pname]
        cfg = seed.model_copy()
        if picked.model != seed.model:
            cfg = ProviderConfig.model_validate(  # validated: a price is never negative, whatever a vendor lists
                {
                    **seed.model_dump(),
                    "model": picked.model,
                    "price_in_per_m": picked.price_in_per_m or 0.0,
                    "price_out_per_m": picked.price_out_per_m or 0.0,
                }
            )
        provider = self._build(pname, cfg, self.env, slot.task)
        _adopt_client(self.providers.get((slot_name, pname)), provider)
        return cfg, provider

    def _price(self, slot_name: str, pname: str, model: str) -> tuple[float, float] | None:
        """What `model` costs per million tokens, from whoever knows: the seed for a local box, prices.py, the vendor's list."""
        seed = self.seed.slots[slot_name].providers[pname]
        if seed.info.local:  # the box costs the same whichever model it serves: free unless the seed says otherwise
            return seed.price_in_per_m, seed.price_out_per_m
        if known := known_price(seed.kind, model):
            return known
        listed = self._listed.get((slot_name, pname), {}).get(model)
        if listed and listed.price_in_per_m is not None and listed.price_out_per_m is not None:
            return listed.price_in_per_m, listed.price_out_per_m
        return None

    def _price_known(self, slot_name: str, pname: str) -> bool:
        picked = self.choices.slots.get(slot_name, SlotChoice()).models.get(pname)
        return picked is None or picked.price_in_per_m is not None

    # ---- internals -----------------------------------------------------------------------

    def _resolve(self, slot_name: str, task: str) -> tuple[SlotConfig, Any, ProviderConfig]:
        slot = self.config.slots.get(slot_name)
        if slot is None:
            raise KeyError(f"unknown slot {slot_name!r}; configured: {sorted(self.config.slots)}")
        if slot.task != task:
            raise KeyError(f"slot {slot_name!r} is a {slot.task} slot, not {task}")
        return slot, self.providers[(slot_name, slot.active)], slot.providers[slot.active]

    def _month(self) -> str:
        return self.now().strftime("%Y-%m")

    def _hops(self, req: AnyRequest) -> int:
        return req.hops + 1 if req.cause else 0

    async def _usage(self, month: str) -> UsageRecord:
        return UsageRecord.model_validate(await self.kv.get(f"usage/{month}") or {})

    async def _bill(self, month: str, cost: float, usage: Usage) -> None:
        async with self._usage_lock:
            used = await self._usage(month)
            await self.kv.put(f"usage/{month}", used.add(cost, usage).model_dump())

    async def _scored(
        self,
        req: EmbedRequest | DecideRequest,
        active: str,
        pcfg: ProviderConfig,
        call: Callable[[], Awaitable[Any]],
        op: str,
        items: int,
        check: Callable[[Any], str | None] | None = None,
    ) -> tuple[Any, float]:
        """The embed and decide path: budget, the caller's timeout, a result check, billing, one trace."""
        month = self._month()
        used = await self._usage(month)
        budget = self.config.budget_usd_month
        if used.over(budget):
            await self._trace(req, active, ok=False, error="budget exceeded", op=op, items=items)
            raise BudgetExceeded(f"budget exceeded: ${used.usd:.2f} of ${budget:.2f} this month")
        t0 = time.monotonic()
        try:
            result = await asyncio.wait_for(call(), timeout=req.timeout)
        except TimeoutError:
            error = f"{active}: timed out after {req.timeout:g}s"
            await self._trace(req, active, ok=False, latency_ms=_ms(t0), error=error, op=op, items=items)
            raise ProviderError(error) from None
        except ProviderError as e:
            await self._trace(req, active, ok=False, latency_ms=_ms(t0), error=str(e), op=op, items=items)
            raise
        if check and (error := check(result)):
            await self._trace(req, active, ok=False, latency_ms=_ms(t0), error=error, op=op, items=items)
            raise ProviderError(error)
        cost = pcfg.cost(result.usage.input_tokens, result.usage.output_tokens)
        await self._bill(month, cost, result.usage)
        await self._trace(
            req,
            active,
            ok=True,
            model=result.model,
            usage=result.usage,
            cost=cost,
            latency_ms=_ms(t0),
            op=op,
            items=items,
        )
        return result, cost

    async def _call(
        self, provider: Any, req: CompletionRequest, name: str, shadow: bool = False, sink: StreamSink | None = None
    ) -> tuple[CompletionResult, int]:
        """One vendor call within the caller's timeout. Failures are traced here and raised as ProviderError."""
        t0 = time.monotonic()
        try:
            # the sink only when streaming: providers written before streaming take a single argument
            call = provider.complete(req, sink) if sink is not None else provider.complete(req)
            result = await asyncio.wait_for(call, timeout=req.timeout)
        except TimeoutError:
            error = f"{name}: timed out after {req.timeout:g}s"
            await self._trace(req, name, ok=False, latency_ms=_ms(t0), error=error, shadow=shadow)
            raise ProviderError(error) from None
        except ProviderError as e:
            if req.tool_choice and "tool_choice" in str(e):  # a model that cannot be forced: ask once more, unforced
                log.warning("%s rejected tool_choice=%r; retrying without forcing", name, req.tool_choice)
                return await self._call(provider, req.model_copy(update={"tool_choice": None}), name, shadow, sink)
            await self._trace(req, name, ok=False, latency_ms=_ms(t0), error=str(e), shadow=shadow)
            raise
        return result, _ms(t0)

    async def _trace(
        self,
        req: AnyRequest,
        provider: str,
        *,
        ok: bool,
        result: CompletionResult | None = None,
        model: str | None = None,
        usage: Usage | None = None,
        cost: float = 0.0,
        latency_ms: int = 0,
        error: str | None = None,
        shadow: bool = False,
        op: str = "complete",
        items: int | None = None,
    ) -> None:
        await self.bus.publish(
            "trace.llm",
            LlmTrace(
                cause=req.cause,
                hops=self._hops(req),
                op=op,
                slot=req.slot,
                provider=provider,
                model=result.model if result else model,
                ok=ok,
                latency_ms=latency_ms,
                cost_usd=cost,
                usage=result.usage if result else usage,
                stop_reason=result.stop_reason if result else None,
                tool_calls=[c.name for c in result.tool_calls] if result else [],
                tools_offered=[t.name for t in req.tools] if isinstance(req, CompletionRequest) else [],
                items=items,
                error=error,
                shadow=shadow,
            ),
        )

    async def _shadow(self, req: CompletionRequest, active: CompletionResult, slot: SlotConfig) -> None:
        name = slot.shadow or ""
        provider, pcfg = self.providers[(req.slot, name)], slot.providers[name]
        month = self._month()
        if (await self._usage(month)).over(self.config.budget_usd_month):
            log.info("shadow %s skipped: budget exceeded", name)
            return
        try:
            shadow, latency_ms = await self._call(provider, req, name, shadow=True)
        except ProviderError as e:
            log.warning("shadow provider %s failed: %s", name, e)
            return
        cost = pcfg.cost(shadow.usage.input_tokens, shadow.usage.output_tokens)
        await self._bill(month, cost, shadow.usage)
        await self._trace(req, name, ok=True, result=shadow, cost=cost, latency_ms=latency_ms, shadow=True)

        a = ShadowSide(text=active.text, tool_calls=[c.name for c in active.tool_calls])
        s = ShadowResult(
            provider=name,
            model=shadow.model,
            text=shadow.text,
            tool_calls=[c.name for c in shadow.tool_calls],
            latency_ms=latency_ms,
        )
        await self.bus.publish(
            "trace.llm.shadow",
            ShadowTrace(
                cause=req.cause, hops=self._hops(req), slot=req.slot, active=a, shadow=s, agree=ShadowTrace.agrees(a, s)
            ),
        )
