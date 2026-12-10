"""The cover webshop (ADR-062): pages for people and machines, the configurator's proposal with
the rain check, an order without payment set up, the AI CMS's draft and publish, the settings."""

import json
from pathlib import Path
from typing import Any

import pytest
from coverapi.main import create_app
from fastapi.testclient import TestClient


@pytest.fixture()
def app(tmp_path: Path) -> Any:
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html>studio</html>")
    (web / "shop.html").write_text(
        '<html lang="nl"><head><!--SSR-HEAD--></head><body><div id="shop"><!--SSR-BODY-->'
        "</div></body></html>"
    )
    a = create_app(tmp_path / "data", web_dir=web, login_required=True)
    u = a.state.auth.add_user("rick", "Rick", "admin", "rick@example.com", True)
    a.state.auth.set_password(a.state.auth.invite(u.id), "a-long-admin-password")
    return a


def test_the_shop_pages_carry_their_content_for_search_engines(app: Any) -> None:
    c = TestClient(app)
    html = c.get("/shop/", headers={"accept-language": "nl"}).text
    assert "<title>" in html and "application/ld+json" in html and "FAQPage" in html
    assert "Jouw hoes" in html  # the text itself, without JavaScript
    assert c.get("/shop/configure").status_code == 200
    assert "Design your cover" in c.get("/llms.txt").text
    assert "/shop/configure" in c.get("/sitemap.xml").text
    assert "Disallow: /api/" in c.get("/robots.txt").text


def test_a_proposal_with_the_rain_check_and_an_order(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from coverapi import mailer

    monkeypatch.setattr(mailer, "configured", lambda auth: False)
    c = TestClient(app)
    q = c.post("/api/shop/quote", json={"product": "dining_set", "sizes": {"table_length_cm": 220}})
    assert q.status_code == 200, q.text
    d = q.json()
    assert d["rain"]["options"]["none"]["dry"] is False  # a flat table top holds water
    assert d["rain"]["advice"]["support"] == "balloons"
    with_b = c.post(
        "/api/shop/quote",
        json={"product": "dining_set", "sizes": {"table_length_cm": 220}, "support": "balloons"},
    ).json()
    assert with_b["price"]["total_eur"] > d["price"]["total_eur"]
    assert c.get(d["scene"]).content[:4] == b"glTF"
    order = {"quote_id": with_b["id"], "name": "Anna", "email": "anna@example.com",
             "street": "Dorpsstraat 1", "postcode": "1234 AB", "city": "Utrecht",
             "country": "NL", "terms": True}  # fmt: skip
    r = c.post("/api/shop/order", json=order)
    assert r.status_code == 200, r.text
    assert r.json()["checkout_url"] is None  # no Mollie key yet: the order waits for payment
    token = r.json()["status_url"].rsplit("/", 1)[1]
    assert c.get(f"/api/shop/order/{token}").json()["status"] == "awaiting_payment"
    assert c.post("/api/shop/order", json={**order, "terms": False}).status_code == 400
    admin = TestClient(app)
    admin.post("/api/auth/login", json={"username": "rick", "password": "a-long-admin-password"})
    assert admin.get("/api/admin/orders").json()["orders"][0]["email"] == "anna@example.com"


def test_the_cms_drafts_previews_and_publishes(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    import coverengine.ai as ai

    monkeypatch.setattr(
        ai, "ask",
        lambda params, system, user: {
            "changes": [{"path": "hero.title.nl", "value": "Nieuwe titel"},
                        {"path": "hero.title.en", "value": "New title"}],
            "summary": "the title",
        },
    )  # fmt: skip
    admin = TestClient(app)
    admin.post("/api/auth/login", json={"username": "rick", "password": "a-long-admin-password"})
    r = admin.post("/api/admin/cms/command", json={"text": "a new title please"})
    assert r.status_code == 200, r.text
    state = admin.get("/api/admin/cms").json()
    assert state["draft"]["hero"]["title"]["nl"] == "Nieuwe titel"
    assert state["live"]["hero"]["title"]["nl"] != "Nieuwe titel"  # not live before publishing
    public = TestClient(app)
    assert "Nieuwe titel" not in public.get("/shop/", headers={"accept-language": "nl"}).text
    assert "Nieuwe titel" in public.get(state["preview"], headers={"accept-language": "nl"}).text
    # Publish names the draft revision the admin checked (security audit 9 Dec 2026)
    assert admin.post("/api/admin/cms/publish", json={}).status_code == 422
    rev = {"revision": state["revision"]}
    assert admin.post("/api/admin/cms/publish", json=rev).status_code == 200
    assert "Nieuwe titel" in public.get("/shop/", headers={"accept-language": "nl"}).text
    viewer_cannot = TestClient(app).post("/api/admin/cms/command", json={"text": "hack"})
    assert viewer_cannot.status_code == 401
    auth = app.state.auth
    auth.set_password(auth.invite(auth.add_user("eddy", "Eddy", "editor").id), "a-long-editor-pw")
    editor = TestClient(app)
    editor.post("/api/auth/login", json={"username": "eddy", "password": "a-long-editor-pw"})
    seen = admin.get("/api/admin/cms").json()["revision"]  # what the admin reviewed
    monkeypatch.setattr(ai, "ask", lambda params, system, user: {
        "changes": [{"path": "hero.title.nl", "value": "Ongezien"}], "summary": "x"})  # fmt: skip
    assert editor.post("/api/admin/cms/command", json={"text": "again"}).status_code == 200
    assert editor.post("/api/admin/cms/publish", json={"revision": seen}).status_code == 403
    # the editor's change came after the admin's review: refused, never published unseen
    late = admin.post("/api/admin/cms/publish", json={"revision": seen})
    assert late.status_code == 409 and "look again" in late.json()["detail"]
    # a model answer in the wrong shape never reaches the draft
    monkeypatch.setattr(ai, "ask", lambda params, system, user: {
        "changes": [{"path": "steps", "value": "not a list"}], "summary": "x"})  # fmt: skip
    assert admin.post("/api/admin/cms/command", json={"text": "break it"}).status_code == 400
    assert isinstance(admin.get("/api/admin/cms").json()["draft"]["steps"], list)
    assert editor.get("/api/admin/shop/settings").status_code == 403


def test_the_settings_keep_the_payment_key_secret(app: Any) -> None:
    admin = TestClient(app)
    admin.post("/api/auth/login", json={"username": "rick", "password": "a-long-admin-password"})
    r = admin.put("/api/admin/shop/settings",
                  json={"payment": {"mollie_key": "test_abcdefghijklmnop1234"},
                        "company": {"name": "Covers BV"}})  # fmt: skip
    assert r.status_code == 200, r.text
    s = r.json()["settings"]
    assert (
        "abcdefghijklmnop" not in s["payment"]["mollie_key"] and s["company"]["name"] == "Covers BV"
    )
    again = admin.put("/api/admin/shop/settings", json={"payment": s["payment"]})
    assert again.json()["settings"]["payment"]["mollie_key"] == s["payment"]["mollie_key"]
    info = TestClient(app).get("/api/shop/info").json()
    assert info["settings"]["payment"] is True and "mollie_key" not in str(info["settings"])


def _catalogue(app: Any) -> None:
    import json

    models = app.state.store.models if hasattr(app.state, "store") else None
    assert models is not None
    for mid, cat, size in (("suns-dining-table-a-240", "Tafels", (2400, 1000, 760)),
                           ("suns-dining-table-b-200", "Tafels", (2000, 900, 750))):  # fmt: skip
        d = models / mid
        d.mkdir(parents=True, exist_ok=True)
        (d / "cover.json").write_text(json.dumps({"category": f"Shop › {cat}"}))
        (d / "model.json").write_text(json.dumps({"size_mm": list(size)}))


def _login(app: Any) -> TestClient:
    admin = TestClient(app)
    admin.post("/api/auth/login", json={"username": "rick", "password": "a-long-admin-password"})
    return admin


def test_the_learning_mode_a_colleague_confirms_the_match_first(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-064: in shadow mode the customer leaves an address; a colleague confirms or changes
    the proposal; the customer then sees it; the learning page counts the change."""
    from coverapi import mailer

    sent: list[tuple[str, str]] = []
    admin = _login(app)  # before the mail is on (it would ask for a mailed code)
    monkeypatch.setattr(mailer, "configured", lambda auth: True)
    monkeypatch.setattr(mailer, "send", lambda auth, to, subject, text, html=None:
                        sent.append((to, text)))  # fmt: skip
    _catalogue(app)
    c = TestClient(app)
    sizes = {"table_length_cm": 238, "table_width_cm": 100, "table_height_cm": 76}
    assert (
        c.post("/api/shop/match", json={"product": "dining_set", "sizes": sizes}).status_code == 400
    )
    r = c.post("/api/shop/match", json={"product": "dining_set", "sizes": sizes,
                                        "email": "anna@example.com", "lang": "de"})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "open" and "match" not in r.json()  # nothing before a person
    token = r.json()["token"]
    assert c.get(f"/api/shop/match/{token}").json() == {"status": "open"}
    req = admin.get("/api/admin/matches").json()["requests"][0]
    assert req["best_model"] == "suns-dining-table-a-240" and req["best_pct"] == 100.0
    a = admin.put(f"/api/admin/matches/{req['id']}", json={"chosen": "suns-dining-table-b-200"})
    assert a.json()["changed"] is True  # the colleague chose another cover: a lesson
    assert any(to == "anna@example.com" and f"/shop/de/match/{token}" in t for to, t in sent)
    seen = c.get(f"/api/shop/match/{token}").json()
    assert seen["match"]["model_id"] == "suns-dining-table-b-200"
    band = admin.get("/api/admin/learning").json()["bands"][0]
    assert band["requests"] == 1 and band["changed"] == 1


def test_auto_mode_answers_at_once_and_an_existing_cover_is_ordered(app: Any) -> None:
    _catalogue(app)
    admin = _login(app)
    admin.put("/api/admin/shop/settings", json={"matching": {"mode": "auto"}})
    c = TestClient(app)
    sizes = {"table_length_cm": 239, "table_width_cm": 99, "table_height_cm": 76}
    r = c.post("/api/shop/match", json={"product": "dining_set", "sizes": sizes}).json()
    assert r["decision"] == "existing" and r["match"]["model_id"] == "suns-dining-table-a-240"
    q = c.post("/api/shop/quote", json={"product": "dining_set", "sizes": sizes,
                                        "stock_model": "suns-dining-table-a-240",
                                        "match_token": r["token"]}).json()  # fmt: skip
    assert q["stock"]["model_id"] == "suns-dining-table-a-240"
    own = c.post("/api/shop/quote", json={"product": "dining_set", "sizes": {
        "table_length_cm": 240, "table_width_cm": 100, "table_height_cm": 76}}).json()  # fmt: skip
    assert q["sizes_cm"] == own["sizes_cm"]  # priced on the existing cover's own sizes
    order = {"quote_id": q["id"], "name": "Anna", "email": "anna@example.com",
             "street": "Dorpsstraat 1", "postcode": "1234 AB", "city": "Utrecht",
             "country": "NL", "terms": True}  # fmt: skip
    placed = c.post("/api/shop/order", json=order).json()
    oid = placed["order"]
    # not paid: no production, whoever clicks (ADR-128)
    assert admin.post(f"/api/admin/orders/{oid}/produce").status_code == 409
    _paid_by_mollie(app, oid, placed["total_eur"])
    rows = admin.get("/api/admin/orders").json()["orders"]
    assert next(r for r in rows if r["id"] == oid)["status"] == "waiting_production"
    token = placed["status_url"].rsplit("/", 1)[1]
    assert c.get(f"/api/shop/order/{token}").json()["status"] == "paid"  # to the customer
    # paid: still not in production, and no status change by hand puts it there
    hand = admin.put(f"/api/admin/orders/{oid}", json={"status": "in_production"})
    assert hand.status_code == 400
    d = app.state.store.models / "suns-dining-table-a-240"
    assert not (d / "desk.json").exists()
    assert admin.post(f"/api/admin/orders/{oid}/produce").json()["model_id"] == (
        "suns-dining-table-a-240"  # cut from its own pattern, no new model
    )
    st = json.loads((d / "desk.json").read_text())
    assert st["order"]["order"] == oid and st["status"] == "ai-checked"  # the quick approval
    q = admin.get("/api/desk").json()["items"]
    assert q[0]["id"] == "suns-dining-table-a-240" and q[0]["order"]["order"] == oid
    rows = admin.get("/api/admin/orders").json()["orders"]
    row = next(r for r in rows if r["id"] == oid)
    assert row["status"] == "in_production" and row["released_by"] == "Rick"
    # a second click and a repeated webhook change nothing
    assert admin.post(f"/api/admin/orders/{oid}/produce").json()["model_id"] == row["model_id"]
    _paid_by_mollie(app, oid, placed["total_eur"])
    rows = admin.get("/api/admin/orders").json()["orders"]
    assert next(r for r in rows if r["id"] == oid)["status"] == "in_production"


def _paid_by_mollie(app: Any, oid: int, total: float, mode: str = "none") -> None:
    """Mollie calls the webhook; the shop asks Mollie, which says: paid (no network)."""
    import io
    import sqlite3
    from unittest import mock

    with sqlite3.connect(app.state.auth.path) as db:
        db.execute("UPDATE orders SET mollie_id=? WHERE id=?", (f"tr_test{oid}", oid))
    pay = {"status": "paid", "amount": {"value": f"{total:.2f}", "currency": "EUR"},
           "metadata": {"order": oid}, "mode": mode}  # fmt: skip

    class Answer(io.BytesIO):
        def __enter__(self) -> "Answer":
            return self

        def __exit__(self, *a: object) -> None:
            return None

    with mock.patch("urllib.request.urlopen", lambda *a, **k: Answer(json.dumps(pay).encode())):
        r = TestClient(app).post("/api/shop/mollie", data={"id": f"tr_test{oid}"})
    assert r.status_code == 200, r.text


def _order_with_payment(app: Any, pid: str, total: float = 99.5) -> int:
    import sqlite3

    with sqlite3.connect(app.state.auth.path) as db:
        cur = db.execute(
            "INSERT INTO orders (created, token, status, email, data, total_eur, updated, "
            "mollie_id) VALUES (1, 't0k3n-for-the-webhook', 'awaiting_payment', "
            "'anna@example.com', '{}', ?, 1, ?)",
            (total, pid),
        )
        return int(cur.lastrowid or 0)


def _order_status(app: Any, oid: int) -> str:
    import sqlite3

    with sqlite3.connect(app.state.auth.path) as db:
        return str(db.execute("SELECT status FROM orders WHERE id=?", (oid,)).fetchone()[0])


def test_a_slow_mollie_keeps_the_rest_of_the_app_answering(
    app: Any, slow_upstream: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review H1: the webhook asks Mollie off the event loop, so a probe request is answered
    while Mollie still thinks; the payment is booked once Mollie answers."""
    from coverapi import mailer

    monkeypatch.setattr(mailer, "configured", lambda auth: False)
    oid = _order_with_payment(app, "tr_slowmollie1")
    pay = {"status": "paid", "amount": {"value": "99.50", "currency": "EUR"},
           "metadata": {"order": oid}, "mode": "none"}  # fmt: skip
    upstream = slow_upstream(json.dumps(pay).encode())
    hook, probe = upstream.race(app, "POST", "/api/shop/mollie", data={"id": "tr_slowmollie1"})
    assert probe.status_code == 200
    assert upstream.freed == [True], "the probe waited for Mollie: the event loop was blocked"
    assert hook.status_code == 200, hook.text
    assert upstream.urls == ["https://api.mollie.com/v2/payments/tr_slowmollie1"]
    assert _order_status(app, oid) == "waiting_production"


def test_a_webhook_for_a_payment_mollie_does_not_know_is_answered_and_changes_nothing(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review H1: Mollie answers 404 for an id that is not a payment: 200 (no 500, so no
    retries that make us ask again), no order touched, no mail."""
    import urllib.error
    from email.message import Message

    from coverapi import mailer

    sent: list[Any] = []
    monkeypatch.setattr(mailer, "queue", lambda *a, **k: sent.append(a))
    oid = _order_with_payment(app, "tr_ourpayment1")

    def not_found(req: Any, *a: Any, **k: Any) -> Any:
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", Message(), None)

    monkeypatch.setattr("urllib.request.urlopen", not_found)
    r = TestClient(app).post("/api/shop/mollie", data={"id": "tr_unknown1234"})
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert _order_status(app, oid) == "awaiting_payment" and sent == []

    def down(req: Any, *a: Any, **k: Any) -> Any:  # Mollie itself in trouble: let it retry
        raise urllib.error.HTTPError(req.full_url, 503, "Unavailable", Message(), None)

    monkeypatch.setattr("urllib.request.urlopen", down)
    client = TestClient(app, raise_server_exceptions=False)
    assert client.post("/api/shop/mollie", data={"id": "tr_ourpayment1"}).status_code == 500
    assert _order_status(app, oid) == "awaiting_payment"


def test_a_mollie_test_payment_is_never_produced_by_accident(app: Any) -> None:
    """Security review 10 Dec 2026 (F7, ADR-172): with a test_ key a Mollie test checkout says
    "paid" without money. The order records the mode; Send to production refuses it unless an
    admin sends it on purpose; a shop with its domain set says so in the config warnings."""
    from coverapi import config_checks

    _catalogue(app)
    admin = _login(app)
    admin.put("/api/admin/shop/settings", json={"matching": {"mode": "auto"}})
    c = TestClient(app)
    sizes = {"table_length_cm": 239, "table_width_cm": 99, "table_height_cm": 76}
    r = c.post("/api/shop/match", json={"product": "dining_set", "sizes": sizes}).json()
    q = c.post("/api/shop/quote", json={"product": "dining_set", "sizes": sizes,
                                        "stock_model": "suns-dining-table-a-240",
                                        "match_token": r["token"]}).json()  # fmt: skip
    order = {"quote_id": q["id"], "name": "Anna", "email": "anna@example.com",
             "street": "Dorpsstraat 1", "postcode": "1234 AB", "city": "Utrecht",
             "country": "NL", "terms": True}  # fmt: skip
    placed = c.post("/api/shop/order", json=order).json()
    oid = placed["order"]
    key = {"mollie_key": "test_abcdefgh12345678"}  # the shop takes Mollie test payments
    assert admin.put("/api/admin/shop/settings", json={"payment": key}).status_code == 200
    _paid_by_mollie(app, oid, placed["total_eur"], mode="test")
    row = next(r for r in admin.get("/api/admin/orders").json()["orders"] if r["id"] == oid)
    assert row["status"] == "waiting_production" and row["data"]["payment_mode"] == "test"
    r = admin.post(f"/api/admin/orders/{oid}/produce")
    assert r.status_code == 409 and "TEST payment" in r.json()["detail"]
    d = app.state.store.models / "suns-dining-table-a-240"
    assert not (d / "desk.json").exists()  # nothing made
    # an admin's deliberate test run
    r = admin.post(f"/api/admin/orders/{oid}/produce?test_payment=true")
    assert r.status_code == 200 and r.json()["model_id"] == "suns-dining-table-a-240"

    def mollie() -> list[str]:
        return [w["text"] for w in config_checks.warnings(app.state.auth)
                if w["key"] == "config:mollie"]  # fmt: skip

    assert mollie() == []  # no domain: not a live shop
    admin.put("/api/admin/shop/settings", json={"domain": "shop.example"})
    texts = mollie()
    assert any("Mollie test_ key" in t for t in texts), texts


def test_the_shop_speaks_every_language_and_the_ai_fills_them_in(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import coverengine.ai as ai

    def fake(params: Any, system: str, user: str) -> dict[str, Any]:
        import json

        texts = json.loads(user)["texts"]
        return {"texts": {k: {x: f"[{x}] {v.get('en', '')}" for x in ("de", "fr")}
                          for k, v in texts.items()}}  # fmt: skip

    monkeypatch.setattr(ai, "ask", fake)
    admin = _login(app)
    out = admin.post("/api/admin/cms/translate").json()
    assert out["translated"] > 50  # the texts and the buttons, in German and French
    rev = admin.get("/api/admin/cms").json()["revision"]
    admin.post("/api/admin/cms/publish", json={"revision": rev})
    c = TestClient(app)
    html = c.get("/shop/de/").text
    assert '<html lang="de">' in html and "[de] Your cover." in html
    assert 'hreflang="fr"' in html and 'hreflang="x-default"' in html
    assert "/shop/de/configure" in c.get("/sitemap.xml").text
    words = c.get("/api/shop/info").json()["content"]["ui"]["words"]
    assert words["match_title"]["fr"].startswith("[fr]")


def test_the_fit_question_after_delivery(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    import sqlite3
    import time

    from coverapi import mailer

    sent: list[str] = []
    admin = _login(app)
    monkeypatch.setattr(mailer, "configured", lambda auth: True)
    monkeypatch.setattr(mailer, "send", lambda auth, to, subject, text, html=None:
                        sent.append(text))  # fmt: skip
    settings = {"domain": "shop.example.com", "fit_mail": {"enabled": True, "days": 14}}
    admin.put("/api/admin/shop/settings", json=settings)
    c = TestClient(app)
    q = c.post("/api/shop/quote", json={"product": "item", "sizes": {}}).json()
    order = {"quote_id": q["id"], "name": "Anna", "email": "anna@example.com",
             "street": "Dorpsstraat 1", "postcode": "1234 AB", "city": "Utrecht",
             "country": "NL", "terms": True}  # fmt: skip
    oid = c.post("/api/shop/order", json=order).json()["order"]
    with sqlite3.connect(app.state.auth.path) as db:  # shipped three weeks ago
        db.execute("UPDATE orders SET status='shipped', updated=? WHERE id=?",
                   (time.time() - 21 * 86400, oid))  # fmt: skip
    assert app.state.fit_mails() == 1 and app.state.fit_mails() == 0  # once only
    token = next(t for t in sent if "/fit/" in t).split("/fit/")[1].split()[0]
    assert c.post(f"/api/shop/fit/{token}", json={"score": 4, "comment": "past goed"}).json()["ok"]
    photo = c.post(f"/api/shop/fit/{token}/photo", content=b"\x89PNG\r\n\x1a\n" + b"0" * 100)
    assert photo.status_code == 200
    fb = admin.get("/api/admin/feedback").json()["feedback"][0]
    assert fb["score"] == 4 and fb["photo"] == f"order-{oid}.png"
    assert "model_id" in fb  # the order's cover once produced (Work → Workshop, ADR-124)


def test_the_film_is_served_with_byte_ranges(app: Any) -> None:
    """ADR-065: the welcome film from data/media, in parts (Safari asks for ranges)."""
    media = app.state.store.root / "media"
    media.mkdir(parents=True, exist_ok=True)
    (media / "welcome.mp4").write_bytes(bytes(range(256)) * 40)
    c = TestClient(app)
    r = c.get("/media/welcome.mp4", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100
    assert c.get("/media/../app.db").status_code == 404
    assert c.get("/media/other.exe").status_code == 404


def test_the_home_film_comes_in_av1_and_h264_with_a_poster(app: Any) -> None:
    """ADR-108: the hero film in two codecs and its poster reach the page through the settings;
    the media names it uses are served."""
    admin = _login(app)
    film = {"film_url": "/media/hero-kota1-h264.mp4", "film_av1": "/media/hero-kota1-av1.mp4",
            "film_poster": "/media/hero-kota1.jpg"}  # fmt: skip
    assert admin.put("/api/admin/shop/settings", json=film).status_code == 200
    got = TestClient(app).get("/api/shop/info").json()["settings"]
    assert {k: got[k] for k in film} == film
    media = app.state.store.root / "media"
    media.mkdir(parents=True, exist_ok=True)
    for name in ("hero-kota1-h264.mp4", "hero-kota1-av1.mp4", "hero-kota1.jpg", "hero-kota1.webp"):
        (media / name).write_bytes(b"x" * 10)
        assert TestClient(app).get(f"/media/{name}").status_code == 200


def test_the_website_reaches_the_studio_with_its_key_and_the_public_does_not(app: Any) -> None:
    """ADR-066: the website (its own domain, a Cloudflare Worker) uses the studio's shop with a
    key; with the link closed, the public is sent to the website and the API refuses them."""
    admin = _login(app)
    key = admin.post("/api/admin/shop/link-key").json()["key"]
    admin.put("/api/admin/shop/settings",
              json={"domain": "hoezen.example", "website_link": {"closed": True}})  # fmt: skip
    public = TestClient(app)
    r = public.get("/shop/de/configure", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "https://hoezen.example/de/configure"
    assert public.post("/api/shop/quote", json={"product": "item"}).status_code == 403
    assert "Disallow: /" in public.get("/robots.txt").text
    site = TestClient(app, headers={"x-link-key": key, "x-client-ip": "203.0.113.9"})
    html = site.get("/shop/de/").text
    assert 'rel="canonical" href="https://hoezen.example/de/"' in html
    assert site.post("/api/shop/quote", json={"product": "item"}).status_code == 200
    assert "https://hoezen.example/configure" in site.get("/sitemap.xml").text
    wrong = TestClient(app, headers={"x-link-key": "not-the-key"})
    assert wrong.post("/api/shop/quote", json={"product": "item"}).status_code == 403
    assert admin.get("/shop/?preview=x").status_code == 200  # colleagues still see the preview


def test_the_story_is_only_for_its_own_model(app: Any) -> None:
    """ADR-067: the scroll story's data comes for the one model set (no other model leaks)."""
    c = TestClient(app)
    assert c.get("/api/shop/story/suns-other.json").status_code == 404
    info = c.get("/api/shop/info").json()
    assert info["settings"]["story_model"] == "suns-2-seater-kota"
    assert info["settings"]["home_story"] is False  # the live home stays until switched on
    assert len(info["content"]["story"]["chapters"]) == 6


LEGAL_PAGES = ("terms", "privacy", "returns", "cookies", "contact", "warranty")


def test_every_consumer_page_is_public_and_the_legal_drafts_say_so(app: Any) -> None:
    """ADR-103: every consumer page answers without a login; a legal page without the owner's
    own text shows our draft, marked "to approve", with the company's details filled in (or a
    "to fill in" mark); the owner's own text replaces the draft."""
    c = TestClient(app)  # no login (the served app requires one for the studio)
    for page in ("", "configure", *LEGAL_PAGES, "en/", "de/configure", "en/returns"):
        r = c.get(f"/shop/{page}")
        assert r.status_code == 200, page
    terms = c.get("/shop/terms").text
    assert "CONCEPT — TER GOEDKEURING" in terms and "6:230p" in terms
    assert "[nog in te vullen: KvK-nummer]" in terms
    assert "<title>Algemene voorwaarden · " in terms
    en = c.get("/shop/en/returns").text
    assert "DRAFT — TO APPROVE" in en and "14 days" in en
    admin = _login(app)
    admin.put("/api/admin/shop/settings", json={"company": {"kvk": "12345678", "name": "Hoes BV"}})
    assert "KvK 12345678" in c.get("/shop/terms").text
    legal = c.get("/api/shop/info").json()["content"]["legal"]
    assert set(LEGAL_PAGES) <= set(legal)
    assert legal["privacy"]["nl"].startswith("CONCEPT") and "Hoes BV" in legal["privacy"]["nl"]
    app.state.site.change([{"path": "legal.terms.nl", "value": "Onze eigen voorwaarden."}])
    app.state.site.publish("rick")
    terms = c.get("/shop/terms").text
    assert "Onze eigen voorwaarden." in terms and "CONCEPT" not in terms


def test_search_engines_see_each_page_once_and_never_a_customer_s_own(app: Any) -> None:
    """ADR-103: a title, a description, a canonical address, hreflang and Open Graph per page;
    an unknown address is a real 404; an order's own page is never indexed."""
    c = TestClient(app)
    html = c.get("/shop/en/privacy").text
    assert "<title>Privacy statement · " in html
    assert 'rel="canonical" href="http://testserver/shop/en/privacy"' in html
    assert 'hreflang="de" href="http://testserver/shop/de/privacy"' in html
    assert 'hreflang="x-default"' in html
    assert 'property="og:image" content="http://testserver/brand/og-shop.png"' in html
    assert 'property="og:locale" content="en_GB"' in html
    assert 'name="twitter:card"' in html and 'name="robots"' not in html
    missing = c.get("/shop/studio")
    assert missing.status_code == 404 and 'name="robots" content="noindex"' in missing.text
    assert c.get("/shop/de/index.html").status_code == 404
    order = c.get("/shop/order/abcdefghijkl")
    assert order.status_code == 200 and order.headers["x-robots-tag"] == "noindex"
    assert 'rel="canonical"' not in order.text


def test_the_website_s_robots_and_sitemap(app: Any) -> None:
    """ADR-103: the website's robots.txt allows the shop and keeps the API, the business shop
    and the customers' own pages out; the sitemap lists every public page in every language
    with its alternates."""
    admin = _login(app)
    key = admin.post("/api/admin/shop/link-key").json()["key"]
    admin.put("/api/admin/shop/settings", json={"domain": "hoezen.example"})
    site = TestClient(app, headers={"x-link-key": key, "x-client-ip": "203.0.113.9"})
    robots = site.get("/robots.txt").text
    assert "Allow: /\n" in robots
    for path in ("/api/", "/b2b", "/order/", "/*/order/", "/match/", "/fit/"):
        assert f"Disallow: {path}\n" in robots
    assert "Sitemap: https://hoezen.example/sitemap.xml" in robots
    xml = site.get("/sitemap.xml").text
    for page in LEGAL_PAGES:
        assert f"<loc>https://hoezen.example/{page}</loc>" in xml
        assert f"<loc>https://hoezen.example/fr/{page}</loc>" in xml
    assert 'hreflang="de" href="https://hoezen.example/de/returns"' in xml
    assert "order/" not in xml and "b2b" not in xml


def test_the_public_endpoints_hold_their_limits_and_refuse_bots(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR-103: the honeypot refuses a bot; the order, the quote and Mollie's webhook each have
    a per-visitor limit (through the website: the visitor's own address)."""
    from coverapi import mailer

    monkeypatch.setattr(mailer, "configured", lambda auth: False)
    c = TestClient(app)
    q = c.post("/api/shop/quote", json={"product": "item"}).json()
    order = {"quote_id": q["id"], "name": "Anna", "email": "anna@example.com",
             "street": "Dorpsstraat 1", "postcode": "1234 AB", "city": "Utrecht",
             "country": "NL", "terms": True}  # fmt: skip
    assert c.post("/api/shop/order", json={**order, "website": "http://spam"}).status_code == 400
    bot = c.post("/api/shop/match", json={"product": "item", "sizes": {}, "website": "x"})
    assert bot.status_code == 400
    codes = [c.post("/api/shop/order", json=order).status_code for _ in range(10)]
    assert codes[-1] == 429 and codes[0] == 200  # 10 a minute, the bot's try counted too
    hooks = [c.post("/api/shop/mollie", data={"id": "nonsense"}).status_code for _ in range(61)]
    assert hooks[0] == 400 and hooks[-1] == 429
    assert c.post("/api/shop/quote", json={"product": "item"}).status_code == 200  # its own count
    info = c.get("/api/shop/info").json()["settings"]
    assert info["payment_mode"] == "none" and info["indicative"] is True


def test_the_mode_of_payments_follows_the_key_s_prefix() -> None:
    from coverapi.shop import payment_mode

    assert payment_mode({"payment": {"mollie_key": "test_abc"}}) == "test"
    assert payment_mode({"payment": {"mollie_key": "live_abc"}}) == "live"
    assert payment_mode({"payment": {"mollie_key": ""}}) == "none"


def test_the_3d_files_travel_packed(app: Any) -> None:
    """ADR-106: a GLB goes gzip-packed to a browser that takes it (the edge does not pack model
    types), and as it is to one that does not; the edge and the browser may keep it."""
    import gzip

    c = TestClient(app)
    packed = c.get("/api/shop/demo.glb", headers={"accept-encoding": "gzip"})
    assert packed.headers["content-encoding"] == "gzip"
    assert "Accept-Encoding" in packed.headers["vary"]
    plain = c.get("/api/shop/demo.glb", headers={"accept-encoding": "identity"})
    assert "content-encoding" not in plain.headers
    assert plain.content[:4] == b"glTF" and packed.content == plain.content  # unpacked by httpx
    assert len(gzip.compress(plain.content)) < len(plain.content) / 2
    q = c.post("/api/shop/quote", json={"product": "dining_set", "sizes": {}}).json()
    scene = c.get(q["scene"], headers={"accept-encoding": "gzip"})
    assert scene.content[:4] == b"glTF" and "max-age" in scene.headers["cache-control"]


def test_a_barbecue_cover_in_the_shop_and_our_own_for_a_big_green_egg(app: Any) -> None:
    """ADR-119: the barbecues are products of their own; an approved catalogue BBQ cover is
    offered as "we already make a cover for your Big Green Egg Large in nest"."""
    import json

    from coverengine import bbq
    from coverengine import quote as q

    admin = _login(app)
    admin.put("/api/admin/shop/settings", json={"bbq_enabled": True})  # the owner turned them on
    c = TestClient(app)
    info = c.get("/api/shop/info").json()
    assert info["settings"]["bbq_enabled"] is True
    assert info["options"]["products"]["bbq_kamado"]["group"] == "bbq"
    assert info["content"]["ui"]["words"]["bbq_cold"]["de"]
    own = c.post("/api/shop/quote", json={"product": "bbq_gas", "sizes": {}}).json()
    assert own["pieces"] == 8 and own["rain"]["options"]["none"]["dry"]
    assert c.get(own["scene"]).status_code == 200
    # a Big Green Egg Large in nest of our range, approved at the Desk
    d = app.state.store.models / "bbq-bge-large-nest"
    d.mkdir(parents=True)
    defaults = {k: v for k, (v, _, _) in q.PRODUCTS["bbq_kamado"]["fields"].items()}
    size = bbq.plan_cm("bbq_kamado", defaults)
    (d / "cover.json").write_text(json.dumps({"category": "BBQ › Kamado", "match": {
        "kind": "bbq_kamado", "name": "Big Green Egg Large in nest"}}))  # fmt: skip
    (d / "model.json").write_text(json.dumps({"size_mm": [size[1] * 10, size[0] * 10,
                                                          size[2] * 10]}))  # fmt: skip
    (d / "desk.json").write_text(json.dumps({"status": "approved"}))
    admin.put("/api/admin/shop/settings", json={"matching": {"mode": "auto"}})
    r = c.post("/api/shop/match", json={"product": "bbq_kamado", "sizes": defaults}).json()
    assert r["decision"] == "existing" and r["match"]["name"] == "Big Green Egg Large in nest"
    stock = c.post("/api/shop/quote", json={"product": "bbq_kamado", "sizes": defaults,
                                            "stock_model": "bbq-bge-large-nest",
                                            "match_token": r["token"]}).json()  # fmt: skip
    assert stock["stock"]["model_id"] == "bbq-bge-large-nest"


def test_the_barbecues_stay_off_the_live_shop_until_turned_on(app: Any) -> None:
    """ADR-119: `bbq_enabled` is off by default: no Barbecue choice, no BBQ quote, match or
    public API; the preview website (preview.<domain>, through the Worker) always has them."""
    import json

    c = TestClient(app)
    info = c.get("/api/shop/info").json()
    assert info["settings"]["bbq_enabled"] is False
    assert not [k for k in info["options"]["products"] if k.startswith("bbq_")]
    assert "sofa" in info["options"]["products"]
    assert c.post("/api/shop/quote", json={"product": "bbq_gas", "sizes": {}}).status_code == 400
    assert c.post("/api/shop/match", json={"product": "bbq_kamado", "sizes": {}}).status_code == 400
    assert c.post("/api/shop/quote", json={"product": "sofa", "sizes": {}}).status_code == 200
    admin = _login(app)  # the public API (ADR-061) as our own configurator page calls it
    assert not [k for k in admin.get("/api/public/v1/options").json()["products"]
                if k.startswith("bbq_")]  # fmt: skip
    # the preview website, through the Worker with its key: on, so the owner can try them
    key = admin.post("/api/admin/shop/link-key").json()["key"]
    preview = TestClient(app, headers={"x-link-key": key, "x-forwarded-host": "preview.example"})
    pinfo = preview.get("/api/shop/info").json()
    assert pinfo["settings"]["bbq_enabled"] is True and "bbq_gas" in pinfo["options"]["products"]
    assert preview.post("/api/shop/quote", json={"product": "bbq_gas"}).status_code == 200
    # a preview host without the Worker's key, or the live site's host: still off
    fake = TestClient(app, headers={"x-forwarded-host": "preview.example"})
    assert fake.post("/api/shop/quote", json={"product": "bbq_gas"}).status_code == 400
    live = TestClient(app, headers={"x-link-key": key, "x-forwarded-host": "shop.example"})
    assert live.post("/api/shop/quote", json={"product": "bbq_gas"}).status_code == 400
    # the preview build's overlay turns the choice on in the page as well
    root = Path(__file__).resolve().parents[3]
    overlay = json.loads((root / "apps/site/preview-overlay.json").read_text())
    assert overlay["settings"]["bbq_enabled"] is True
    # the owner turns them on: everyone has them
    admin.put("/api/admin/shop/settings", json={"bbq_enabled": True})
    assert c.post("/api/shop/quote", json={"product": "bbq_gas"}).status_code == 200
    assert "bbq_gas" in c.get("/api/shop/info").json()["options"]["products"]


@pytest.mark.parametrize("configured,success", [(False, False), (True, False), (True, True)])
def test_shop_turnstile(
    app: Any, monkeypatch: pytest.MonkeyPatch, configured: bool, success: bool
) -> None:
    import io
    from urllib.parse import parse_qs

    from coverapi import shop

    monkeypatch.delenv("TURNSTILE_SECRET_KEY", raising=False)
    if configured:
        monkeypatch.setenv("TURNSTILE_SECRET_KEY", "test-secret")
    monkeypatch.setenv("TURNSTILE_SITE_KEY", "public-key")
    calls = []

    def verify(req: Any, timeout: int) -> Any:
        assert timeout == 5
        assert req.full_url == "https://challenges.cloudflare.com/turnstile/v0/siteverify"
        fields = parse_qs(req.data.decode())
        assert fields["response"] == ["test-token"]
        assert "remoteip" in fields
        calls.append(True)
        return io.BytesIO(json.dumps({"success": success}).encode())

    monkeypatch.setattr(shop.urllib.request, "urlopen", verify)
    c = TestClient(app)
    settings = c.get("/api/shop/info").json()["settings"]
    assert settings["turnstile_site_key"] == "public-key"
    assert "test-secret" not in json.dumps(settings)
    monkeypatch.delenv("TURNSTILE_SITE_KEY")
    assert c.get("/api/shop/info").json()["settings"]["turnstile_site_key"] == ""
    q = c.post("/api/shop/quote", json={"product": "item", "sizes": {"length_cm": 60}}).json()
    order = {
        "quote_id": q["id"],
        "name": "Anna",
        "email": "anna@example.com",
        "street": "Street 1",
        "postcode": "1234 AB",
        "city": "Utrecht",
        "country": "NL",
        "terms": True,
        "turnstile": "test-token",
    }
    match = {"product": "item", "sizes": {}, "email": "anna@example.com", "turnstile": "test-token"}
    for endpoint, body in [("order", order), ("match", match)]:
        r = c.post(f"/api/shop/{endpoint}", json=body)
        assert r.status_code == (400 if configured and not success else 200), r.text
        if configured and not success:
            assert r.json()["detail"] == "please try again"
    assert len(calls) == (2 if configured else 0)


def test_shop_turnstile_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from coverapi import shop

    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "test-secret")

    def failed(*args: Any, **kwargs: Any) -> Any:
        raise OSError("offline")

    monkeypatch.setattr(shop.urllib.request, "urlopen", failed)
    assert not shop.turnstile_ok("token", "127.0.0.1")
    assert not shop.turnstile_ok(None, "127.0.0.1")
    monkeypatch.delenv("TURNSTILE_SECRET_KEY")
    assert shop.turnstile_ok(None, "127.0.0.1")


@pytest.mark.parametrize("success", [False, True])
def test_shop_turnstile_verification(monkeypatch: pytest.MonkeyPatch, success: bool) -> None:
    import io

    from coverapi import shop

    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "test-secret")
    monkeypatch.setattr(
        shop.urllib.request,
        "urlopen",
        lambda req, timeout: io.BytesIO(json.dumps({"success": success}).encode()),
    )
    assert shop.turnstile_ok("test-token", "127.0.0.1") is success


def test_turnstile_spares_the_automatic_match_and_a_checkout_retry(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A token works once: the configurator's own look-up asks none, and a retry of the same
    checkout (its idempotency key) gets the first order without being asked again."""
    import io

    from coverapi import shop

    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "test-secret")
    seen: list[str] = []

    def verify(req: Any, timeout: int) -> Any:
        seen.append(req.data.decode())
        return io.BytesIO(json.dumps({"success": len(seen) == 1}).encode())

    monkeypatch.setattr(shop.urllib.request, "urlopen", verify)
    c = TestClient(app)
    looked = c.post("/api/shop/match", json={"product": "item", "sizes": {}})
    assert looked.json().get("detail") != "please try again" and not seen  # no token asked
    q = c.post("/api/shop/quote", json={"product": "item", "sizes": {"length_cm": 60}}).json()
    order = {"quote_id": q["id"], "name": "Anna", "email": "anna@example.com",
             "street": "Street 1", "postcode": "1234 AB", "city": "Utrecht", "country": "NL",
             "terms": True, "turnstile": "once", "idempotency_key": "k" * 24}  # fmt: skip
    first = c.post("/api/shop/order", json=order)
    again = c.post("/api/shop/order", json=order)
    assert first.status_code == again.status_code == 200, again.text
    assert first.json()["order"] == again.json()["order"] and again.json()["repeat"]
    assert len(seen) == 1 and first.json()["total_eur"] > 0
