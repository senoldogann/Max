"""Integration tests: browser_check never presses without an approval, and
crops the check itself on a page that is scrolled."""

import asyncio
import base64

from playwright.async_api import Page, async_playwright

from maxd.browser.driver import pass_human_check

_CHECKBOX = """<!doctype html>
<html><body>
<button id="go" style="width:200px;height:60px">I'm not a robot</button>
<script>
  window.pressed = 0;
  document.getElementById('go').onclick = () => { window.pressed += 1; };
</script>
</body></html>
"""

# A check that never clears, low on a long page that is scrolled down to it.
_SCROLLED = """<!doctype html>
<html><body style="margin:0">
<div style="height:1400px;background:#0000ff"></div>
<button id="go" style="display:block;width:200px;height:100px;border:0;background:#ff0000">
  I'm not a robot</button>
<div style="height:2000px;background:#00ff00"></div>
</body></html>
"""

_CENTER_PIXEL = """async (src) => {
  const image = new Image();
  image.src = src;
  await image.decode();
  const canvas = document.createElement('canvas');
  canvas.width = image.width;
  canvas.height = image.height;
  const context = canvas.getContext('2d');
  context.drawImage(image, 0, 0);
  return Array.from(context.getImageData(image.width / 2, image.height / 2, 1, 1).data);
}"""


async def _center_pixel(page: Page, jpeg: bytes) -> list[int]:
    source = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
    pixel: list[int] = await page.evaluate(_CENTER_PIXEL, source)
    return pixel


def test_unapproved_check_is_not_pressed() -> None:
    async def run() -> None:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(_CHECKBOX)
                outcome = await pass_human_check(page, 3.0, None, None)
                assert outcome.result == "unfinished"
                assert "not approved" in outcome.note
                assert await page.evaluate("window.pressed") == 0
            finally:
                await browser.close()

    asyncio.run(run())


def test_crop_follows_the_scrolled_page() -> None:
    async def run() -> None:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                page = await browser.new_page(viewport={"width": 800, "height": 600})
                await page.set_content(_SCROLLED)
                await page.evaluate("window.scrollTo(0, 1350)")
                outcome = await pass_human_check(page, 1.5, ("human_check", "checkbox"), None)
                assert outcome.result == "unfinished"
                assert outcome.crop is not None
                red, green, blue, _alpha = await _center_pixel(page, outcome.crop)
                assert red > 200 and green < 60 and blue < 60
            finally:
                await browser.close()

    asyncio.run(run())
