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
2. The whole zip set in 3D (ADR-181). Vera builds a 3x zip set of the cover through the API as
   the Arrangements page does (each new member clicked on against a free open side) and saves
   it. On the cover's Desk card, **Zip set in 3D** (one button per saved set) shows the set's
   members placed together: every member's files load, two double zippers are drawn, the canvas
   is not blank; **Cover** brings our cover back with its own zippers. On Arrangements the saved
   set's **3D** shows the same; back to **Plan** lets the WebGL renderer go. Vic (a viewer) and
   bench (the workshop) open the set's 3D from the Desk card (GET …/zip3d).
3. Screenshots of the Desk card's 3D with its zippers and with its zip set at 1440 px and an
   iPad (820 px, touch), light and dark.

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


async def make_set(page: Page, n: int, name: str) -> str:
    """A zip set of n copies of MODEL, each clicked on as the page's Add does; saved."""
    members: list[dict[str, Any]] = [{"model_id": MODEL}]
    for k in range(1, n):
        members.append({"model_id": MODEL, "x_mm": 1500.0 * k, "y_mm": 0.0})
        r = await page.request.post(
            f"{URL}/api/arrangements/zip", data={"members": members, "attach": k}
        )
        assert r.ok, (r.status, await r.text())
        members[k] = (await r.json())["member"]
    r = await page.request.post(
        f"{URL}/api/arrangements", data={"name": name, "kind": "zip", "members": members}
    )
    assert r.ok, (r.status, await r.text())
    got = await r.json()
    assert len(got["connectors"]) == n - 1, got
    return str(got["model_id"])


async def set_ready(page: Page, zippers: int) -> dict[str, Any]:
    """The zip set's 3D once every member's files are in, with `zippers` double zippers."""
    canvas = page.get_by_test_id("zip-3d-canvas")
    await expect(canvas).to_be_visible()
    await page.wait_for_function(
        """() => {
          const c = document.querySelector('[data-testid="zip-3d-canvas"]');
          const s = c && c.zipSet && c.zipSet();
          return s && s.pending === 0 && s.loaded > 0;
        }""",
        timeout=SLOW,
    )
    state: dict[str, Any] = await canvas.evaluate("c => c.zipSet()")
    assert state["zippers"] == zippers, state
    await expect(page.get_by_test_id("zip-3d-facts")).to_contain_text(f"{zippers} double zipper")
    png = await canvas.screenshot()
    assert len(png) > 20_000, f"the 3D canvas looks empty ({len(png)} bytes)"
    return state


async def desk_set(page: Page, name: str) -> None:
    """The Desk card's Zip set in 3D for the set `name`: its button, or with several saved sets
    its entry in the list."""
    await page.goto(f"{URL}/#/work/desk/{MODEL}")
    await expect(page.locator(".d-3d .viewer canvas[data-loaded]")).to_be_visible()
    sets = page.get_by_test_id("d-3d-sets")
    one = page.get_by_role("button", name=f"Zip set in 3D: {name}")
    await expect(sets.or_(one)).to_be_visible()
    if await sets.count():
        await sets.select_option(label=next(
            t for t in await sets.locator("option").all_inner_texts() if t.startswith(name)
        ))  # fmt: skip
    else:
        await one.click()


async def whole_set(browser: Browser) -> str:
    page, errors = await as_user(browser, "vera")
    name = f"Zip 3D arc {os.urandom(2).hex()}"  # a second run on the same copy
    three = await make_set(page, 3, name)
    await desk_set(page, name)
    state = await set_ready(page, 2)
    assert state["members"] == 3, state
    await expect(page.locator(".d-3d figcaption")).to_contain_text("Zip set in 3D")
    await expect(page.locator(".d-zip3d-foot a")).to_have_text(name)
    # back to our cover: its own zippers again, one WebGL view at a time
    await page.get_by_test_id("d-3d-cover").click()
    await expect(page.get_by_test_id("zip-3d-canvas")).to_have_count(0)
    n = len(await zippers_of(page, MODEL))
    await viewer_ready(page, ".d-3d", n)
    # Arrangements → the saved set → 3D, then Plan lets the renderer go
    await page.goto(f"{URL}/#/covers/arrangements/{three}")
    await page.get_by_test_id("arr-look-3d").click()
    await set_ready(page, 2)
    await page.get_by_test_id("arr-look-plan").click()
    await expect(page.get_by_test_id("zip-3d-canvas")).to_have_count(0)
    renderers = await page.evaluate("() => window.__three ? window.__three.renderers : 0")
    assert renderers == 0, f"{renderers} WebGL renderers left after closing the 3D"
    assert not errors, errors
    await page.context.close()
    for who in ("vic", "bench"):
        page, errors = await as_user(browser, who)
        await desk_set(page, name)
        await set_ready(page, 2)
        assert not errors, (who, errors)
        print(f"{who}: the zip set in 3D on the Desk card")
        await page.context.close()
    print(f"whole set: {three} (3 covers, 2 double zippers) on the Desk card and Arrangements")
    return name


async def shots(browser: Browser, name: str) -> None:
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
            await desk_set(page, name)
            await set_ready(page, 2)
            await page.wait_for_timeout(1500)
            await fig.screenshot(path=f"{SHOTS}/desk-zipset-{width}-{scheme}.png")
            assert not errors, errors
            await page.context.close()
    print("screenshots: desk-{zippers,zipset}-{1440,820}-{light,dark}.png")


async def main() -> None:
    os.makedirs(SHOTS, exist_ok=True)
    expect.set_options(timeout=SLOW)
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=GL_ARGS)
        await own_zippers(browser)
        name = await whole_set(browser)
        await shots(browser, name)
        await browser.close()
    print("zip_3d: OK")


if __name__ == "__main__":
    asyncio.run(main())
