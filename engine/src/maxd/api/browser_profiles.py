"""The browser profile routes: several profiles, one in use (task 556).

Only the Mac listener mounts these routes; the phone listener answers 404,
like the settings routes. The choice and each profile's zoom live in the
data directory (``browser-profiles.json``), so they survive a restart;
switching closes the current Chrome and the next browser work starts on
the chosen profile, Incognito's folder emptied before and after each
start; while a run is using the browser the switch answers 409 and
closes nothing. The features UI binds to these routes; API stays 3
(additive routes only, behind the ``browser_profiles`` feature).
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from maxd.api.auth import require_local_device
from maxd.browser.profile.errors import BrowserInUseError
from maxd.browser.profiles import (
    MAX_ZOOM_PERCENT,
    MIN_ZOOM_PERCENT,
    ProfileInvalidError,
    ProfileNotFoundError,
    ProfileView,
)
from maxd.browser.service import BrowserService
from maxd.store.tokens import Device

_LOCAL = Annotated[Device, Depends(require_local_device)]


class BrowserProfileOut(BaseModel):
    """One profile of Max's own Chrome."""

    name: str
    kind: Literal["default", "incognito", "added"]
    zoom_percent: int
    in_use: bool


class BrowserProfilesOut(BaseModel):
    """Every profile, and which one new browser work goes to."""

    profiles: list[BrowserProfileOut]
    in_use: str


class BrowserProfileBody(BaseModel):
    """The name of the profile to add, or to switch to."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=44)


class BrowserProfileZoomBody(BaseModel):
    """The zoom the profile draws pages at, in percent."""

    model_config = ConfigDict(extra="forbid")

    percent: int = Field(ge=MIN_ZOOM_PERCENT, le=MAX_ZOOM_PERCENT)


def _out(views: tuple[ProfileView, ...]) -> BrowserProfilesOut:
    return BrowserProfilesOut(
        profiles=[
            BrowserProfileOut(
                name=view.name, kind=view.kind, zoom_percent=view.zoom_percent, in_use=view.in_use
            )
            for view in views
        ],
        in_use=next(view.name for view in views if view.in_use),
    )


def register_browser_profiles(router: APIRouter, browser: BrowserService) -> None:
    """Mount the browser profile routes on the Mac listener only."""

    @router.get("/v1/browser/profiles")
    async def get_browser_profiles(_local: _LOCAL) -> BrowserProfilesOut:
        return _out(await browser.profiles())

    @router.post("/v1/browser/profiles", status_code=201)
    async def add_browser_profile(body: BrowserProfileBody, _local: _LOCAL) -> BrowserProfilesOut:
        try:
            return _out(await browser.add_profile(body.name))
        except ProfileInvalidError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None

    @router.put("/v1/browser/profiles/in-use")
    async def put_browser_profile_in_use(
        body: BrowserProfileBody, _local: _LOCAL
    ) -> BrowserProfilesOut:
        try:
            return _out(await browser.set_profile(body.name))
        except ProfileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from None
        except BrowserInUseError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None

    @router.put("/v1/browser/profiles/{name}/zoom")
    async def put_browser_profile_zoom(
        name: str, body: BrowserProfileZoomBody, _local: _LOCAL
    ) -> BrowserProfilesOut:
        try:
            return _out(await browser.set_profile_zoom(name, body.percent))
        except ProfileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from None
        except ProfileInvalidError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None

    @router.delete("/v1/browser/profiles/{name}")
    async def delete_browser_profile(name: str, _local: _LOCAL) -> BrowserProfilesOut:
        try:
            return _out(await browser.delete_profile(name))
        except ProfileNotFoundError as error:
            raise HTTPException(status_code=404, detail=str(error)) from None
        except ProfileInvalidError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None
