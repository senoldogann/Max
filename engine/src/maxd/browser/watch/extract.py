"""Records read out of a page by a spec of fields.

Ported from Dot's ``src/dotagent/browser/extract.py`` at commit ``c72dfdb3e``
(``_SCRIPT``, ``extract_records``, ``render_records``) and its
``browser/safety.py`` ``secret_selector``: for each element a CSS selector
picks (a result, a row, a card), the text or an attribute of what each field's
selector finds in it. Max's own script reads them, never the model's, so the
run only ever sends selectors and never a piece of script.

A field that takes a secret — a password, a one-time code, a card number, a
card's expiry or its security code — is never read: the page answers
:data:`HIDDEN` for it. An attribute whose own name, or whose element's name or
id, says it holds a secret is hidden too (a CSRF token in a meta tag, a
session in a hidden input).
"""

import asyncio
import json
from typing import cast

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from maxd.browser.watch.secrets import HIDDEN, SECRET_NAME
from maxd.json_types import JsonValue

#: How much of one field's value is kept.
FIELD_CHARS: int = 500
#: How long the page may take to answer the spec.
EXTRACT_S: float = 15.0
#: The most records one call returns, whatever it asks for.
MAX_RECORDS: int = 50
#: The most fields one record may have, and the longest selector.
MAX_FIELDS: int = 20
MAX_SELECTOR_CHARS: int = 200
#: The autocomplete tokens of the fields Max never reads, as ``secret_fields``
#: refuses to type into them: a password, a one-time code, a card's number, its
#: expiry, its security code and its type.
SECRET_KINDS: tuple[str, ...] = (
    "current-password",
    "new-password",
    "one-time-code",
    "cc-number",
    "cc-exp",
    "cc-exp-month",
    "cc-exp-year",
    "cc-csc",
    "cc-type",
)
SECRET_SELECTOR: str = ", ".join(
    [
        'input[type="password" i]',
        *(
            f'{tag}[autocomplete~="{kind}" i]'
            for kind in SECRET_KINDS
            for tag in ("input", "textarea", "select")
        ),
    ]
)

#: The page-side reader (Dot's ``_SCRIPT``): each root's fields, a secret field's
#: value replaced by ``spec.hidden``, an attribute taken with ``selector@attr``.
_SCRIPT: str = """(spec) => {
  const roots = spec.from === ""
    ? [document]
    : [...document.querySelectorAll(spec.from)].slice(0, spec.limit);
  const named = (text) =>
    text !== null && text !== "" && new RegExp(spec.secretName, "i").test(text);
  const read = (root, field) => {
    const at = field.lastIndexOf("@");
    const css = at === -1 ? field : field.slice(0, at);
    const attribute = at === -1 ? null : field.slice(at + 1);
    const found = css.trim() === "" ? root : root.querySelector(css);
    if (found === null) {
      return null;
    }
    if (found === document) {
      return (document.body?.innerText ?? "").slice(0, spec.chars);
    }
    if (found.matches(spec.secret)) {
      return spec.hidden;
    }
    if (attribute !== null && [attribute, found.getAttribute("name"), found.id].some(named)) {
      return spec.hidden;
    }
    const value = attribute === null
      ? (found.innerText ?? found.textContent)
      : found.getAttribute(attribute);
    return value === null ? null : value.trim().slice(0, spec.chars);
  };
  return roots.map((root) =>
    Object.fromEntries(
      Object.entries(spec.fields).map(([name, field]) => [name, read(root, field)])
    )
  );
}"""


def field_spec(records: str, fields: dict[str, str], limit: int) -> dict[str, JsonValue] | None:
    """The spec the page reads, or ``None`` when the caller's spec cannot be used.

    A name is a short word, a selector a CSS selector with an optional
    ``@attribute`` suffix, and both are bounded so a page is never asked for
    more than one call's worth.
    """
    if not fields or len(fields) > MAX_FIELDS or limit < 1:
        return None
    if any(
        not name or len(name) > 40 or not selector or len(selector) > MAX_SELECTOR_CHARS
        for name, selector in fields.items()
    ):
        return None
    if len(records) > MAX_SELECTOR_CHARS:
        return None
    return {
        "from": records,
        "fields": dict(fields),
        "limit": min(limit, MAX_RECORDS),
        "chars": FIELD_CHARS,
        "secret": SECRET_SELECTOR,
        "secretName": SECRET_NAME.pattern,
        "hidden": HIDDEN,
    }


async def extract_records(page: Page, spec: dict[str, JsonValue]) -> list[JsonValue]:
    """The records ``spec`` picks from ``page``.

    A selector the page cannot read fails the call with the browser's own words,
    so the run can correct the spec and try again.
    """
    try:
        async with asyncio.timeout(EXTRACT_S):
            value: object = await page.main_frame.evaluate(_SCRIPT, spec)
    except TimeoutError as error:
        raise ValueError(f"the page did not answer in {EXTRACT_S:g} s") from error
    except PlaywrightError as error:
        first: str = str(error).splitlines()[0]
        raise ValueError(
            f"a selector could not be read ({first}): use CSS selectors such as 'li.result', "
            "'a@href' or '.price'"
        ) from error
    return cast(list[JsonValue], value) if isinstance(value, list) else []


def record_lines(found: list[JsonValue]) -> list[str]:
    """The records, one compact JSON line each."""
    return [json.dumps(record, ensure_ascii=False, separators=(",", ":")) for record in found]
