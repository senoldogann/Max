"""The browser mode route: which Chrome Max works in (task 554).

Only the Mac listener mounts these routes; the phone listener answers 404,
like the settings routes. The choice survives a restart (the mode file in
the data directory) and switching needs no restart: the pool holds one
session per mode. Switching to the owner's Chrome attaches at once, so this
request waits while Chrome asks the owner to click Allow, and a Chrome that
cannot be attached to answers 409 with what to do, mode unchanged. The
features UI binds to this route; API stays 3 (additive routes only).
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from maxd.api.auth import require_local_device
from maxd.browser.driver import BrowserDriverError
from maxd.browser.modes import BrowserMode
from maxd.browser.service import BrowserService
from maxd.store.tokens import Device

_LOCAL = Annotated[Device, Depends(require_local_device)]


class BrowserModeOut(BaseModel):
    """The Chrome new browser work goes to."""

    mode: Literal["own", "owner"]


class BrowserModeBody(BaseModel):
    """The mode to switch to: Max's own Chrome, or the owner's open Chrome."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["own", "owner"]


def register_browser_mode(router: APIRouter, browser: BrowserService) -> None:
    """Mount the browser mode routes on the Mac listener only."""

    @router.get("/v1/browser/mode")
    async def get_browser_mode(_local: _LOCAL) -> BrowserModeOut:
        return BrowserModeOut(mode=browser.mode)

    @router.put("/v1/browser/mode")
    async def put_browser_mode(body: BrowserModeBody, _local: _LOCAL) -> BrowserModeOut:
        mode: BrowserMode = body.mode
        try:
            current = await browser.set_mode(mode)
        except BrowserDriverError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None
        return BrowserModeOut(mode=current)
