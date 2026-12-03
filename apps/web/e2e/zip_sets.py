"""Browser check of zip sets (ADR-169), in Chromium.

1. Vera (an editor) opens the cover's Adjust tab: **Open sides** lists its walls with their
   zipper runs; she cannot tick a piece that is no wall (only walls are offered).
2. Vic (a viewer) sees the same box with every control disabled and no Save.
3. Vera makes a zip set on Arrangements: the cover twice, **Zip set**; the second dropped near
   the first snaps open side to open side; one green connection "Double zipper · 247.8 cm";
   **Save zip set** shows **Parts and price** (the double zipper, the set's price per list).
   Old "Add zipper" is gone.
4. The same at 820 px.

Run against a running studio with a scratch data copy (never the live data) holding a cover
with open sides (scripts/zip_sets_stage.py writes one into OUT/models) and the users vera
(editor) and vic (viewer):

    docker run --rm --network host -v "$PWD:/repo:ro" -v "$PWD/out/zip-sets/e2e:/shots" \\
      -e COVER_E2E_URL=http://127.0.0.1:18219 -e COVER_E2E_MODEL=drawing-s46 \\
      mcr.microsoft.com/playwright/python:v1.63.0-noble \\
      bash -c "pip install -q playwright==1.63.0 && python /repo/apps/web/e2e/zip_sets.py"

Screenshots go to $COVER_E2E_SHOTS (default /shots).
"""

import asyncio
import os
import re
from typing import Any

from playwright.async_api import Page, async_playwright, expect

URL = os.environ.get("COVER_E2E_URL", "http://127.0.0.1:18219")
MODEL = os.environ.get("COVER_E2E_MODEL", "drawing-s46")
PASSWORD = os.environ.get("COVER_E2E_PASSWORD", "browser-test-password")
SHOTS = os.environ.get("COVER_E2E_SHOTS", "/shots")
SLOW = 60_000


async def login(page: Page, user: str) -> None:
    await page.goto(URL)
    await page.get_by_label("User name").fill(user)
    await page.get_by_label("Password").fill(PASSWORD)
    await page.get_by_role("button", name="Log in").click()
    await expect(page.get_by_role("button", name="Log out")).to_be_visible()


async def shot(page: Page, name: str, full: bool = False) -> None:
    await page.screenshot(path=f"{SHOTS}/{name}.png", full_page=full)
    print("shot", name)


async def drop(page: Page, index: int, dx: float, dy: float) -> None:
    """Drag member `index` in the plan by (dx, dy) screen pixels and let go."""
    g = page.locator(".arrange-member").nth(index)
    await g.scroll_into_view_if_needed()
    box = await g.bounding_box()
    assert box is not None
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x + dx / 2, y + dy / 2, steps=5)
    await page.mouse.move(x + dx, y + dy, steps=5)
    await page.mouse.up()


async def main() -> None:
    os.makedirs(SHOTS, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        errors: list[str] = []

        async def as_user(user: str, width: int = 1440) -> tuple[Any, Page]:
            ctx = await browser.new_context(viewport={"width": width, "height": 1000})
            page = await ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            await login(page, user)
            return ctx, page

        # 1. the cover's open sides
        _, page = await as_user("vera")
        await page.goto(f"{URL}/#/model/{MODEL}/adjust")
        box = page.get_by_test_id("open-sides")
        await expect(box).to_be_visible(timeout=SLOW)
        await expect(box).to_contain_text("skirt-left")
        await expect(box).to_contain_text("zipper 248 cm")
        await expect(box.get_by_role("checkbox")).to_have_count(4)  # the walls only
        await expect(box.get_by_role("button", name="Save the open sides")).to_be_disabled()
        await shot(page, "open-sides-editor")

        # 2. a viewer
        _, vic = await as_user("vic")
        await vic.goto(f"{URL}/#/model/{MODEL}/adjust")
        vbox = vic.get_by_test_id("open-sides")
        await expect(vbox).to_be_visible(timeout=SLOW)
        await expect(vbox.get_by_role("checkbox").first).to_be_disabled()
        await expect(vbox.get_by_role("button", name="Save the open sides")).to_have_count(0)

        # 3. a zip set
        for width in (1440, 820):
            _, page = await as_user("vera", width)
            await page.goto(f"{URL}/#/covers/arrangements")
            await page.get_by_placeholder("Name, e.g. Portofino corner left").fill(
                f"Two S46 {width}"
            )
            for _ in range(2):
                await page.get_by_placeholder("Add a model: search the catalogue…").fill(MODEL)
                await page.get_by_role("button", name=MODEL).first.click()
            await expect(page.locator(".arrange-member")).to_have_count(2, timeout=SLOW)
            zip_button = page.get_by_test_id("arr-kind-zip")
            await expect(zip_button).to_be_enabled(timeout=SLOW)
            await zip_button.click()
            await expect(page.get_by_role("button", name="Add zipper")).to_have_count(0)
            await expect(page.get_by_test_id("arr-open-side")).to_have_count(4, timeout=SLOW)
            # drag the second towards the first: it snaps onto the nearest open side
            await drop(page, 1, -60, 0)
            conn = page.get_by_test_id("arr-connection")
            await expect(conn).to_have_count(1, timeout=SLOW)
            await expect(conn).to_contain_text(re.compile(r"Double zipper · 24[78]\.\d cm"))
            await expect(page.locator(".arrange-conn.refused")).to_have_count(0)
            await expect(page.get_by_test_id("arr-open-side")).to_have_count(2)
            await shot(page, f"zip-set-{width}")
            await page.get_by_role("button", name="Save zip set").click()
            price = page.get_by_test_id("arr-zip-price")
            await expect(price).to_contain_text("Double zipper", timeout=SLOW)
            await expect(price).to_contain_text("Consumers")
            await shot(page, f"zip-set-saved-{width}", full=True)

        assert not errors, errors
        print("ok")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
