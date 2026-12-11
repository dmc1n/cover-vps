"""Browser check of the zip-set groups on the Desk card (ADR-169; Rens, 4 Dec 2026; several
groups per cover, 7 Dec 2026), in Chromium.

1. Rens (an editor who approves) approves the cover with open sides at the Desk (by the API),
   opens its card: the **Zip set** panel on Check shows its open sides (the Open sides box,
   both walls pressed; Desk-first, 7 Dec 2026) and **Zip-set groups**:
   a chip per group (each with a remove button) and an **Add group…** dropdown: every other
   group a cover uses (with counts), New group…. Screenshots of the card at 1440 and on an
   iPad (1024 px, touch), light and dark.
2. Rens adds a second group (the cover is now in two), creates a third with **New group…**
   ("Teak Lounge" saves teak-lounge) and removes one: each saved at once as the whole list,
   the card stays approved, cut.dxf, finished.json and pattern.json are byte for byte the same
   (read from the scratch data, COVER_E2E_DATA), no export job starts, History says
   "zip set group". Then back to the first group alone.
3. Vic (a viewer) and the workshop login see the chips, no remove buttons, no dropdown.
4. Vera on the cover page's Open sides box: read-only (chips without a dropdown, no wall to
   click, no Save & export), **Change at the Desk** leads to the card; nothing is written.

Run against a running studio with a scratch data copy (never the live data) holding a cover with
open sides and a Desk card (drawing-s46, its group aspen; a second cover in another group), the
users rens (editor, --approve), vera (editor), vic (viewer) and bench (workshop), all with the
password below. With `desk.required_approvers` set (Rens and Wout, ADR-183) add wout (editor,
--approve) too: the cover is approved once both approved by the API.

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
EXPORTS = r"/api/jobs|/export|/open-sides|/zip-group$"  # what a groups-only save never calls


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
            assert r.ok or r.status == 409, await r.text()  # 409: Rens approved before
        if await status(rens) not in ("approved", "produced"):  # Wout's approval too (ADR-183)
            _, wout = await as_user("wout")
            r = await wout.request.post(f"{URL}/api/desk/{MODEL}", data={"action": "approve"})
            assert r.ok, await r.text()
        assert await status(rens) == "approved"
        before = hashes()
        writes: list[str] = []  # every changing request: the groups' PUT only, never an export
        rens.on("request", lambda q: writes.append(f"{q.method} {q.url}")
                if q.method != "GET" else None)  # fmt: skip
        await rens.goto(f"{URL}/#/work/desk/{MODEL}")
        panel = rens.get_by_test_id("desk-zip")
        await expect(panel).to_be_visible(timeout=SLOW)
        # the Open sides box inside the panel (Desk-first): both open sides pressed
        for side in ("skirt-left", "skirt-front-2"):
            await expect(panel.get_by_test_id(f"open-side-{side}")).to_have_attribute(
                "aria-pressed", "true", timeout=SLOW
            )
        picker = panel.get_by_role("group", name="Zip-set groups")
        await expect(picker).to_contain_text("aspen")
        add = picker.get_by_role("combobox", name="Add a zip-set group")
        options = [o.strip() for o in await add.locator("option").all_inner_texts()]
        assert options == ["Add group…", "rattan (1)", "New group…"], options
        await panel.get_by_role("button", name="About the zip set").click()
        await expect(rens.get_by_text("does not change the cutting file")).to_be_visible()
        await rens.keyboard.press("Escape")
        said = panel.locator(".zip-groups-msg")  # the groups' own line (the box has its own)

        async def chips() -> list[str]:
            return [str(await c.get_attribute("data-group"))
                    for c in await picker.locator(".zip-group-chip").all()]  # fmt: skip

        # 2. a second group added: the cover is in both; saved at once, nothing exported
        await add.select_option("rattan")
        await expect(said).to_have_text("Groups saved: aspen, rattan", timeout=SLOW)
        assert await chips() == ["aspen", "rattan"]
        assert await status(rens) == "approved"
        assert hashes() == before, "the cut changed"
        # a new group, typed
        await add.select_option(label="New group…")
        name = picker.get_by_role("textbox", name="New zip set group")
        await name.fill("Teak Lounge")
        await picker.get_by_role("button", name="Add this new group").click()
        await expect(said).to_have_text("Groups saved: aspen, rattan, teak-lounge")
        assert await chips() == ["aspen", "rattan", "teak-lounge"]
        # one removed: the others stay
        await picker.get_by_role("button", name="Remove group rattan").click()
        await expect(said).to_have_text("Groups saved: aspen, teak-lounge")
        assert await chips() == ["aspen", "teak-lounge"]
        await rens.screenshot(path=f"{SHOTS}/desk-zip-two-groups.png")
        await picker.get_by_role("button", name="Remove group teak-lounge").click()
        await expect(said).to_have_text("Groups saved: aspen")
        assert await status(rens) == "approved" and hashes() == before
        assert not [w for w in writes if re.search(EXPORTS, w)], writes
        assert [w for w in writes if "/zip-groups" in w], writes
        await rens.goto(f"{URL}/#/work/desk/{MODEL}/history")
        timeline = rens.locator(".d-timeline")
        await expect(timeline).to_contain_text("zip set group", timeout=SLOW)
        removed = "aspen, teak-lounge (was aspen, rattan, teak-lounge)"
        await expect(timeline).to_contain_text(removed)
        await expect(timeline).to_contain_text("aspen (was aspen, teak-lounge)")

        # screenshots: 1440 and an iPad (1024, touch), light and dark
        for width, touch in ((1440, False), (1024, True)):
            for scheme in ("light", "dark"):
                ctx, look = await as_user("rens", width, scheme, touch)
                await look.goto(f"{URL}/#/work/desk/{MODEL}")
                lp = look.get_by_test_id("desk-zip")
                await expect(lp.locator(".zip-group-chip")).to_have_text(["aspen×"], timeout=SLOW)
                await lp.scroll_into_view_if_needed()
                tag = f"desk-zip-{width}-{scheme}"
                await lp.screenshot(path=f"{SHOTS}/{tag}-panel.png")
                await look.screenshot(path=f"{SHOTS}/{tag}.png")
                print("shot", tag)
                await ctx.close()

        # 3. a viewer and the workshop: the chips, no remove button, no dropdown
        for user in ("vic", "bench"):
            ctx, other = await as_user(user)
            await other.goto(f"{URL}/#/work/desk/{MODEL}")
            op = other.get_by_test_id("desk-zip")
            await expect(op.locator(".zip-group-chip")).to_have_text(["aspen"], timeout=SLOW)
            await expect(op.get_by_role("combobox")).to_have_count(0)
            remove = op.get_by_role("button", name=re.compile("^Remove group"))
            await expect(remove).to_have_count(0)
            await ctx.close()

        # 4. the cover page (Desk-first, 7 Dec 2026): the box read-only, a link to the Desk card
        _, vera = await as_user("vera")
        jobs: list[str] = []
        vera.on("request", lambda q: jobs.append(f"{q.method} {q.url}")
                if q.method != "GET" else None)  # fmt: skip
        await vera.goto(f"{URL}/#/model/{MODEL}/adjust")
        box = vera.get_by_test_id("open-sides")
        await expect(box).to_be_visible(timeout=SLOW)
        group = box.get_by_role("group", name="Zip-set groups")
        await expect(group.locator(".zip-group-chip")).to_have_text(["aspen"])
        await expect(group.get_by_role("combobox")).to_have_count(0)
        save = box.get_by_role("button", name=re.compile("^Save the open sides"))
        await expect(save).to_have_count(0)
        await expect(box.get_by_role("button", name=re.compile(r"skirt-"))).to_have_count(0)
        await box.screenshot(path=f"{SHOTS}/open-sides-cover-page-1440.png")
        await box.get_by_test_id("open-sides-desk").click()
        await expect(vera).to_have_url(re.compile(rf"#/work/desk/{MODEL}$"))
        await expect(vera.get_by_test_id("desk-zip")).to_be_visible(timeout=SLOW)
        assert await status(vera) == "approved" and hashes() == before
        assert not jobs, jobs  # nothing written from the cover page

        await browser.close()
        assert not errors, errors
        print("zip group: all checks passed")


if __name__ == "__main__":
    asyncio.run(main())
