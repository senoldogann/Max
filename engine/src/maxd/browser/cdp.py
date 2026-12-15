"""One typed CDP event registration helper.

Playwright 1.66's ``CDPSession.on`` overload for the generic ``event`` name
uses an unparameterized ``Dict``, which basedpyright reports as partially
unknown. Max's handlers always read a JSON object, so one cast here keeps
the event name and handler checked without a suppression at every call.
"""

from collections.abc import Callable
from typing import cast

from playwright.async_api import CDPSession


def cdp_on(
    cdp: CDPSession,
    event: str,
    handler: Callable[..., object],
) -> None:
    """Register ``handler`` for one CDP ``event``."""
    on = cast(Callable[[str, Callable[..., object]], None], cdp.on)
    on(event, handler)
