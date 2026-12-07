"""Browser check of zip sets (ADR-169), in Chromium.

1. Vera (an editor) opens the cover's Desk card (Check → Zip set; Desk-first, 7 Dec 2026; the
   cover page's Adjust tab shows the same box read-only): **Open sides** shows the cover from
   above with its walls laid open round it; skirt-left (staged open) is blue with its zipper; a
   click on the grey top says why it cannot open; a click (Enter, Space) on the back wall opens
   it and sews it in again; the folded List follows the picture. Screenshots of the box
   with skirt-left
   chosen at 1440 and 820 px, light and dark.
2. Vic (a viewer) sees the same picture on the card and the cover page: no wall is a button, a
   click changes nothing, every control disabled and no Save. The cover page is read-only for
   Vera too, with **Change at the Desk**.
3. Vera makes a zip set on Arrangements: the cover once, **Zip set**, the cover again: the
   second clicks on against a free open side right after **Add**, no drag; one green connection
   "Double zipper · 247.8 cm". A third added makes two connections (the arc). Dragged far away
   (beyond `connect.snap_mm`) the newest has no connection; dragged back near it snaps again.
   **Save zip set** shows **Parts and price** (the double zipper, the set's price per list).
   Old "Add zipper" is gone.
4. The same at 820 px (without the drag).
5. A saved one-cover arrangement of the cover twice, reopened: **Zip set** starts a NEW zip set
   (" (zip set)" in its name, a note that the saved one stays); its members were placed apart,
   so the second is dropped near the first to zip them; saving it makes a new id and the
   one-cover arrangement is still there, kind "cover".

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


async def drop(page: Page, index: int, dx_mm: float, dy_mm: float, steps: int = 5) -> None:
    """Drag member `index` in the plan by (dx_mm, dy_mm) and let go. In mm, not pixels: the
    plan's scale differs per width (60 px at 820 px overshot the snap's reach). A long drag
    takes `steps=1`: the plan grows while a member moves, so later moves would count more mm."""
    g = page.locator(".arrange-member").nth(index)
    await g.scroll_into_view_if_needed()
    box = await g.bounding_box()
    assert box is not None
    svg = g.locator("xpath=ancestor::*[local-name()='svg'][1]")
    view = [float(v) for v in (await svg.get_attribute("viewBox") or "").split()]
    sb = await svg.bounding_box()
    assert sb is not None and len(view) == 4
    k = min(sb["width"] / view[2], sb["height"] / view[3])  # px per mm (xMidYMid meet)
    dx, dy = dx_mm * k, dy_mm * k
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    await page.mouse.move(x, y)
    await page.mouse.down()
    if steps > 1:
        await page.mouse.move(x + dx / 2, y + dy / 2, steps=steps)
    await page.mouse.move(x + dx, y + dy, steps=steps)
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

        # 1. the cover's open sides on its Desk card (Desk-first, 7 Dec 2026): the picture, a
        #    wall clicked to open and to sew in again
        _, page = await as_user("vera")
        await page.goto(f"{URL}/#/work/desk/{MODEL}")
        box = page.get_by_test_id("desk-zip").get_by_test_id("open-sides")
        await expect(box).to_be_visible(timeout=SLOW)
        pic = box.get_by_test_id("open-sides-pic")
        await expect(pic).to_be_visible(timeout=SLOW)
        left = box.get_by_test_id("open-side-skirt-left")
        await expect(left).to_have_attribute("aria-pressed", "true")  # opens (the staged cover)
        await expect(left).to_contain_text("zip 248 cm")
        await expect(box.get_by_role("button", name=re.compile(r"skirt-"))).to_have_count(4)
        save = box.get_by_role("button", name="Save the open sides")
        await expect(save).to_be_disabled()
        # a top cannot open: grey, no button; a click says why
        top = box.locator(".os-fixed[data-piece='top-1']")
        await expect(top).to_have_count(1)
        await top.click()
        await expect(box.get_by_test_id("open-sides-why")).to_contain_text("cannot open")
        # a click on the back wall opens it, a second sews it in again
        back = box.get_by_test_id("open-side-skirt-back")
        await expect(back).to_have_attribute("aria-pressed", "false")
        await back.click()
        await expect(back).to_have_attribute("aria-pressed", "true")
        await expect(back.locator(".os-zip")).to_have_count(1)  # the zipper's dashed line
        await expect(save).to_be_enabled()
        await back.click()
        await expect(back).to_have_attribute("aria-pressed", "false")
        await expect(save).to_be_disabled()
        # the keyboard: Enter and Space
        await back.focus()
        await page.keyboard.press("Enter")
        await expect(back).to_have_attribute("aria-pressed", "true")
        await page.keyboard.press(" ")
        await expect(back).to_have_attribute("aria-pressed", "false")
        # the list below follows the picture
        await left.click()
        await expect(left).to_have_attribute("aria-pressed", "false")
        await box.locator(".open-sides-more summary").click()
        await expect(box.get_by_role("checkbox", name=re.compile("skirt-left"))).not_to_be_checked()
        await expect(box.get_by_role("checkbox")).to_have_count(4)  # the walls only
        await left.click()
        await expect(box.get_by_role("checkbox", name=re.compile("skirt-left"))).to_be_checked()
        await expect(save).to_be_disabled()
        await box.locator(".open-sides-more summary").click()  # folded again
        await shot(page, "open-sides-editor")
        # the box with skirt-left chosen: 1440 and 820, light and dark
        for width in (1440, 820):
            for scheme in ("light", "dark"):
                ctx = await browser.new_context(
                    viewport={"width": width, "height": 1000}, color_scheme=scheme
                )
                look = await ctx.new_page()
                look.on("pageerror", lambda e: errors.append(str(e)))
                await login(look, "vera")
                await look.goto(f"{URL}/#/work/desk/{MODEL}")
                lbox = look.get_by_test_id("desk-zip").get_by_test_id("open-sides")
                await expect(lbox.get_by_test_id("open-side-skirt-left")).to_have_attribute(
                    "aria-pressed", "true", timeout=SLOW
                )
                await look.mouse.move(0, 0)  # no wall under the pointer
                await lbox.screenshot(path=f"{SHOTS}/open-sides-{width}-{scheme}.png")
                print("shot", f"open-sides-{width}-{scheme}")
                await ctx.close()

        # 2. a viewer, on the Desk card and on the cover page: the same picture, nothing to
        #    click; the cover page is read-only for everyone, with a link to the Desk card
        _, vic = await as_user("vic")
        for where in (f"#/work/desk/{MODEL}", f"#/model/{MODEL}/adjust"):
            await vic.goto(f"{URL}/{where}")
            vbox = vic.get_by_test_id("open-sides")
            await expect(vbox).to_be_visible(timeout=SLOW)
            await expect(vbox.get_by_test_id("open-sides-pic")).to_be_visible(timeout=SLOW)
            await expect(vbox.get_by_role("button", name=re.compile(r"skirt-"))).to_have_count(0)
            vback = vbox.get_by_test_id("open-side-skirt-back")
            await vback.click()
            await expect(vback).not_to_have_class(re.compile(r"\bon\b"))
            await expect(vbox.get_by_test_id("open-side-skirt-left")).to_have_class(
                re.compile(r"\bon\b")
            )
            await vbox.locator(".open-sides-more summary").click()
            await expect(vbox.get_by_role("checkbox").first).to_be_disabled()
            await expect(vbox.get_by_role("button", name="Save the open sides")).to_have_count(0)
        await expect(vic.get_by_test_id("open-sides-desk")).to_be_visible()  # the cover page
        # an editor on the cover page: read-only too
        await page.goto(f"{URL}/#/model/{MODEL}/adjust")
        cbox = page.get_by_test_id("open-sides")
        await expect(cbox.get_by_test_id("open-sides-desk")).to_be_visible(timeout=SLOW)
        await expect(cbox.get_by_role("button", name=re.compile(r"skirt-"))).to_have_count(0)
        await expect(cbox.get_by_role("button", name="Save the open sides")).to_have_count(0)

        # 3. a zip set
        for width in (1440, 820):
            _, page = await as_user("vera", width)
            await page.goto(f"{URL}/#/covers/arrangements")
            await page.get_by_placeholder("Name, e.g. Portofino corner left").fill(
                f"Three S46 {width}"
            )
            find = page.get_by_placeholder("Add a model: search the catalogue…")
            await find.fill(MODEL)
            await page.get_by_role("button", name=MODEL).first.click()
            await expect(page.locator(".arrange-member")).to_have_count(1, timeout=SLOW)
            zip_button = page.get_by_test_id("arr-kind-zip")
            await expect(zip_button).to_be_enabled(timeout=SLOW)
            await zip_button.click()
            await expect(page.get_by_role("button", name="Add zipper")).to_have_count(0)
            await expect(page.get_by_test_id("arr-open-side")).to_have_count(2, timeout=SLOW)
            # the second clicks on against the first's open side at once: no drag
            await find.fill(MODEL)
            await page.get_by_role("button", name=MODEL).first.click()
            await expect(page.locator(".arrange-member")).to_have_count(2, timeout=SLOW)
            conn = page.get_by_test_id("arr-connection")
            await expect(conn).to_have_count(1, timeout=SLOW)
            await expect(conn).to_contain_text(re.compile(r"Double zipper · 24[78]\.\d cm"))
            await expect(page.locator(".arrange-conn.refused")).to_have_count(0)
            await expect(page.get_by_test_id("arr-open-side")).to_have_count(2)
            await shot(page, f"zip-set-{width}")
            # a third clicks on to the newest's free side: two connections, the arc
            await find.fill(MODEL)
            await page.get_by_role("button", name=MODEL).first.click()
            await expect(page.locator(".arrange-member")).to_have_count(3, timeout=SLOW)
            await expect(conn).to_have_count(2, timeout=SLOW)
            for k in range(2):
                await expect(conn.nth(k)).to_contain_text(
                    re.compile(r"Double zipper · 24[78]\.\d cm")
                )
            await expect(page.locator(".arrange-conn.refused")).to_have_count(0)
            await expect(page.get_by_test_id("arr-open-side")).to_have_count(2)
            await shot(page, f"zip-set-three-{width}")
            if width == 1440:
                # dragged far away (beyond connect.snap_mm) it lets go; dragged back it snaps
                await drop(page, 2, 0, 2000, steps=1)
                await expect(conn).to_have_count(1, timeout=SLOW)
                await expect(page.get_by_test_id("arr-open-side")).to_have_count(4)
                await shot(page, "zip-set-three-apart")
                await drop(page, 2, 0, -2000, steps=1)
                await expect(conn).to_have_count(2, timeout=SLOW)
                await expect(page.get_by_test_id("arr-open-side")).to_have_count(2)
                await expect(page.locator(".arrange-conn.refused")).to_have_count(0)
            await shot(page, f"zip-set-arc-{width}")
            await page.get_by_role("button", name="Save zip set").click()
            price = page.get_by_test_id("arr-zip-price")
            await expect(price).to_contain_text("Double zipper", timeout=SLOW)
            await expect(price).to_contain_text("Consumers")
            await shot(page, f"zip-set-saved-{width}", full=True)
            await page.context.close()

        # 5. a saved one-cover arrangement of the same members becomes a NEW zip set; the saved
        # one stays a one-cover arrangement (owner, 4 Dec 2026: two S46 could not be switched)
        _, page = await as_user("vera")
        tag = os.urandom(2).hex()  # a second run of this check on the same copy
        r = await page.request.post(
            f"{URL}/api/arrangements",
            data={
                "name": f"Two S46 one cover {tag}",
                "kind": "cover",
                "members": [
                    {"model_id": MODEL, "x_mm": 0, "y_mm": 0},
                    {"model_id": MODEL, "x_mm": 1470, "y_mm": 0},  # as "Add" puts it
                ],
            },
        )
        assert r.ok, (r.status, await r.text())
        cover_id = (await r.json())["model_id"]  # its cover's build runs in the background
        print("saved one-cover arrangement", cover_id)
        await page.goto(f"{URL}/#/arrangements/{cover_id}")
        name_box = page.get_by_placeholder("Name, e.g. Portofino corner left")
        await expect(name_box).to_have_value(f"Two S46 one cover {tag}", timeout=SLOW)
        await expect(page.get_by_role("button", name="One cover", exact=True)).to_have_attribute(
            "aria-pressed", "true"
        )
        zip_button = page.get_by_test_id("arr-kind-zip")
        await expect(zip_button).to_be_enabled(timeout=SLOW)
        await zip_button.click()
        await expect(zip_button).to_have_attribute("aria-pressed", "true")
        await expect(name_box).to_have_value(f"Two S46 one cover {tag} (zip set)")
        await expect(
            page.get_by_text(
                f"A new zip set from these members: “Two S46 one cover {tag}” stays as it is"
            )
        ).to_be_visible()
        # changing her mind: One cover reopens the saved arrangement as it is, Zip set again
        await page.get_by_role("button", name="One cover", exact=True).click()
        await expect(name_box).to_have_value(f"Two S46 one cover {tag}", timeout=SLOW)
        await expect(page.get_by_text("stays as it is")).to_have_count(0)
        await zip_button.click()
        await expect(name_box).to_have_value(f"Two S46 one cover {tag} (zip set)")
        await expect(page.get_by_test_id("arr-open-side")).to_have_count(4, timeout=SLOW)
        # placed apart when saved as one cover: switching kind does not move them, a drop does
        await drop(page, 1, -233, 0)
        await expect(page.get_by_test_id("arr-connection")).to_have_count(1, timeout=SLOW)
        await shot(page, "zip-set-from-saved")
        await page.get_by_role("button", name="Save zip set").click()
        await expect(page.get_by_test_id("arr-zip-price")).to_contain_text(
            "Double zipper", timeout=SLOW
        )
        listed = await (await page.request.get(f"{URL}/api/arrangements")).json()
        by_id = {a["id"]: a for a in listed}
        made = [a for a in listed if a["name"] == f"Two S46 one cover {tag} (zip set)"]
        assert len(made) == 1, made
        assert made[0]["id"] != cover_id and made[0]["kind"] == "zip", made
        assert by_id[cover_id]["kind"] == "cover", by_id.get(cover_id)
        print("new zip set", made[0]["id"], "beside", cover_id)
        await expect(page.get_by_text("stays as it is")).to_have_count(0)
        await shot(page, "zip-set-from-saved-saved", full=True)

        assert not errors, errors
        print("ok")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
