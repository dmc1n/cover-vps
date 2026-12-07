"""Browser check of the Desk-first zipper panels (ADR-169; Desk-first, 7 Dec 2026), in Chromium.

The Desk card is where a cover's open sides are chosen. A flattened cover without any open side
(drawing-s34 on the live data: pattern and finished, no `features.connect_sides`) shows the
**Zip set** panel on its card's Check tab all the same (the card's `zip_available`):

1. Vera (an editor) opens the card: the panel shows the cover from above with its walls laid
   open round it; no wall is chosen ("No side opens"), the walls that may open are buttons, a
   grey top says why it cannot open; **Save & export** is disabled.
2. She clicks one wall (COVER_E2E_SIDE, else the first that may open): it turns blue with its
   zipper; **Save & export** sends PUT open-sides with {sides, run: true} and no groups; the
   panel says the export is queued / running, then done (data-status="done"); the card reloads:
   the wall is chosen, the card's `zip` names it and finished.json (read from the scratch data,
   COVER_E2E_DATA) has its opening. The approval is the Desk's own logic: nothing is approved
   or reopened by the panel (the card's status before and after is printed).
3. Vic (a viewer) sees the same picture: no wall is a button, no Save.
4. The workshop login (bench) sees the panel's facts (the open side), never calls GET
   open-sides (refused to it) nor GET zip-groups, and the card works (its tabs, no error).

Screenshots of the panel before and after, 1440 px, light.

Run against a running studio with a scratch data copy (never the live data) holding a flattened
cover without open sides (copy drawing-s34's folder into the scratch models and drop any
`connect_sides` from its cover.json), and the users vera (editor), vic (viewer) and bench
(workshop), all with the password below:

    docker run --rm --network host -v "$PWD:/repo:ro" -v "$PWD/out/desk-zip-panel:/shots" \\
      -e COVER_E2E_URL=http://127.0.0.1:18225 -e COVER_E2E_MODEL=drawing-s34 \\
      -e COVER_E2E_DATA=/repo/out/desk-zip-panel/e2e-data \\
      mcr.microsoft.com/playwright/python:v1.63.0-noble \\
      bash -c "pip install -q playwright==1.63.0 && python /repo/apps/web/e2e/desk_zip_panel.py"

Screenshots go to $COVER_E2E_SHOTS (default /shots).
"""

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any

from playwright.async_api import Page, async_playwright, expect

URL = os.environ.get("COVER_E2E_URL", "http://127.0.0.1:18225")
MODEL = os.environ.get("COVER_E2E_MODEL", "drawing-s34")
SIDE = os.environ.get("COVER_E2E_SIDE", "")
DATA = Path(os.environ.get("COVER_E2E_DATA", "/repo/out/desk-zip-panel/e2e-data"))
PASSWORD = os.environ.get("COVER_E2E_PASSWORD", "browser-test-password")
SHOTS = os.environ.get("COVER_E2E_SHOTS", "/shots")
SLOW = 60_000
EXPORT = 600_000  # an export of a real cover takes a while


async def login(page: Page, user: str) -> None:
    await page.goto(URL)
    await page.get_by_label("User name").fill(user)
    await page.get_by_label("Password").fill(PASSWORD)
    await page.get_by_role("button", name="Log in").click()
    await expect(page.get_by_role("button", name="Log out")).to_be_visible()


async def card(page: Page) -> dict[str, Any]:
    r = await page.request.get(f"{URL}/api/desk/{MODEL}")
    assert r.ok, await r.text()
    return dict(await r.json())


async def main() -> None:
    os.makedirs(SHOTS, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        errors: list[str] = []

        async def as_user(user: str) -> tuple[Any, Page]:
            ctx = await browser.new_context(viewport={"width": 1440, "height": 1000})
            page = await ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            await login(page, user)
            return ctx, page

        # 1. an editor: no side yet, the walls offered
        _, vera = await as_user("vera")
        first = await card(vera)
        assert first["zip"] is None, "stage a cover without open sides"
        assert first["zip_available"] is True, first.get("zip_available")
        status_before = first["desk"]["status"]
        puts: list[dict[str, Any]] = []

        def seen(q: Any) -> None:
            if q.method == "PUT" and q.url.endswith(f"/api/models/{MODEL}/open-sides"):
                puts.append(json.loads(q.post_data or "{}"))

        vera.on("request", seen)
        await vera.goto(f"{URL}/#/work/desk/{MODEL}")
        panel = vera.get_by_test_id("desk-zip")
        await expect(panel).to_be_visible(timeout=SLOW)
        box = panel.get_by_test_id("open-sides")
        await expect(box.get_by_test_id("open-sides-pic")).to_be_visible(timeout=SLOW)
        walls = box.locator(".os-wall")
        assert await walls.count() >= 1
        await expect(box.locator(".os-wall[aria-pressed='true']")).to_have_count(0)
        await expect(box.get_by_test_id("open-sides-why")).to_have_text("No side opens")
        fixed = box.locator(".os-fixed").first
        if await fixed.count():
            await fixed.click()
            await expect(box.get_by_test_id("open-sides-why")).to_contain_text("cannot open")
        save = box.get_by_role("button", name="Save the open sides and export the cover again")
        await expect(save).to_be_disabled()
        await panel.scroll_into_view_if_needed()
        await panel.screenshot(path=f"{SHOTS}/desk-zip-setup-before.png")

        # 2. one wall chosen, saved and exported
        side = SIDE or str(await walls.first.get_attribute("data-piece"))
        wall = box.get_by_test_id(f"open-side-{side}")
        await wall.click()
        await expect(wall).to_have_attribute("aria-pressed", "true")
        await expect(wall.locator(".os-zip")).to_have_count(1)
        await expect(save).to_be_enabled()
        await save.click()
        job = panel.get_by_test_id("desk-zip-job")
        await expect(job).to_have_attribute("data-status", re.compile("queued|running|done"),
                                            timeout=SLOW)  # fmt: skip
        print("job:", await job.get_attribute("data-status"), await job.inner_text())
        await expect(job).to_have_attribute("data-status", "done", timeout=EXPORT)
        await expect(job).to_contain_text("Exported")
        assert puts == [{"sides": [side], "run": True}], puts  # the sides alone, no groups
        after = await card(vera)
        assert after["zip"] is not None and after["zip"]["sides"] == [side], after["zip"]
        fin = json.loads((DATA / "models" / MODEL / "finished.json").read_text())
        assert side in [o.get("piece") for o in fin.get("openings") or []], fin.get("openings")
        await expect(box.get_by_test_id(f"open-side-{side}")).to_have_attribute(
            "aria-pressed", "true", timeout=SLOW
        )
        await expect(save).to_be_disabled()
        print("desk status:", status_before, "->", after["desk"]["status"])
        await panel.screenshot(path=f"{SHOTS}/desk-zip-setup-after.png")

        # 3. a viewer: the picture, nothing to click
        _, vic = await as_user("vic")
        await vic.goto(f"{URL}/#/work/desk/{MODEL}")
        vbox = vic.get_by_test_id("desk-zip").get_by_test_id("open-sides")
        await expect(vbox.get_by_test_id("open-sides-pic")).to_be_visible(timeout=SLOW)
        await expect(vbox.get_by_role("button", name=re.compile(side))).to_have_count(0)
        vsave = vbox.get_by_role("button", name=re.compile("^Save the open sides"))
        await expect(vsave).to_have_count(0)
        await expect(vbox.get_by_test_id(f"open-side-{side}")).to_have_class(re.compile(r"\bon\b"))

        # 4. the workshop: the facts, never the open-sides route
        ctx, bench = await as_user("bench")
        gets: list[str] = []
        bench.on("request", lambda q: gets.append(q.url))
        refused: list[str] = []
        bench.on("response", lambda r: refused.append(r.url) if r.status == 403 else None)
        await bench.goto(f"{URL}/#/work/desk/{MODEL}")
        bpanel = bench.get_by_test_id("desk-zip")
        await expect(bpanel).to_be_visible(timeout=SLOW)
        await expect(bpanel.locator(".d-zip-facts")).to_contain_text(side)
        await expect(bpanel.get_by_role("combobox")).to_have_count(0)
        await expect(bpanel.get_by_test_id("open-sides")).to_have_count(0)
        assert not [u for u in gets if "/open-sides" in u or "/api/zip-groups" in u], gets
        assert not [u for u in refused if "/open-sides" in u], refused
        await ctx.close()

        await browser.close()
        assert not errors, errors
        print("desk zip panel: all checks passed")


if __name__ == "__main__":
    asyncio.run(main())
