"""Views Hansen keeps: a way of seeing a module's data that he asked for in chat and chose to keep.

A kept view is a recipe, never the data: which module and request, the arguments (dates as $ words, so they move
with the day), and the block it makes (mycelium_sdk.views.View, the same a manifest declares). Its numbers are
asked of the module each time it is shown, so it is always current, and it can only read: it is held to the
check a manifest's views pass (views.check), when it is offered and again whenever it is listed.

    offer_view (tools/view.py)   draws it under the reply, one to three looks of the same data, with a card
    offer_page (tools/page.py)   for what no block can draw: a page written for it once (the view's `html`), which
                                 the web app runs locked away and hands the module's data
    change_view (tools/change_view.py)  a kept view drawn again with what Hansen asked to change, offered in
                                 place of the old one (Replace it / Keep the old one)
    a tap on the card            kept here, in code, without the model (service.py `_keep_view`); or left
    show `module.id`             shown by name from then on, like a view the module declares
    rpc.main.views               every kept view (the web app's Views page, a module's page)
    rpc.main.view.delete         one taken away, by module and id
    rpc.main.layout              how Hansen arranged the web app's Home: its parts in order, the ones he hid, and
                                 the kept views he put there; kept here so every browser shows the same Home
    rpc.main.layout.set          the lists of it that changed; one left out stays as it is kept

Keys in Main's bucket:
    view/<module>/<id>       the view
    view-offer/<card id>     what a card offered, until it is answered and after (a second tap is told what happened)
    layout/home              the arrangement of Home
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from mycelium_sdk import KV, kv_key, now_iso
from mycelium_sdk.blocks import ChartType, Kind
from mycelium_sdk.views import View

PREFIX = "view"
OFFER = "view-offer"
LAYOUT = "layout"
SAVE_IT = "Save it"
REPLACE_IT = "Replace it"
KEEP_THE_OLD = "Keep the old one"
NOT_NOW = "Not now"
NONE_OF_THEM = "None of them"
LOOKS = {  # a chart type as a button names it: Save the pie
    ChartType.BAR: "bars",
    ChartType.LINE: "line",
    ChartType.AREA: "area",
    ChartType.SHARE: "split bar",
    ChartType.PIE: "pie",
    ChartType.STACKED: "stacked bars",
}


def view_id(name: str) -> str:
    """`Spending pie` -> spending_pie: the id `show` takes after the module's name; "" when the name has no letter
    to start one."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    slug = re.sub(r"^[^a-z]+", "", slug)
    return slug[:40].rstrip("_")


class SavedView(BaseModel):
    id: str  # within its module: spending_pie
    name: str  # as Hansen called it
    module: str
    view: View
    created: str = Field(default_factory=now_iso)

    @property
    def ref(self) -> str:
        return f"{self.module}.{self.id}"

    def look(self) -> str:
        """What it is, in a word or two: pie, bars, table."""
        if self.view.html:
            return "page"
        return LOOKS[self.view.chart] if self.view.kind == Kind.CHART else self.view.kind.value


Named = Annotated[str, StringConstraints(min_length=1, max_length=120)]


class HomeLayout(BaseModel):
    """How Home is arranged in the web app. Names only, and held to a size: the web app knows what its parts are,
    and skips a name it does not know (a part it no longer has, a view since deleted)."""

    sections: list[Named] = Field(default_factory=list, max_length=20)  # Home's parts, in order
    hidden: list[Named] = Field(default_factory=list, max_length=20)  # the parts not shown
    views: list[Named] = Field(default_factory=list, max_length=100)  # kept views on Home, `module.id`, in order


class OfferStatus(StrEnum):
    OFFERED = "offered"
    SAVED = "saved"
    DECLINED = "declined"


class ViewOffer(BaseModel):
    """What a card offered: one view, or the same data in two or three looks to choose from."""

    id: str = ""  # the card's id (out.ask); set when the card goes out
    options: list[SavedView] = Field(min_length=1, max_length=3)
    replaces: bool = False  # it is a kept view, changed (`change_view`): a yes puts it in the old one's place
    channel: str = ""
    thread: str = ""
    status: OfferStatus = OfferStatus.OFFERED
    chosen: int | None = None  # which option was kept
    created: str = Field(default_factory=now_iso)

    @property
    def name(self) -> str:
        return self.options[0].name

    @property
    def choices(self) -> list[str]:
        """The card's buttons: a yes for each option, then the no."""
        if self.replaces:
            return [REPLACE_IT, KEEP_THE_OLD]
        if len(self.options) == 1:
            return [SAVE_IT, NOT_NOW]
        return [*(f"Save the {o.look()}" for o in self.options), NONE_OF_THEM]

    def card(self) -> str:
        if self.replaces:
            return f'Replace "{self.name}" with this? The one you have now stays until you do.'
        if len(self.options) == 1:
            return f'Keep this as "{self.name}"? Then you can ask for it by name, and it stays under Views.'
        return f'Which one should I keep as "{self.name}"? Then you can ask for it by name, and it stays under Views.'

    def picked(self, answer: str) -> SavedView | None:
        """The option a tap chose; None for the no."""
        choices = self.choices
        at = choices.index(answer) if answer in choices else len(self.options)
        return self.options[at] if at < len(self.options) else None


class ViewStore:
    def __init__(self, kv: KV) -> None:
        self.kv = kv

    async def get(self, module: str, vid: str) -> SavedView | None:
        raw = await self.kv.get(kv_key(PREFIX, module, vid))
        return SavedView.model_validate(raw) if raw is not None else None

    async def save(self, view: SavedView) -> None:
        await self.kv.put(kv_key(PREFIX, view.module, view.id), view.model_dump(mode="json"))

    async def delete(self, module: str, vid: str) -> bool:
        """Whether there was one to take away."""
        if await self.get(module, vid) is None:
            return False
        await self.kv.delete(kv_key(PREFIX, module, vid))
        return True

    async def all(self) -> list[SavedView]:
        """Every kept view, the oldest first. One that no longer reads (kept by an older Main) is left out."""
        out = []
        for key in await self.kv.keys(PREFIX + "/"):
            raw = await self.kv.get(key)
            if raw is None:
                continue
            try:
                out.append(SavedView.model_validate(raw))
            except ValueError:
                continue
        return sorted(out, key=lambda v: v.created)

    async def of(self, module: str) -> list[SavedView]:
        return [v for v in await self.all() if v.module == module]

    async def layout(self) -> HomeLayout:
        """Home as it was arranged; as it comes (nothing moved, nothing hidden) when none was, or it no longer reads."""
        try:
            return HomeLayout.model_validate(await self.kv.get(kv_key(LAYOUT, "home")) or {})
        except ValueError:
            return HomeLayout()

    async def set_layout(self, layout: HomeLayout) -> None:
        await self.kv.put(kv_key(LAYOUT, "home"), layout.model_dump(mode="json"))

    async def offer(self, card_id: str) -> ViewOffer | None:
        raw = await self.kv.get(kv_key(OFFER, card_id))
        return ViewOffer.model_validate(raw) if raw is not None else None

    async def keep_offer(self, offer: ViewOffer) -> None:
        await self.kv.put(kv_key(OFFER, offer.id), offer.model_dump(mode="json"))
