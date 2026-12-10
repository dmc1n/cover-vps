"""Browser check of the zippers in 3D (owner, 10 Dec 2026: "we zouden graag de zip in het 3d
model in de desk laten zien"; ADR-180), in Chromium with WebGL (SwiftShader).

1. Each cover's own zippers (ADR-180). Vera (an editor) opens the Desk card of a cover with
   open sides (COVER_E2E_MODEL, drawing-s46): its 3D ("Our cover") draws every open side's
   zipper from zippers.json (the canvas's `data-zippers` = the file's count), the toolbar's
   **Zippers** is on by default, the run's top lies on the screen inside the canvas. Show ▾ →
   Zippers off draws none, on again draws them all. The cover page's 3D tab draws the same.
   Vic (a viewer) and bench (the workshop) see them on the card too; finished.json stays closed
   to the viewer (to the workshop until the Desk approved the cut). A cover without open sides
   (COVER_E2E_PLAIN) has no Zippers control.
2. Screenshots of the Desk card's 3D with its zippers at 1440 px and an iPad (820 px, touch),
   light and dark.

Run against a running studio with a scratch data copy (never the live data) holding the cover
with open sides, one without, and the users vera (editor), vic (viewer) and bench (workshop),
all with the password below:

    docker run --rm --network host --user "$(id -u):$(id -g)" -e HOME=/tmp \\
      -v "$PWD:/repo:ro" -v "$PWD/out/zip-3d/shots:/shots" \\
      -e COVER_E2E_URL=http://127.0.0.1:18237 -e COVER_E2E_MODEL=drawing-s46 \\
      -e COVER_E2E_PLAIN=drawing-s34 mcr.microsoft.com/playwright/python:v1.63.0-noble \\
      bash -c "pip install -q --user playwright==1.63.0 && python /repo/apps/web/e2e/zip_3d.py"

Screenshots go to $COVER_E2E_SHOTS (default /shots).
"""

import asyncio
import os
from typing import Any

from playwright.async_api import Browser, Page, async_playwright, expect

URL = os.environ.get("COVER_E2E_URL", "http://127.0.0.1:18237")
MODEL = os.environ.get("COVER_E2E_MODEL", "drawing-s46")
PLAIN = os.environ.get("COVER_E2E_PLAIN", "drawing-s34")
PASSWORD = os.environ.get("COVER_E2E_PASSWORD", "browser-test-password")
SHOTS = os.environ.get("COVER_E2E_SHOTS", "/shots")
SLOW = 120_000  # software WebGL in the container
GL_ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]  # WebGL without a GPU
IPAD = {"width": 820, "height": 1180}


async def as_user(
    browser: Browser, user: str, width: int = 1440, scheme: Any = "light"
) -> tuple[Page, list[str]]:
    touch = width < 1024
    ctx = await browser.new_context(
        viewport=IPAD if touch else {"width": width, "height": 1000},
        color_scheme=scheme,
        has_touch=touch,
    )
    page = await ctx.new_page()
    page.set_default_timeout(SLOW)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    await page.goto(URL)
    await page.get_by_label("User name").fill(user)
    await page.get_by_label("Password").fill(PASSWORD)
    await page.get_by_role("button", name="Log in").click()
    await expect(page.get_by_role("button", name="Log out")).to_be_visible()
    return page, errors


async def zippers_of(page: Page, model: str) -> list[dict[str, Any]]:
    r = await page.request.get(f"{URL}/api/models/{model}/files/zippers.json")
    assert r.ok, (r.status, await r.text())
    return list((await r.json())["zippers"])


async def viewer_ready(page: Page, where: str, count: int) -> Any:
    """The 3D view in `where` once its files are in and `count` zippers are drawn."""
    canvas = page.locator(f"{where} .viewer canvas")
    await expect(canvas).to_be_visible()
    await expect(page.locator(f"{where} .viewer canvas[data-loaded]")).to_be_visible()
    await expect(canvas).to_have_attribute("data-zippers", str(count))
    return canvas


async def show_zippers(page: Page, where: str, on: bool) -> None:
    bar = page.locator(f"{where} .viewer").get_by_role("toolbar", name="3D view")
    await bar.get_by_label("Show", exact=True).click()
    box = page.locator(f"{where} .viewer").get_by_test_id("zippers-toggle")
    await expect(box).to_be_visible()
    if await box.is_checked() != on:
        await box.click()
    await bar.get_by_label("Show", exact=True).click()  # closed again


async def on_screen(page: Page, where: str, mm: list[float]) -> bool:
    return bool(
        await page.evaluate(
            """([sel, p]) => {
                const c = document.querySelector(sel + ' .viewer canvas');
                const [x, y] = c.coverToScreen(p);
                const r = c.getBoundingClientRect();
                return x > r.left && x < r.right && y > r.top && y < r.bottom;
            }""",
            [where, mm],
        )
    )


async def own_zippers(browser: Browser) -> None:
    page, errors = await as_user(browser, "vera")
    zips = await zippers_of(page, MODEL)
    assert zips, f"{MODEL} has no open sides in its export"
    n = len(zips)
    await page.goto(f"{URL}/#/work/desk/{MODEL}")
    await viewer_ready(page, ".d-3d", n)
    button = page.locator(".d-3d").get_by_test_id("zippers-button")
    await expect(button).to_have_attribute("aria-pressed", "true")
    for z in zips:
        top = max(z["run_3d_mm"], key=lambda p: p[2])
        assert await on_screen(page, ".d-3d", top), (z["piece"], top)
    await show_zippers(page, ".d-3d", False)
    await viewer_ready(page, ".d-3d", 0)
    await expect(button).to_have_attribute("aria-pressed", "false")
    await show_zippers(page, ".d-3d", True)
    await viewer_ready(page, ".d-3d", n)
    # the cover page's 3D tab
    await page.goto(f"{URL}/#/model/{MODEL}/3d")
    await viewer_ready(page, "main", n)
    # a cover without open sides has no zippers to show
    await page.goto(f"{URL}/#/model/{PLAIN}/3d")
    await expect(page.locator("main .viewer canvas[data-loaded]")).to_be_visible()
    await expect(page.get_by_test_id("zippers-button")).to_have_count(0)
    assert not errors, errors
    print(f"own zippers: {n} on the Desk card and the cover page, off and on again")
    await page.context.close()
    for who in ("vic", "bench"):
        page, errors = await as_user(browser, who)
        fin = await page.request.get(f"{URL}/api/models/{MODEL}/files/finished.json")
        # a viewer never reads finished.json; the workshop only once the Desk approved the cut
        assert fin.status == 403 or who == "bench", (who, fin.status)
        await page.goto(f"{URL}/#/work/desk/{MODEL}")
        await viewer_ready(page, ".d-3d", n)
        assert not errors, (who, errors)
        print(f"{who}: the zippers on the Desk card (finished.json: {fin.status})")
        await page.context.close()


async def shots(browser: Browser) -> None:
    n = 0
    for width in (1440, 820):
        for scheme in ("light", "dark"):
            page, errors = await as_user(browser, "vera", width, scheme)
            if not n:
                n = len(await zippers_of(page, MODEL))
            await page.goto(f"{URL}/#/work/desk/{MODEL}")
            await viewer_ready(page, ".d-3d", n)
            await page.wait_for_timeout(1500)  # the camera settles
            fig = page.locator(".d-3d")
            await fig.scroll_into_view_if_needed()
            await fig.screenshot(path=f"{SHOTS}/desk-zippers-{width}-{scheme}.png")
            await page.screenshot(path=f"{SHOTS}/desk-card-{width}-{scheme}.png")
            assert not errors, errors
            await page.context.close()
    print("screenshots: desk-zippers-{1440,820}-{light,dark}.png")


async def main() -> None:
    os.makedirs(SHOTS, exist_ok=True)
    expect.set_options(timeout=SLOW)
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=GL_ARGS)
        await own_zippers(browser)
        await shots(browser)
        await browser.close()
    print("zip_3d: OK")


if __name__ == "__main__":
    asyncio.run(main())
