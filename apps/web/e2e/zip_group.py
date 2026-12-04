"""Browser check of the zip-set group on the Desk card (ADR-169; Rens, 4 Dec 2026), in Chromium.

1. Rens (an editor who approves) approves the cover with open sides at the Desk (by the API),
   opens its card: the **Zip set** panel on Check shows its open sides and the group as a
   dropdown: none, every group a cover uses (with counts), New group…. Screenshots of the card
   at 1440 and on an iPad (1024 px, touch), light and dark.
2. Rens picks another group: saved at once, the card stays approved, cut.dxf and finished.json
   are byte for byte the same (read from the scratch data, COVER_E2E_DATA), History says
   "zip set group". **New group…** with "Teak Lounge" saves teak-lounge; back to the first.
3. Vic (a viewer) and the workshop login see the group, no dropdown.
4. Vera on the cover page's Open sides box: the same dropdown; only the group changed, the
   button says **Save** and no export job starts; the approval holds.

Run against a running studio with a scratch data copy (never the live data) holding a cover with
open sides and a Desk card (drawing-s46, its group aspen; a second cover in another group), the
users rens (editor, --approve), vera (editor), vic (viewer) and bench (workshop), all with the
password below:

    docker run --rm --network host -v "$PWD:/repo:ro" -v "$PWD/out/zip-group:/shots" \\
      -e COVER_E2E_URL=http://127.0.0.1:18223 -e COVER_E2E_MODEL=drawing-s46 \\
      -e COVER_E2E_DATA=/repo/out/zip-group/e2e-data \\
      mcr.microsoft.com/playwright/python:v1.63.0-noble \\
      bash -c "pip install -q playwright==1.63.0 && python /repo/apps/web/e2e/zip_group.py"

Screenshots go to $COVER_E2E_SHOTS (default /shots).
"""

import asyncio
import hashlib
import os
import re
from pathlib import Path
from typing import Any

from playwright.async_api import Page, async_playwright, expect

URL = os.environ.get("COVER_E2E_URL", "http://127.0.0.1:18223")
MODEL = os.environ.get("COVER_E2E_MODEL", "drawing-s46")
DATA = Path(os.environ.get("COVER_E2E_DATA", "/repo/out/zip-group/e2e-data"))
PASSWORD = os.environ.get("COVER_E2E_PASSWORD", "browser-test-password")
SHOTS = os.environ.get("COVER_E2E_SHOTS", "/shots")
SLOW = 60_000


async def login(page: Page, user: str) -> None:
    await page.goto(URL)
    await page.get_by_label("User name").fill(user)
    await page.get_by_label("Password").fill(PASSWORD)
    await page.get_by_role("button", name="Log in").click()
    await expect(page.get_by_role("button", name="Log out")).to_be_visible()


def hashes() -> dict[str, str]:
    d = DATA / "models" / MODEL
    return {n: hashlib.sha256((d / n).read_bytes()).hexdigest()
            for n in ("cut.dxf", "finished.json", "pattern.json")}  # fmt: skip


async def status(page: Page) -> str:
    r = await page.request.get(f"{URL}/api/desk/{MODEL}")
    assert r.ok, await r.text()
    return str((await r.json())["desk"]["status"])


async def main() -> None:
    os.makedirs(SHOTS, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        errors: list[str] = []

        async def as_user(user: str, width: int = 1440, scheme: str = "light",
                          touch: bool = False) -> tuple[Any, Page]:  # fmt: skip
            ctx = await browser.new_context(viewport={"width": width, "height": 1000},
                                            color_scheme=scheme, has_touch=touch)  # fmt: skip
            page = await ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            await login(page, user)
            return ctx, page

        # 1. Rens approves, then the card's Zip set panel
        _, rens = await as_user("rens")
        if await status(rens) not in ("approved", "produced"):
            r = await rens.request.post(f"{URL}/api/desk/{MODEL}", data={"action": "approve"})
            assert r.ok, await r.text()
        assert await status(rens) == "approved"
        before = hashes()
        await rens.goto(f"{URL}/#/work/desk/{MODEL}")
        panel = rens.get_by_test_id("desk-zip")
        await expect(panel).to_be_visible(timeout=SLOW)
        await expect(panel).to_contain_text("skirt-left, skirt-front-2")
        pick = panel.get_by_role("combobox", name="Zip set group")
        await expect(pick).to_have_value("aspen")
        options = [o.strip() for o in await pick.locator("option").all_inner_texts()]
        assert options == ["— none —", "aspen (1)", "rattan (1)", "New group…"], options
        await panel.get_by_role("button", name="About the zip set").click()
        await expect(rens.get_by_text("does not change the cutting file")).to_be_visible()
        await rens.keyboard.press("Escape")

        # 2. another group: saved at once, nothing exported, the approval holds
        await pick.select_option("rattan")
        await expect(panel.get_by_role("status")).to_have_text("Group rattan saved", timeout=SLOW)
        await expect(pick).to_have_value("rattan")
        assert await status(rens) == "approved"
        assert hashes() == before, "the cut changed"
        await pick.select_option(label="New group…")
        name = panel.get_by_role("textbox", name="New zip set group")
        await name.fill("Teak Lounge")
        await panel.get_by_role("button", name="Use this new group").click()
        await expect(panel.get_by_role("status")).to_have_text("Group teak-lounge saved")
        await expect(pick).to_have_value("teak-lounge")
        # aspen had this cover alone: it left the list; typed again, it is back
        assert "aspen" not in await pick.locator("option").all_inner_texts()
        await pick.select_option(label="New group…")
        await name.fill("aspen")
        await name.press("Enter")
        await expect(panel.get_by_role("status")).to_have_text("Group aspen saved")
        assert await status(rens) == "approved" and hashes() == before
        await rens.goto(f"{URL}/#/work/desk/{MODEL}/history")
        await expect(rens.locator(".d-timeline")).to_contain_text("zip set group", timeout=SLOW)
        await expect(rens.locator(".d-timeline")).to_contain_text("aspen (was teak-lounge)")

        # screenshots: 1440 and an iPad (1024, touch), light and dark
        for width, touch in ((1440, False), (1024, True)):
            for scheme in ("light", "dark"):
                ctx, look = await as_user("rens", width, scheme, touch)
                await look.goto(f"{URL}/#/work/desk/{MODEL}")
                lp = look.get_by_test_id("desk-zip")
                await expect(lp.get_by_role("combobox")).to_have_value("aspen", timeout=SLOW)
                await lp.scroll_into_view_if_needed()
                tag = f"desk-zip-{width}-{scheme}"
                await lp.screenshot(path=f"{SHOTS}/{tag}-panel.png")
                await look.screenshot(path=f"{SHOTS}/{tag}.png")
                print("shot", tag)
                await ctx.close()

        # 3. a viewer and the workshop: the group, no dropdown
        for user in ("vic", "bench"):
            ctx, other = await as_user(user)
            await other.goto(f"{URL}/#/work/desk/{MODEL}")
            op = other.get_by_test_id("desk-zip")
            await expect(op).to_contain_text("aspen", timeout=SLOW)
            await expect(op.get_by_role("combobox")).to_have_count(0)
            await ctx.close()

        # 4. the cover page: the group alone saves without an export
        _, vera = await as_user("vera")
        await vera.goto(f"{URL}/#/model/{MODEL}/adjust")
        box = vera.get_by_test_id("open-sides")
        await expect(box).to_be_visible(timeout=SLOW)
        group = box.get_by_role("combobox", name="Zip set group")
        await expect(group).to_have_value("aspen")
        await group.select_option("rattan")
        save = box.get_by_role("button", name=re.compile("Save the open sides' group"))
        await expect(save).to_have_text("Save")
        jobs: list[str] = []
        vera.on("request", lambda q: jobs.append(q.url) if "/api/jobs" in q.url else None)
        await save.click()
        await expect(save).to_have_text("Save", timeout=SLOW)  # not "Saving…"
        await expect(save).to_be_disabled()
        await expect(group.locator("option", has_text="rattan (2)")).to_have_count(1)
        await box.screenshot(path=f"{SHOTS}/open-sides-group-1440.png")
        assert await status(vera) == "approved" and hashes() == before
        await group.select_option(label="New group…")  # aspen left the list with this cover
        await box.get_by_role("textbox", name="New zip set group").fill("aspen")
        await box.get_by_role("button", name="Use this new group").click()
        await expect(group).to_have_value("aspen")
        await save.click()
        await expect(save).to_be_disabled(timeout=SLOW)
        assert not [u for u in jobs if re.search(r"/api/jobs/[a-z0-9]+$", u)], jobs

        await browser.close()
        assert not errors, errors
        print("zip group: all checks passed")


if __name__ == "__main__":
    asyncio.run(main())
