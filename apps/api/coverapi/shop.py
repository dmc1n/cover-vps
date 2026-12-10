"""The cover webshop's back end (ADR-062, docs/plans/cover-webshop.md): its settings, the
site's content with the AI CMS (draft, preview, live, history), the configurator's proposals
with the rain check, orders with Mollie payments, and an order's way into production. Also
(ADR-064): the site in several languages (DeepSeek translates), and the customer's sizes matched
against the covers we already make, with a learning mode (a colleague confirms first) and the
fit question after delivery.

Everything the owner has not given yet is a setting on the admin page (Shop settings). Empty
settings show as placeholders in the shop, and payments work as soon as a Mollie key is set.
"""

from __future__ import annotations

import copy
import gzip
import json
import logging
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from coverapi import shipping as delivery
from coverapi import shop_legal
from coverapi.match_list import STOCK_MODEL

log = logging.getLogger("coverapi.shop")
SHOP_SETTING = "shop"
PREVIEW_SETTING = "shop_preview_token"
MOLLIE_API = "https://api.mollie.com/v2"
SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
SITEMAP_PAGES = ("", "configure", "terms", "privacy", "returns", "cookies", "contact", "warranty")


def turnstile_ok(token: str | None, ip: str) -> bool:
    """Cloudflare Turnstile (QUESTIONS 32, ADR-136): verified only when the secret is set
    (deploy/.env); then a missing token, a refusal or no answer is False. The secret and
    Cloudflare's error codes are never shown or logged."""
    from coverapi.security import env_value

    secret = env_value("TURNSTILE_SECRET_KEY")
    if not secret:
        return True
    if not token:
        return False
    body = urllib.parse.urlencode({"secret": secret, "response": token, "remoteip": ip}).encode()
    req = urllib.request.Request(
        "https://challenges.cloudflare.com/turnstile/v0/siteverify", data=body, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as response:  # noqa: S310 - Cloudflare HTTPS API
            return json.load(response).get("success") is True
    except (OSError, ValueError, AttributeError):
        return False


GZIP_FROM_BYTES = 1024  # smaller files are not worth packing
GZIP_LEVEL = 6


def model_response(request: Request, data: bytes, media_type: str, cache: str) -> Response:
    """A 3D file (a GLB, the story's points) packed with gzip when the browser takes it
    (ADR-106). Meshes shrink to about a third, and the edge does not pack model types itself."""
    headers = {"Cache-Control": cache, "Vary": "Accept-Encoding"}
    if len(data) > GZIP_FROM_BYTES and "gzip" in request.headers.get("accept-encoding", ""):
        data = gzip.compress(data, compresslevel=GZIP_LEVEL, mtime=0)
        headers["Content-Encoding"] = "gzip"
    return Response(data, media_type=media_type, headers=headers)


# Every setting the shop needs; empty means "still to fill in" (the admin page shows them).
SHOP_DEFAULTS: dict[str, Any] = {
    "company": {
        "name": "",
        "legal_name": "",
        "kvk": "",
        "vat_number": "",
        "street": "",
        "postcode": "",
        "city": "",
        "country": "NL",
        "email": "",
        "phone": "",
        "iban": "",
    },  # fmt: skip
    "domain": "",
    "prices": {
        "confirmed": False,
        "fabric_eur_per_m": None,
        "labour_eur_per_hour": None,
        "vent_eur": None,
        "cord_eur_per_m": None,
        "balloon_eur": None,
        "frame_eur": None,
        "markup_pct": None,
        "vat_pct": None,
    },  # fmt: skip
    "shipping": [
        {"country": "NL", "name": "Netherlands", "eur": None},
        {"country": "BE", "name": "Belgium", "eur": None},
        {"country": "DE", "name": "Germany", "eur": None},
    ],
    "payment": {"mollie_key": "", "bank_transfer": True},
    "products": {
        "balloon": {"name": "Support balloon", "size": "", "photo": ""},
        "frame": {"name": "Cover frame", "size": "", "photo": ""},
    },  # fmt: skip
    "colours": "",
    "film_url": "",  # the home page's film, H.264 (/media/<file>.mp4)
    "film_av1": "",  # the same film in AV1, played where the browser can (ADR-108)
    "film_poster": "",
    "logo_url": "",
    "og_image": "",  # the picture when the shop is shared (1200x630); empty: /brand/og-shop.png
    "home_story": False,  # the scroll story as the home page (on: live; preview.<domain> always)
    "story_model": "suns-2-seater-kota",  # the catalogue model the scroll story shows (ADR-067)
    # the scroll story's media (/media/<file>): the film, the frames, a clip per work item (and
    # <clip>_av1, <clip>_poster), the closing villa film (ADR-121)
    "story_media": {"hero": "", "rain": "", "measure": "", "cut": "", "sew": "", "pack": ""},
    "notify_email": "",
    "languages": "nl,en,de,fr",
    "matching": {
        "mode": "shadow",
        "threshold_pct": None,
        "choice_pct": None,
        "stock_discount_pct": None,
    },  # fmt: skip
    # an existing cover's delivery promise per language (ADR-118); empty: not shown. Never shown
    # for a made-to-measure cover, which has a production time
    "stock_delivery_note": {"nl": "", "en": "", "de": "", "fr": ""},
    # the barbecues in the configurator, its quotes, matching and B2B (ADR-119): off until the
    # owner has set their prices; the preview site (preview.<domain>) always has them
    "bbq_enabled": False,
    # the API for AI agents (/api/v2), llms-full.txt, the measuring guide and the cover pages
    # (ADR-139): off on the live shop until the owner's go; the preview site always has them
    "agent_api_enabled": False,
    # the dealer embed (ADR-150): our configurator on dealers' own websites; off on the live
    # shop until the owner's go; the preview site and colleagues always have it
    "dealer_embed_enabled": False,
    # a made-to-measure cover's lead time per language, as the agent API states it (ADR-139);
    # empty: the API says it is confirmed after the order (never a made-up time)
    "custom_lead_time": {"nl": "", "en": "", "de": "", "fr": ""},
    "fit_mail": {"enabled": False, "days": 14},
    # ADR-066: the website runs elsewhere (its own domain, on Cloudflare) and reaches this
    # server through a key; closed: the shop here answers only the website and colleagues
    "website_link": {"closed": False},
}
LINK_SETTING = "shop_link_key"  # the website's key, hashed
LINK_HEADER = "x-link-key"
# The website's host as the Worker answered for it (preview.<domain> or the shop's domain).
# Caddy (deploy/Caddyfile) replaces an incoming X-Forwarded-Host with its own host
# (covers.suns.nu: it trusts no proxy), so the Worker sends the host in this header too.
SITE_HOST_HEADER = "x-site-host"
UI_JSON = Path(__file__).resolve().parents[3] / "config" / "shop_ui.json"
LANG_NAMES = {"nl": "Dutch", "en": "English", "de": "German (informal du)",
              "fr": "French (vous)", "es": "Spanish", "it": "Italian", "da": "Danish",
              "sv": "Swedish", "no": "Norwegian", "pl": "Polish", "pt": "Portuguese"}  # fmt: skip

# The site's text, NL and EN; the AI CMS edits this (draft), a person publishes it (live).
CONTENT_DEFAULTS: dict[str, Any] = {
    "meta": {
        "title": {
            "nl": "Hoezen op maat voor je tuinmeubels",
            "en": "Made-to-measure covers for your garden furniture",
        },
        "description": {
            "nl": "Ontwerp in een paar minuten je eigen hoes op maat: geef de maten, "
            "zie hem in 3D, zie waar de regen heen loopt, en bestel.",
            "en": "Design your own made-to-measure cover in minutes: give the sizes, "
            "see it in 3D, see where the rain goes, and order.",
        },
    },
    "hero": {
        "title": {"nl": "Jouw hoes. Precies op maat.", "en": "Your cover. Made to measure."},
        "subtitle": {
            "nl": "Vul de maten in, zie je hoes in 3D en zie waar de regen naartoe "
            "loopt. Wij snijden en naaien hem voor je.",
            "en": "Fill in the sizes, see your cover in 3D and where the rain runs. "
            "We cut and sew it for you.",
        },
        "cta": {"nl": "Ontwerp je hoes", "en": "Design your cover"},
    },
    "steps": [
        {
            "title": {"nl": "Maten invullen", "en": "Give the sizes"},
            "text": {
                "nl": "Een paar grove maten van je set zijn genoeg.",
                "en": "A few rough sizes of your set are enough.",
            },
        },
        {
            "title": {"nl": "Zien in 3D", "en": "See it in 3D"},
            "text": {
                "nl": "Je hoes over je meubels, met de regen erop: je ziet of het water afloopt.",
                "en": "Your cover over your furniture, with the rain on it: you see that the "
                "water runs off.",
            },
        },
        {
            "title": {"nl": "Op maat gesneden", "en": "Cut to measure"},
            "text": {
                "nl": "Onze software maakt het patroon, de snijtafel snijdt het met weinig afval.",
                "en": "Our software makes the pattern; the cutting table cuts it with little "
                "waste.",
            },
        },
        {
            "title": {"nl": "Genaaid en bezorgd", "en": "Sewn and delivered"},
            "text": {
                "nl": "In onze werkplaats genaaid en bij je thuis bezorgd.",
                "en": "Sewn in our workshop and delivered to your door.",
            },
        },
    ],
    "green": {
        "title": {"nl": "Zo groen werken we", "en": "How green we work"},
        "points": [
            {
                "nl": "Alleen op bestelling gemaakt: geen voorraad, geen overproductie.",
                "en": "Made only to order: no stock, no overproduction.",
            },
            {
                "nl": "De snijtafel legt de stukken zo dat er zo min mogelijk stof overblijft.",
                "en": "The cutting table lays the pieces so as little fabric as possible is left.",
            },
            {
                "nl": "Duurzame, PFAS-vrije stof die jaren meegaat.",
                "en": "Durable, PFAS-free fabric that lasts for years.",
            },
            {"nl": "Lokaal gemaakt, en te repareren.", "en": "Made locally, and repairable."},
        ],
    },
    "faq": [
        {
            "q": {
                "nl": "Hoe nauwkeurig moeten mijn maten zijn?",
                "en": "How exact must my sizes be?",
            },
            "a": {
                "nl": "Grove maten op de centimeter zijn genoeg: wij geven de hoes een paar "
                "centimeter ruimte.",
                "en": "Rough sizes to the centimetre are enough: we give the cover a few "
                "centimetres of room.",
            },
        },
        {
            "q": {
                "nl": "Waarom ballonnen onder een tafelhoes?",
                "en": "Why balloons under a table cover?",
            },
            "a": {
                "nl": "Op een vlakke tafel blijft regen staan. Een ballon tilt het midden op, "
                "zodat het water afloopt. De configurator laat het zien.",
                "en": "Rain stays on a flat table. A balloon lifts the middle so the water runs "
                "off. The configurator shows it.",
            },
        },
        {
            "q": {
                "nl": "Kan ik een hoes op maat terugsturen?",
                "en": "Can I return a made-to-measure cover?",
            },
            "a": {
                "nl": "Een hoes op maat wordt speciaal voor jou gemaakt; daarom geldt het "
                "herroepingsrecht niet. Past hij niet door onze fout, dan maken we hem "
                "opnieuw.",
                "en": "A made-to-measure cover is made for you alone, so the right of "
                "withdrawal does not apply. If it does not fit through our mistake, we "
                "make it again.",
            },
        },
    ],
    "legal": {
        "terms": {"nl": "", "en": ""},
        "privacy": {"nl": "", "en": ""},
        "warranty": {"nl": "", "en": ""},
        # ADR-103: empty shows the draft of config/shop_legal.json, marked "to approve"
        "returns": {"nl": "", "en": ""},
        "cookies": {"nl": "", "en": ""},
        "contact": {"nl": "", "en": ""},
    },
}
# ADR-103: a title and a description per page, for search engines and for sharing
CONTENT_DEFAULTS["meta"]["pages"] = {
    "configure": {
        "title": {"nl": "Ontwerp je hoes op maat", "en": "Design your made-to-measure cover"},
        "description": {
            "nl": "Geef de maten van je tuinmeubel, zie je hoes in 3D met de regen erop, en zie "
            "direct de prijs incl. btw.",
            "en": "Give the sizes of your garden furniture, see your cover in 3D with the rain on "
            "it, and see the price incl. VAT at once.",
        },
    },
    "terms": {
        "title": {"nl": "Algemene voorwaarden", "en": "Terms and conditions"},
        "description": {"nl": "De voorwaarden van onze webwinkel voor hoezen op maat.",
                        "en": "The terms of our web shop for made-to-measure covers."},
    },
    "privacy": {
        "title": {"nl": "Privacyverklaring", "en": "Privacy statement"},
        "description": {"nl": "Welke gegevens we gebruiken, waarom, en je rechten.",
                        "en": "Which data we use, why, and your rights."},
    },
    "returns": {
        "title": {"nl": "Retourneren en herroepingsrecht", "en": "Returns and withdrawal"},
        "description": {"nl": "Maatwerk en het herroepingsrecht, en hoe je een hoes uit ons "
                              "assortiment terugstuurt.",
                        "en": "Made to measure and the right of withdrawal, and how to return a "
                              "cover from our range."},
    },
    "cookies": {
        "title": {"nl": "Cookies", "en": "Cookies"},
        "description": {"nl": "Deze site gebruikt geen tracking- of advertentiecookies.",
                        "en": "This site uses no tracking or advertising cookies."},
    },
    "contact": {
        "title": {"nl": "Contact en bedrijfsgegevens", "en": "Contact and company details"},
        "description": {"nl": "Zo bereik je ons, en onze bedrijfsgegevens.",
                        "en": "How to reach us, and our company details."},
    },
    "warranty": {
        "title": {"nl": "Garantie", "en": "Warranty"},
        "description": {"nl": "De garantie op je hoes, en wat we doen als hij niet past.",
                        "en": "The warranty on your cover, and what we do if it does not fit."},
    },
}  # fmt: skip
CONTENT_DEFAULTS["story"] = {
    "chapters": [
        {"title": {"nl": "Jouw meubel", "en": "Your furniture"},
         "text": {"nl": "Het begint met jouw meubel: een bank, een tafel, een ligbed. Wij kennen "
                        "meer dan driehonderd modellen tot op de centimeter.",
                  "en": "It starts with your furniture: a sofa, a table, a lounger. We know more "
                        "than three hundred models to the centimetre."}},
        {"title": {"nl": "Wij rekenen de hoes uit", "en": "We calculate the cover"},
         "text": {"nl": "Onze software legt de hoes om het meubel, met de ruimte die hij nodig "
                        "heeft en een dak waar het water vanaf loopt.",
                  "en": "Our software wraps the cover around the furniture, with the room it needs "
                        "and a top the water runs off."}},
        {"title": {"nl": "Naden en stukken", "en": "Seams and pieces"},
         "text": {"nl": "Daarna kiest hij waar de naden komen: rechte, rustige lijnen, en zo min "
                        "mogelijk stukken.",
                  "en": "Then it decides where the seams go: straight, calm lines, and as few "
                        "pieces as possible."}},
        {"title": {"nl": "Plat, op de rol", "en": "Flat, on the roll"},
         "text": {"nl": "Elk stuk vouwt open tot een vlak patroon, met de lengtes precies zoals op "
                        "het meubel, en past op de rol van 152 cm.",
                  "en": "Every piece unfolds to a flat pattern, with the lengths exactly as on the "
                        "furniture, and fits the 152 cm roll."}},
        {"title": {"nl": "Gesneden, genaaid, gepast", "en": "Cut, sewn, fitted"},
         "text": {"nl": "De snijtafel snijdt, wij naaien, en voordat er iets gesneden wordt laten "
                        "we de hoes al virtueel over het meubel vallen.",
                  "en": "The table cuts, we sew, and before anything is cut we already let the "
                        "cover fall over the furniture, virtually."}},
        {"title": {"nl": "Getest in de regen", "en": "Tested in the rain"},
         "text": {"nl": "En we laten het regenen: blijft er nergens water staan, dan is hij klaar.",
                  "en": "And we let it rain: when no water stays anywhere, it is ready."}},
    ],
    "work": {
        "title": {"nl": "Zo werken we", "en": "How we work"},
        # ADR-121: every clip our own render of our own data (scripts/film/render_reel.py)
        "items": [
            {"clip": "cut", "title": {"nl": "Snijden", "en": "Cutting"},
             "text": {"nl": "De snijtafel snijdt de stukken die onze software tekende, en schrijft "
                            "op elk waar het hoort.",
                      "en": "The table cuts the pieces our software drew, and writes on each "
                            "where it goes."}},
            {"clip": "sew", "title": {"nl": "Naaien", "en": "Sewing"},
             "text": {"nl": "Dubbel gestikt, in onze werkplaats.", "en": "Double stitched, in "
                      "our workshop."}},
            {"clip": "vent", "title": {"nl": "Ventilatie", "en": "Air vents"},
             "text": {"nl": "Een kap over elke opening: de lucht kan erdoor, de regen niet.",
                      "en": "A hood over every opening: the air gets through, the rain does "
                            "not."}},
            {"clip": "fit", "title": {"nl": "Op maat", "en": "Made to measure"},
             "text": {"nl": "Hij valt over je meubel en ligt meteen goed.",
                      "en": "It goes over your furniture and sits right at once."}},
            {"clip": "runoff", "title": {"nl": "Regen", "en": "Rain"},
             "text": {"nl": "Het water parelt en loopt af, nergens blijft het staan.",
                      "en": "The water beads and runs off; nowhere does it stay."}},
            {"clip": "range", "title": {"nl": "Ons assortiment", "en": "Our range"},
             "text": {"nl": "Banken, ligbedden, eettafels: meer dan driehonderd modellen.",
                      "en": "Sofas, loungers, dining sets: more than three hundred models."}},
        ],
    },
    "villa": {
        "title": {"nl": "Gemaakt voor jouw plek in de zon", "en": "Made for your place in the sun"},
        "text": {"nl": "Strakke, rustige lijnen in de kleur van je terras. Op maat, op bestelling.",
                 "en": "Calm, tight lines in the colour of your terrace. Made to measure, made "
                       "to order."},
    },
    "numbers": {
        "title": {"nl": "Op bestelling, niet op voorraad", "en": "Made to order, not for stock"},
        "items": [
            {"value": 0, "suffix": "", "label": {"nl": "hoezen op voorraad",
                                                 "en": "covers in stock"}},
            {"value": 100, "suffix": " %", "label": {"nl": "op bestelling gemaakt",
                                                     "en": "made to order"}},
            {"value": 302, "suffix": "", "label": {"nl": "modellen in onze collectie",
                                                   "en": "models in our range"}},
            {"value": 152, "suffix": " cm", "label": {"nl": "rolbreedte, zo min mogelijk afval",
                                                      "en": "roll width, as little waste as "
                                                            "possible"}},
        ],
    },
}  # fmt: skip
CONTENT_DEFAULTS["ui"] = {
    k: v for k, v in json.loads(UI_JSON.read_text(encoding="utf-8")).items() if k[0] != "_"
}


def tr(t: Any, lang: str) -> str:
    """A text in the asked language, else English, else Dutch."""
    if not isinstance(t, dict):
        return str(t or "")
    return str(t.get(lang) or t.get("en") or t.get("nl") or "")


def link_ok(auth: Any, request: Request) -> bool:
    """The request came through the website's own server (the Cloudflare Worker) with its key."""
    import hashlib

    key = request.headers.get(LINK_HEADER, "")
    stored = auth.setting(LINK_SETTING, "") or ""
    hashes = [stored] if isinstance(stored, str) else list(stored)  # one per Worker
    given = hashlib.sha256(key.encode()).hexdigest()
    return bool(key) and any(h and secrets.compare_digest(given, str(h)) for h in hashes)


def site_host(request: Request) -> str:
    """The website's host the request was answered for: the Worker's x-site-host (Caddy keeps
    it), else X-Forwarded-Host (a direct call, the tests). Callers trust it only with
    `link_ok` (the Worker's key), so a visitor cannot name the preview's host himself."""
    host = request.headers.get(SITE_HOST_HEADER, "") or request.headers.get("x-forwarded-host", "")
    return host.strip().lower()


def preview_site(auth: Any, request: Request) -> bool:
    """The request came from the preview website (preview.<domain>) through the Worker."""
    return site_host(request).startswith("preview.") and link_ok(auth, request)


def bbq_on(auth: Any, request: Request) -> bool:
    """The barbecues are offered (ADR-119): the shop setting `bbq_enabled`, or a request from the
    preview website (the Worker's key, its host preview.<domain>) so the owner can try them."""
    s = merged(SHOP_DEFAULTS, auth.setting(SHOP_SETTING, {}) or {})
    if s.get("bbq_enabled"):
        return True
    return preview_site(auth, request)


def bbq_refused(product: str, auth: Any, request: Request) -> None:
    """A barbecue asked for while they are off: as an unknown product."""
    if product.startswith("bbq_") and not bbq_on(auth, request):
        raise HTTPException(400, f"unknown product {product!r}")


def shop_root(auth: Any, request: Request) -> str:
    """Where customers find the shop: the website's own domain ("https://example.com/") once
    it is set, otherwise this server's /shop/."""
    s = merged(SHOP_DEFAULTS, auth.setting(SHOP_SETTING, {}) or {})
    if s["domain"]:
        return "https://" + str(s["domain"]).removeprefix("https://").strip("/") + "/"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    scheme = "https" if request.headers.get("x-forwarded-proto") == "https" else "http"
    return f"{scheme}://{host}/shop/"


def site_languages(auth: Any) -> list[str]:
    s = merged(SHOP_DEFAULTS, auth.setting(SHOP_SETTING, {}) or {})
    langs = [x.strip().lower() for x in str(s["languages"]).split(",")]
    out = [x for x in langs if re.fullmatch(r"[a-z]{2}", x)]
    return out or ["nl", "en"]


CMS_SYSTEM = """You edit the content of a webshop for made-to-measure outdoor furniture covers.
You get the current content (JSON; every text has one entry per language code: LANGS) and a
colleague's instruction. Change only what the instruction asks; keep every language in step
(translate the change into each of them; a new text gets all of them);
keep the tone: clear, warm, short sentences, no hype. Never invent facts (prices, guarantees,
certificates, numbers) that are not in the content or the instruction. Answer with JSON only:
{"changes": [{"path": "hero.title.nl", "value": "..."}, ...], "summary": "one sentence"}
Paths use dots and list indexes (faq.0.q.en); "ui" holds the buttons and labels, whose
{placeholders} stay as they are. To add a list item give the next index; to remove
one give the value null. Search engines and AI assistants read this site: keep facts precise and
answers self-contained."""


class CmsCommand(BaseModel):
    text: str = Field(min_length=3, max_length=2000)


class CmsPublish(BaseModel):
    revision: str = Field(min_length=64, max_length=64)  # GET /api/admin/cms's, as reviewed


class ShopQuote(BaseModel):
    product: str = Field(max_length=40)
    sizes: dict[str, Any] = Field(default_factory=dict)
    colour: str | None = Field(default=None, max_length=40)
    vents: bool = True
    support: str = Field(default="none", pattern=r"^(none|balloons|frame)$")
    stock_model: str | None = Field(default=None, pattern=STOCK_MODEL)  # SUNS or drawing (ADR-114)
    match_token: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{10,40}$")


class MatchIn(BaseModel):
    product: str = Field(max_length=40)
    sizes: dict[str, Any] = Field(default_factory=dict)
    email: str | None = Field(default=None, max_length=254)
    name: str | None = Field(default=None, max_length=120)
    lang: str = Field(default="nl", pattern=r"^[a-z]{2}$")
    turnstile: str | None = Field(default=None, max_length=2048)
    website: str | None = Field(default=None, max_length=200)  # the honeypot (ADR-103)


class MatchAnswer(BaseModel):
    chosen: str = Field(pattern=r"^(custom|(suns|drawing)-[a-z0-9-]{1,120})$")
    note: str | None = Field(default=None, max_length=2000)


class FitIn(BaseModel):
    score: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=2000)


class OrderIn(BaseModel):
    quote_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(max_length=254)
    phone: str | None = Field(default=None, max_length=40)
    street: str = Field(min_length=1, max_length=160)
    postcode: str = Field(min_length=1, max_length=20)
    city: str = Field(min_length=1, max_length=80)
    country: str = Field(min_length=2, max_length=2)
    note: str | None = Field(default=None, max_length=2000)
    terms: bool
    lang: str = Field(default="nl", pattern=r"^[a-z]{2}$")
    # started from a photo or a link (ADR-086): kept with the order for the workshop
    source_url: str | None = Field(default=None, max_length=2000)
    source_summary: str | None = Field(default=None, max_length=600)
    turnstile: str | None = Field(default=None, max_length=2048)
    website: str | None = Field(default=None, max_length=200)  # the honeypot (ADR-103)
    # one checkout, one order (ADR-129, as B2B's ADR-104): the page sends the same key again on
    # a double click or a retry and gets the order it already made
    idempotency_key: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{8,128}$")


ORDER_REPLAY_S = 900  # without a key: the same proposal and address within this long is one order
ORDER_WAIT_S = 25  # a repeat waits at most this long for the first request's payment link
PAYMENT_CLAIM_S = 40  # one request prepares an order's payment; after this long another may
# (Mollie answers within 20 s; its idempotency key keeps it one payment)

ORDERS_TABLE = """
CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created REAL NOT NULL,
  token TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL,
  email TEXT NOT NULL,
  data TEXT NOT NULL,
  total_eur REAL NOT NULL,
  mollie_id TEXT,
  model_id TEXT,
  updated REAL
)"""
# on_account: a B2B order, invoiced (ADR-104); waiting_production: paid (or on account) and waiting
# for someone in the studio to send it to production (owner, 13 Oct 2026, question 86 b; ADR-128)
STATUSES = ("awaiting_payment", "paid", "waiting_production", "in_production", "sewn", "shipped",
            "cancelled", "failed", "returned", "on_account")  # fmt: skip
WAITING_PRODUCTION = "waiting_production"
# what "Send to production" takes: paid or on account and not yet sent (paid and on_account are
# the statuses such orders had before ADR-128)
RELEASABLE = ("paid", WAITING_PRODUCTION, "on_account")
MATCH_TABLE = """
CREATE TABLE IF NOT EXISTS match_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created REAL NOT NULL,
  token TEXT NOT NULL UNIQUE,
  email TEXT,
  name TEXT,
  lang TEXT,
  product TEXT NOT NULL,
  given TEXT NOT NULL,
  result TEXT NOT NULL,
  best_model TEXT,
  best_pct REAL,
  decision TEXT NOT NULL,
  mode TEXT NOT NULL,
  status TEXT NOT NULL,
  chosen TEXT,
  chosen_by TEXT,
  changed INTEGER,
  note TEXT,
  answered REAL
)"""
FEEDBACK_TABLE = """
CREATE TABLE IF NOT EXISTS fit_feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created REAL NOT NULL,
  order_id INTEGER NOT NULL,
  score INTEGER NOT NULL,
  comment TEXT,
  photo TEXT
)"""
BANDS = ((95, 101), (90, 95), (85, 90), (80, 85), (0, 80))
DAY_S = 86400.0
PHOTO_MAX = 6_000_000
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[a-z]{2,24}$", re.I)


def _fit_mail_sent(db_path: Path, ref: str) -> None:
    """The fit question of an order was accepted by the mail server: now it counts as sent."""
    oid = int(ref.removeprefix("fit:"))
    with sqlite3.connect(db_path) as db:
        db.execute("UPDATE orders SET feedback_sent=? WHERE id=? AND feedback_sent IS NULL",
                   (time.time(), oid))  # fmt: skip


def merged(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = merged(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def set_path(doc: Any, path: str, value: Any) -> None:
    """Set doc[path] for a dotted path with list indexes; None removes a list item."""
    keys = path.split(".")
    cur = doc
    for k in keys[:-1]:
        cur = cur[int(k)] if isinstance(cur, list) else cur.setdefault(k, {})
    last = keys[-1]
    if isinstance(cur, list):
        i = int(last)
        if value is None:
            if i < len(cur):
                cur.pop(i)
        elif i == len(cur):
            cur.append(value)
        else:
            cur[i] = value
    else:
        if value is None:
            cur.pop(last, None)
        else:
            cur[last] = value


def revision(doc: dict[str, Any]) -> str:
    """A draft's revision: what an admin reviewed, sent back with Publish (security audit 9 Dec
    2026: a publish made live whatever the draft held by then, an editor's later change too)."""
    import hashlib

    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _default_at(path: str) -> Any:
    """The CONTENT_DEFAULTS value at a dotted path (list items as their first), or None."""
    cur: Any = CONTENT_DEFAULTS
    for k in path.split("."):
        if isinstance(cur, list):
            if not cur or not k.isdigit():
                return None
            cur = cur[0]
        elif isinstance(cur, dict):
            if k not in cur:
                return None
            cur = cur[k]
        else:
            return None
    return cur


def check_shape(path: str, value: Any) -> None:
    """A model-proposed value has the shape of the default it replaces: a text for a text, a
    list for a list, an object for an object (security audit 9 Dec 2026: a string for `steps`
    went live and every /shop page answered 500). ValueError when not."""
    if value is None:
        return  # removing a list item
    default = _default_at(path)
    if default is None:
        return  # a new language or a new item: its parent's shape decides on rendering
    for kind in (dict, list, str):
        if isinstance(default, kind) and not isinstance(value, kind):
            raise ValueError(f"the AI wanted {path} as {type(value).__name__}, not "
                             f"{kind.__name__}")  # fmt: skip


class Site:
    """The site's content: draft.json (edited), live.json (shown), history/ (every publish)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "history").mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        for name in ("draft", "live"):
            if not (root / f"{name}.json").is_file():
                self._write(name, CONTENT_DEFAULTS)

    def _write(self, name: str, doc: dict[str, Any]) -> None:
        tmp = self.root / f"{name}.tmp"
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.root / f"{name}.json")

    def read(self, name: str) -> dict[str, Any]:
        doc: dict[str, Any] = json.loads((self.root / f"{name}.json").read_text(encoding="utf-8"))
        return merged(CONTENT_DEFAULTS, doc)

    def change(self, changes: list[dict[str, Any]]) -> dict[str, Any]:
        with self._lock:
            doc = self.read("draft")
            for c in changes:
                set_path(doc, str(c["path"]), c.get("value"))
            self._write("draft", doc)
            return doc

    def publish(self, who: str, expected: str | None = None) -> str:
        """Make the draft live; with `expected`, only the draft revision that was reviewed."""
        with self._lock:
            if expected is not None and revision(self.read("draft")) != expected:
                raise ValueError("the draft changed since you checked it: look again")
            live = self.read("live")
            stamp = time.strftime("%Y%m%d-%H%M%S")
            (self.root / "history" / f"{stamp}.json").write_text(
                json.dumps({"by": who, "content": live}, ensure_ascii=False), encoding="utf-8"
            )
            self._write("live", self.read("draft"))
            return stamp

    def discard(self) -> None:
        with self._lock:
            self._write("draft", self.read("live"))

    def history(self) -> list[str]:
        return sorted((p.stem for p in (self.root / "history").glob("*.json")), reverse=True)

    def restore(self, stamp: str) -> None:
        if not re.fullmatch(r"\d{8}-\d{6}", stamp):
            raise ValueError("no such version")
        doc = json.loads((self.root / "history" / f"{stamp}.json").read_text(encoding="utf-8"))
        with self._lock:
            self._write("draft", doc["content"])


def cms_apply(site: Site, params: Any, text: str, langs: list[str] | None = None) -> dict[str, Any]:
    """The AI turns a colleague's instruction into changes of the draft (used by the admin
    page and by the command line `cover-site`); any language it left out is then translated."""
    from coverengine.ai import ask

    langs = langs or ["nl", "en"]
    draft = site.read("draft")
    system = CMS_SYSTEM.replace("LANGS", ", ".join(langs))
    ans = ask(params, system, json.dumps({"content": draft, "instruction": text},
                                         ensure_ascii=False))  # fmt: skip
    changes = [c for c in ans.get("changes", []) if isinstance(c, dict) and "path" in c]
    if not changes:
        return {"summary": ans.get("summary") or "nothing to change", "changes": []}
    for c in changes:  # only the content's own keys, no new top-level sections
        if str(c["path"]).split(".")[0] not in CONTENT_DEFAULTS:
            raise ValueError(f"the AI wanted to change {c['path']}, which is not part of the site")
        check_shape(str(c["path"]), c.get("value"))
    site.change(changes)
    if len(langs) > 2:  # noqa: PLR2004 - beyond Dutch and English
        translate(site, params, langs)
    return {"summary": ans.get("summary", ""), "changes": changes}


TRANSLATE_SYSTEM = """You translate the texts of a webshop for made-to-measure outdoor furniture
covers (Sunbrella Coverlast fabric, cut by our own software, sewn in our workshop). You get JSON
{"languages": {"de": "German (informal du)", ...}, "texts": {"<path>": {"nl": "...", "en": "..."}}}.
Translate every text into every asked language, from the Dutch and English given (they say the
same). Natural, short and warm, as a native copywriter would write it, not word for word. Keep
{placeholders}, product names, units, numbers and punctuation like "→" unchanged. A legal text
stays precise. One word for one thing, in every text (they are sent in batches): the cover
(hoes) is "Schutzhülle" in German, "housse" in French, "funda" in Spanish, "telo di copertura" in
Italian; the frame "Gestell"/"armature", the balloon "Ballon"/"ballon".
Answer with JSON only: {"texts": {"<path>": {"de": "...", ...}, ...}}"""
TRANSLATE_BATCH = 40


def _texts(doc: Any, path: str = "") -> list[tuple[str, dict[str, Any]]]:
    """Every translatable text in the content: a dict of language codes to strings."""
    if isinstance(doc, dict):
        if (
            doc
            and all(re.fullmatch(r"[a-z]{2}", str(k)) for k in doc)
            and ("nl" in doc or "en" in doc)
        ):
            return [(path, doc)]
        return [x for k, v in doc.items() for x in _texts(v, f"{path}.{k}" if path else k)]
    if isinstance(doc, list):
        return [x for i, v in enumerate(doc) for x in _texts(v, f"{path}.{i}")]
    return []


def translate(site: Site, params: Any, langs: list[str], only: str | None = None) -> dict[str, Any]:
    """Fill in the languages the draft is missing (DeepSeek), in batches; `only` limits it to
    paths starting with that prefix. The draft only: a person publishes."""
    from coverengine.ai import ask

    todo = []
    for path, t in _texts(site.read("draft")):
        if only and not path.startswith(only):
            continue
        source = {k: t[k] for k in ("nl", "en") if t.get(k)}
        missing = [x for x in langs if not t.get(x) and x not in source]
        if source and missing:
            todo.append((path, source, missing))
    done = 0
    for i in range(0, len(todo), TRANSLATE_BATCH):
        batch = todo[i : i + TRANSLATE_BATCH]
        want = sorted({x for _, _, m in batch for x in m})
        ans = ask(params, TRANSLATE_SYSTEM, json.dumps({
            "languages": {x: LANG_NAMES.get(x, x) for x in want},
            "texts": {path: src for path, src, _ in batch}}, ensure_ascii=False))  # fmt: skip
        got = ans.get("texts") or {}
        changes = []
        for path, _, missing in batch:
            out = got.get(path) or {}
            for x in missing:
                if isinstance(out.get(x), str) and out[x].strip():
                    changes.append({"path": f"{path}.{x}", "value": out[x].strip()})
        if changes:
            site.change(changes)
            done += len(changes)
    return {"translated": done, "texts": len(todo), "languages": langs}


def payment_mode(s: dict[str, Any]) -> str:
    """Mollie's mode from the key's own prefix (never the key): "test", "live" or "none"."""
    key = str(s["payment"].get("mollie_key") or "")
    return "live" if key.startswith("live_") else "test" if key else "none"


CENTS = 100  # euro to cents


def payment_mismatch(pay: dict[str, Any], order: int, total_eur: float, mode: str) -> str | None:
    """Why Mollie's payment is not this order's (None: it is): the amount to the cent, the
    currency, the order in its metadata, and live or test as our key (ADR-123)."""
    amount = pay.get("amount") or {}
    try:
        cents = round(float(str(amount.get("value"))) * CENTS)
    except ValueError:
        return f"no amount: {amount!r}"
    if cents != round(total_eur * CENTS):
        return f"amount {amount.get('value')} is not the order's {total_eur:.2f}"
    if amount.get("currency") != "EUR":
        return f"currency {amount.get('currency')!r} is not EUR"
    meta = pay.get("metadata") or {}
    if str(meta.get("order")) != str(order):
        return f"the payment is for order {meta.get('order')!r}, not {order}"
    if pay.get("mode") != mode:
        return f"a {pay.get('mode')!r} payment, our key is {mode}"
    return None


def b2c_cover_price(ps: dict[str, Any], sale_eur: float, stock_id: str | None,
                    discount_pct: float) -> tuple[float, str, float]:  # fmt: skip
    """A cover's consumer price incl. VAT and where it comes from: the published B2C list's
    fixed price for an existing cover (ADR-098, ADR-113), else for an existing cover the
    configurator's price for its own sizes minus the stock discount (ADR-114, ADR-118), else the
    configurator's price ("custom"). The shop's quote and the agent API (ADR-139) both use it."""
    from coverengine import costing

    fixed = costing.fixed_price(ps, stock_id, "b2c") if stock_id else None
    if fixed:
        return float(fixed["gross_eur"]), "fixed", 0.0
    if stock_id:
        return round(sale_eur * (1 - discount_pct / 100), 2), "stock", discount_pct  # noqa: PLR2004 - percent
    return float(sale_eur), "custom", 0.0


def shop_params(auth: Any) -> Any:
    """The engine's parameters with the owner's shop prices on top (when set)."""
    from coverengine.params import Registry

    s = merged(SHOP_DEFAULTS, auth.setting(SHOP_SETTING, {}) or {})
    trial: dict[str, Any] = {}
    for k, v in s["prices"].items():
        if k != "confirmed" and v not in (None, ""):
            trial[f"quote.{k}"] = float(v)
    if s["prices"].get("confirmed"):
        trial["quote.prices_are_placeholders"] = False
    if s.get("colours"):
        trial["quote.colours"] = s["colours"]
    m = s["matching"]
    if m.get("mode") in ("shadow", "auto"):
        trial["match.mode"] = m["mode"]
    for k in ("threshold_pct", "choice_pct"):
        if m.get(k) not in (None, ""):
            trial[f"match.{k}"] = float(m[k])
    return Registry.load(None).resolve(trial=trial)


def install(app: FastAPI, auth: Any, data: Path, jobs: Any, store: Any) -> None:
    from coverengine import costing
    from coverengine import quote as q
    from coverengine.errors import CoverError

    from coverapi import mailer, match_list, prices
    from coverapi.security import _address, env_value, require

    site = Site(data / "site")
    quotes = data / "shop_quotes"
    quotes.mkdir(parents=True, exist_ok=True)
    photos = data / "fit_photos"
    photos.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(auth.path) as db:
        db.execute(ORDERS_TABLE)
        db.execute(MATCH_TABLE)
        db.execute(FEEDBACK_TABLE)
        have = {r[1] for r in db.execute("PRAGMA table_info(orders)")}
        # released: when someone in the studio sent it to production, and who (ADR-128)
        for col in ("feedback_token TEXT", "feedback_sent REAL", "idempotency_key TEXT",
                    "released REAL", "released_by TEXT"):  # fmt: skip
            if col.split()[0] not in have:
                db.execute(f"ALTER TABLE orders ADD COLUMN {col}")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS orders_idempotency ON "
                   "orders(idempotency_key) WHERE idempotency_key IS NOT NULL")  # fmt: skip
    app.state.site = site
    recent: dict[str, list[float]] = {}

    def limit(request: Request, per_minute: int = 40) -> None:
        from coverapi.ratelimit import visitor_key

        a, now = _address(request), time.time()
        if link_ok(auth, request):  # through the website: its visitor's own address
            a = request.headers.get("x-client-ip") or a
        a = visitor_key(a)  # an IPv6 visitor as its /64 network (ADR-123)
        key = f"{request.url.path.split('/')[3]}:{a}"  # each endpoint its own count
        times = [t for t in recent.get(key, []) if now - t < 60]  # noqa: PLR2004 - a minute
        if len(times) >= per_minute:
            raise HTTPException(429, "too many requests; try again in a minute")
        recent[key] = [*times, now]
        if len(recent) > 5000:  # noqa: PLR2004 - a public shop: forget the idle visitors
            for k in [k for k, v in recent.items() if now - v[-1] >= 60]:  # noqa: PLR2004
                del recent[k]

    def client_ip(request: Request) -> str:
        """The visitor's address: through the website its own (the Worker's x-client-ip)."""
        a = _address(request)
        return (request.headers.get("x-client-ip") or a) if link_ok(auth, request) else a

    def no_bots(trap: str | None) -> None:
        """The honeypot (ADR-103): a field people never see; a bot that fills it is refused."""
        if trap:
            raise HTTPException(400, "this could not be sent")

    def settings() -> dict[str, Any]:
        return merged(SHOP_DEFAULTS, auth.setting(SHOP_SETTING, {}) or {})

    def notify(subject: str, text: str, to: str | None = None, kind: str = "shop",
               ref: str | None = None) -> int | None:  # fmt: skip
        """Through the outbox (ADR-129): tried at once, again later until the mail server
        accepts it; a failure shows in Settings → System & logs, never stops an order."""
        s = settings()
        target = to or s["notify_email"] or "rick@s2dio.industries"
        try:
            return mailer.queue(auth, target, subject, text, kind, ref)
        except Exception:  # noqa: BLE001 - a mail must never stop an order
            log.exception("shop mail %r not queued", kind)
            return None

    mailer.ON_SENT["fit"] = _fit_mail_sent

    # ---- the website's link (ADR-066) --------------------------------------------------------
    from coverapi.security import colleague

    def staff(request: Request) -> bool:
        return colleague(auth, request)  # any studio login but the workshop's (ADR-128)

    @app.middleware("http")
    async def website_gate(request: Request, call_next: Any) -> Any:
        """With the link closed, the shop on this server answers only the website (its key)
        and logged-in colleagues (the preview); visitors are sent to the website."""
        from fastapi.responses import JSONResponse, RedirectResponse

        path = request.url.path
        shop_path = path.startswith(
            ("/api/shop/", "/media/", "/shop", "/api/v2/", "/api/embed/", "/embed/")  # ADR-150
        ) or path in (
            "/sitemap.xml", "/llms.txt", "/llms-full.txt", "/mcp")  # fmt: skip
        # the old webshop API (ADR-061) too, except for a webshop's own key (checked there)
        if path.startswith("/api/public/") and not request.headers.get("x-api-key"):
            shop_path = True
        if shop_path and settings()["website_link"].get("closed"):
            if not link_ok(auth, request) and not staff(request):
                root = shop_root(auth, request)
                on_website = root.startswith("https://") and "/shop/" not in root
                if path.startswith("/shop") and on_website:
                    rest = path.removeprefix("/shop").lstrip("/")
                    q = f"?{request.url.query}" if request.url.query else ""
                    return RedirectResponse(root + rest + q, status_code=301)
                return JSONResponse({"detail": f"the shop is at {root}"}, status_code=403)
        return await call_next(request)

    @app.post("/api/admin/shop/link-key")
    def new_link_key(request: Request) -> dict[str, Any]:
        """A new key for the website's Worker (shown once; the old one stops working)."""
        import hashlib

        admin = require(request, "admin")
        key = secrets.token_urlsafe(32)
        auth.set_setting(LINK_SETTING, hashlib.sha256(key.encode()).hexdigest())
        auth.log(admin, "website link key", {"new": True})
        return {"key": key, "note": "set it in the Worker: wrangler secret put LINK_KEY"}

    # ---- settings (admin) -------------------------------------------------------------------
    @app.get("/api/admin/shop/settings")
    def get_settings(request: Request) -> dict[str, Any]:
        require(request, "admin")
        s = settings()
        key = s["payment"].get("mollie_key") or ""
        s["payment"]["mollie_key"] = (key[:5] + "…" + key[-4:]) if key else ""  # never in full
        # the prices are on the Prices & costing tab now (ADR-098); "prices" here only feeds
        # the defaults until the first price set is published
        missing = [k for k, v in s["company"].items() if not v]
        return {"settings": s, "missing": missing, "defaults": SHOP_DEFAULTS,
                "link_key_set": bool(auth.setting(LINK_SETTING, ""))}  # fmt: skip

    @app.put("/api/admin/shop/settings")
    async def put_settings(request: Request) -> dict[str, Any]:
        admin = require(request, "admin")
        try:
            body = await request.json()
        except ValueError:  # not JSON: a 400, never a 500 (review L1)
            body = None
        if not isinstance(body, dict):
            raise HTTPException(400, "settings: a JSON object")
        cur = auth.setting(SHOP_SETTING, {}) or {}
        new = merged(cur, {k: v for k, v in body.items() if k in SHOP_DEFAULTS})
        key = (body.get("payment") or {}).get("mollie_key") or ""
        if "…" in key:  # the masked value came back unchanged: keep the stored key
            new["payment"]["mollie_key"] = (cur.get("payment") or {}).get("mollie_key", "")
        auth.set_setting(SHOP_SETTING, new)
        auth.log(admin, "shop settings", {k: "…" for k in body})
        return get_settings(request)

    # ---- the content and the AI CMS (admin) -------------------------------------------------
    @app.get("/api/admin/cms")
    def cms_state(request: Request) -> dict[str, Any]:
        require(request, "edit")
        token = auth.setting(PREVIEW_SETTING, None)
        if not token:
            token = secrets.token_urlsafe(16)
            auth.set_setting(PREVIEW_SETTING, token)
        draft = site.read("draft")
        return {"draft": draft, "live": site.read("live"), "revision": revision(draft),
                "history": site.history()[:30], "preview": f"/shop/?preview={token}"}  # fmt: skip

    @app.post("/api/admin/cms/command")
    def cms_command(req: CmsCommand, request: Request) -> dict[str, Any]:
        user = require(request, "edit")
        try:
            out = cms_apply(site, shop_params(auth), req.text, site_languages(auth))
        except (ValueError, CoverError) as exc:
            raise HTTPException(400, str(exc)) from None
        auth.log(user, "site draft", {"instruction": req.text, "summary": out["summary"]})
        return out

    @app.post("/api/admin/cms/publish")
    def cms_publish(req: CmsPublish, request: Request) -> dict[str, Any]:
        user = require(request, "admin")
        try:  # the draft the admin checked, not one changed since (security audit 9 Dec 2026)
            stamp = site.publish(user.username, req.revision)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        auth.log(user, "site published", {"previous": stamp})
        return {"published": True, "previous_version": stamp}

    @app.post("/api/admin/cms/translate")
    def cms_translate(request: Request) -> dict[str, Any]:
        """Every language of the shop filled in (the draft; check the preview, then publish)."""
        user = require(request, "edit")
        try:
            out = translate(site, shop_params(auth), site_languages(auth))
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None
        auth.log(user, "site translated", out)
        return out

    @app.post("/api/admin/cms/discard")
    def cms_discard(request: Request) -> dict[str, Any]:
        require(request, "edit")
        site.discard()
        return {"draft": site.read("draft")}

    @app.post("/api/admin/cms/restore/{stamp}")
    def cms_restore(stamp: str, request: Request) -> dict[str, Any]:
        require(request, "admin")
        try:
            site.restore(stamp)
        except (ValueError, OSError):
            raise HTTPException(404, "no such version") from None
        return {"draft": site.read("draft")}

    # ---- the shop (public) ------------------------------------------------------------------
    def public_settings(request: Request | None = None) -> dict[str, Any]:
        s = settings()
        p = shop_params(auth)
        return {
            "company": {k: s["company"][k] for k in ("name", "email", "phone", "city", "country")},
            "shipping": [x for x in s["shipping"] if x.get("eur") is not None]
            or [{"country": x["country"], "name": x["name"], "eur": 0} for x in s["shipping"]],
            "payment": bool(s["payment"].get("mollie_key")),
            "payment_mode": payment_mode(s),
            "turnstile_site_key": env_value("TURNSTILE_SITE_KEY"),
            "film_url": s["film_url"],
            "film_av1": s["film_av1"],
            "film_poster": s["film_poster"],
            "logo_url": s["logo_url"],
            "home_story": bool(s["home_story"]),
            "story_model": s["story_model"],
            "story_media": s["story_media"],
            "colours": q.colours(p),
            "products": s["products"],
            "indicative": bool(prices.current(auth).get("indicative", True)),
            "languages": site_languages(auth),
            "matching": str(p["match.mode"]),
            "bbq_enabled": request is not None and bbq_on(auth, request),
            "stock_delivery_note": {
                k: str(v).strip()
                for k, v in (s["stock_delivery_note"] or {}).items()
                if str(v or "").strip()
            },  # fmt: skip
        }

    @app.get("/api/shop/info")
    def shop_info(request: Request) -> dict[str, Any]:
        token = request.query_params.get("preview")
        draft = token and secrets.compare_digest(token, auth.setting(PREVIEW_SETTING, "") or "x")
        content = site.read("draft" if draft else "live")
        content["legal"] = shop_legal.texts(content, settings()["company"])  # drafts (ADR-103)
        return {"content": content, "preview": bool(draft),
                "settings": public_settings(request),
                "options": q.options(shop_params(auth), bbq_on(auth, request))}  # fmt: skip

    def _stock(model_id: str, product: str, p: Any) -> dict[str, Any]:
        """A cover of our range for this furniture: a SUNS cover, or a drawing cover while it is
        approved or produced at the Desk and its kind is sure (ADR-114)."""
        from coverengine import match as mt

        c = mt.card(store.models / model_id, None, match_list.for_data(data), p)
        if c is None or c["kind"] != product:
            raise HTTPException(400, "this cover is not in our range for this furniture")
        return c

    def _quote(req: ShopQuote) -> dict[str, Any]:
        from coverengine import match as mt

        from coverapi.ratelimit import quote_cap

        if not quote_cap(app).hit():  # all visitors together (limits.quotes_per_minute, ADR-123)
            raise HTTPException(429, "many prices are asked just now; please try again soon")
        p = shop_params(auth)
        ps = prices.current(auth)  # the published price set (ADR-098)
        stock = _stock(req.stock_model, req.product, p) if req.stock_model else None
        # a stock cover is priced from its own record only (ADR-171), never the caller's sizes
        sizes = mt.stock_fields(req.product, stock) if stock else req.sizes
        given = {**sizes, "vents": True if stock else req.vents, "colour": req.colour}
        try:
            full = q.proposal(req.product, given, p, ps)
            rain = q.rain_check(req.product, given, p, ps)
            glb = q.scene_glb(req.product, given, p, req.support)
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None
        sale, source, off = b2c_cover_price(
            ps, full["price"]["sale_eur"], stock["model_id"] if stock else None,
            float(settings()["matching"].get("stock_discount_pct") or 0))  # fmt: skip
        fixed = source == "fixed"
        full["price"]["sale_eur"] = sale
        extra = 0.0  # the support is sold next to the cover, at the consumer price list's price
        if req.support == "balloons":
            extra = full["balloons"] * costing.accessory_price(ps, "balloon", "b2c")["gross_eur"]
        elif req.support == "frame":
            extra = costing.accessory_price(ps, "frame", "b2c")["gross_eur"]
        qid = q.new_id()
        for support, r in rain["options"].items():  # the water in 3D, per support
            water = r.pop("_water_glb", None)
            r["water"] = f"/api/shop/scene/{qid}-{support}.glb" if water else None
            if water:
                (quotes / f"{qid}-{support}.glb").write_bytes(water)
        record = {"time": time.time(), "input": req.model_dump(), "quote": full, "rain": rain,
                  "support_eur": round(extra, 2),
                  # an existing cover (ADR-118): its own sizes and where its price comes from,
                  # the published fixed B2C price or the configurator's minus the discount
                  "stock": ({"model_id": stock["model_id"], "name": stock["name"],
                             "size_cm": stock["size_cm"],
                             "height_max": bool(stock.get("height_max")),
                             "price_source": "fixed" if fixed else "stock",
                             "discount_pct": off, "price_eur": full["price"]["sale_eur"]}
                            if stock else None),
                  "match_token": req.match_token}  # fmt: skip
        (quotes / f"{qid}.json").write_text(json.dumps(record), encoding="utf-8")
        (quotes / f"{qid}.glb").write_bytes(glb)
        return {
            "id": qid, "product": full["product"], "pieces": len(full["pieces"]),
            "cover_area_m2": full["cover_area_m2"], "fabric_m2": full["fabric_m2"],
            "vents": full["vents"], "balloons": full["balloons"], "colour": full["colour"],
            "sizes_cm": full["sizes_cm"], "support": req.support,
            "price": {"cover_eur": full["price"]["sale_eur"], "support_eur": round(extra, 2),
                      "total_eur": round(full["price"]["sale_eur"] + extra, 2),
                      # a published fixed price is a real price, not an estimate (ADR-118)
                      "indicative": bool(full["price"]["placeholder_prices"]) and not fixed},
            "rain": rain, "near": q.nearest(req.product, given, store.models)[:1],
            "scene": f"/api/shop/scene/{qid}.glb", "stock": record["stock"],
        }  # fmt: skip

    @app.post("/api/shop/quote")
    def shop_quote(req: ShopQuote, request: Request) -> dict[str, Any]:
        limit(request)
        bbq_refused(req.product, auth, request)
        return _quote(req)

    @app.get("/api/shop/scene/{qid}.glb")
    def shop_scene(qid: str, request: Request) -> Response:
        if (
            not re.fullmatch(r"[0-9a-f]{16}(-(none|balloons|frame))?", qid)
            or not (quotes / f"{qid}.glb").is_file()
        ):
            raise HTTPException(404, "no such scene")
        return model_response(request, (quotes / f"{qid}.glb").read_bytes(),
                              "model/gltf-binary", "public, max-age=86400")  # fmt: skip

    def mollie(method: str, path: str, body: dict[str, Any] | None = None,
               idempotency: str | None = None) -> dict[str, Any]:  # fmt: skip
        key = settings()["payment"].get("mollie_key") or ""
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        if idempotency:  # Mollie answers a repeated create with the payment it made
            headers["Idempotency-Key"] = idempotency
        req = urllib.request.Request(f"{MOLLIE_API}{path}", data=data, method=method,
                                     headers=headers)  # fmt: skip
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310 - Mollie's https API
            doc: dict[str, Any] = json.loads(r.read())
            return doc

    def repeated_order(req: OrderIn) -> sqlite3.Row | None:
        """The order this checkout made before: by its key, or (a page without a key) the
        same proposal for the same address, still unpaid, within ORDER_REPLAY_S."""
        with sqlite3.connect(auth.path) as db:
            db.row_factory = sqlite3.Row
            if req.idempotency_key:
                row = db.execute("SELECT * FROM orders WHERE idempotency_key=?",
                                 (req.idempotency_key,)).fetchone()  # fmt: skip
                if row is not None:
                    d = json.loads(row["data"])
                    if (row["email"] != req.email.strip()
                            or d["customer"].get("quote_id") != req.quote_id):  # fmt: skip
                        raise HTTPException(409, "this checkout was used for another order")
                return row
            row = db.execute(
                "SELECT * FROM orders WHERE email=? AND status='awaiting_payment' AND created>? "
                "AND json_extract(data, '$.customer.quote_id')=? AND json_extract(data, "
                "'$.customer.street')=? ORDER BY id DESC LIMIT 1",
                (req.email.strip(), time.time() - ORDER_REPLAY_S, req.quote_id, req.street),
            ).fetchone()  # fmt: skip
            return row  # type: ignore[no-any-return]

    def _order_data(oid: int) -> tuple[sqlite3.Row, dict[str, Any]]:
        with sqlite3.connect(auth.path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        return row, json.loads(row["data"])

    def _prepare_payment(oid: int, request: Request) -> str | None:
        """The order's Mollie payment, made once. This request claims the order with a token
        (a claim older than PAYMENT_CLAIM_S is taken over: its request stopped); Mollie gets an
        idempotency key per order, so a payment made by a request that stopped is the one it
        answers; the result is written only while the claim is still this token's. The link is
        stored in `checkout_url` ("" without a Mollie key: the order waits for payment by bank).
        A Mollie error releases the claim and keeps the order resumable: the error is returned
        (and mailed once), the next try of the checkout asks Mollie again."""
        now, token = time.time(), secrets.token_hex(8)
        with sqlite3.connect(auth.path) as db:
            claimed = db.execute(
                "UPDATE orders SET data=json_set(data, '$.payment_claim', ?, "
                "'$.payment_claim_at', ?) WHERE id=? AND json_extract(data, '$.checkout_url') IS "
                "NULL AND (json_extract(data, '$.payment_claim_at') IS NULL OR "
                "json_extract(data, '$.payment_claim_at') < ?)",
                (token, now, oid, now - PAYMENT_CLAIM_S)).rowcount  # fmt: skip
        if not claimed:
            return None
        row, d = _order_data(oid)
        checkout, mid, problem = "", None, None
        if settings()["payment"].get("mollie_key"):
            # a dealer site's order (ADR-150) comes back to its own status page, in its look
            status_url = d.get("status_url") or f"{shop_root(auth, request)}order/{row['token']}"
            hook = shop_root(auth, request).removesuffix("shop/") + "api/shop/mollie"
            try:
                pay = mollie("POST", "/payments", {
                    "amount": {"currency": "EUR", "value": f"{float(row['total_eur']):.2f}"},
                    "description": f"Cover order {oid}",
                    "redirectUrl": status_url,
                    "webhookUrl": hook,
                    "metadata": {"order": oid},
                }, idempotency=f"cover-order-{oid}-{row['token'][:8]}")  # fmt: skip
                checkout, mid = pay["_links"]["checkout"]["href"], pay["id"]
            except Exception as exc:  # noqa: BLE001 - the order stays; the next try resumes
                problem = str(exc)[:300]
        with sqlite3.connect(auth.path) as db:
            if problem is None:  # what every repeat of this checkout answers
                db.execute(
                    "UPDATE orders SET mollie_id=COALESCE(?, mollie_id), data=json_remove("
                    "json_set(data, '$.checkout_url', ?), '$.payment_claim', '$.payment_claim_at')"
                    " WHERE id=? AND json_extract(data, '$.payment_claim')=?",
                    (mid, checkout, oid, token))  # fmt: skip
            else:  # released: the next try of the checkout asks Mollie again
                db.execute(
                    "UPDATE orders SET data=json_remove(json_set(data, '$.payment_error', ?), "
                    "'$.payment_claim', '$.payment_claim_at') WHERE id=? AND "
                    "json_extract(data, '$.payment_claim')=?", (problem, oid, token))  # fmt: skip
        if problem is not None:  # mailed after the claim is let go, once per order
            notify(f"Order {oid}: Mollie refused the payment", problem,
                   ref=f"order-payment-refused:{oid}")  # fmt: skip
        return problem

    def finish_order(oid: int, request: Request, repeat: bool) -> dict[str, Any]:
        """Everything after the order row, safe to run again (ADR-129): the payment link (or
        the wait for the request that is making it) and the one "new order" mail. A repeat of
        a checkout whose first request stopped half-way finishes it here."""
        problem = _prepare_payment(oid, request)
        end = time.time() + ORDER_WAIT_S
        row, d = _order_data(oid)
        while problem is None and "checkout_url" not in d and time.time() < end:
            time.sleep(0.25)  # another request is still asking Mollie for the link
            problem = _prepare_payment(oid, request)  # it stopped: take over
            row, d = _order_data(oid)
        if problem is not None:
            raise HTTPException(502, "the payment could not be started; please try again")
        if "checkout_url" not in d:
            raise HTTPException(409, "the payment is still being prepared; try again in a moment")
        stock = d.get("stock")
        status_url = d.get("status_url") or f"{shop_root(auth, request)}order/{row['token']}"
        what = (f"EXISTING COVER {stock['name']} ({stock['model_id']}), "
                f"EUR {d['quote']['quote']['price']['sale_eur']}" if stock
                else json.dumps(d["quote"]["quote"]["sizes_cm"]))  # fmt: skip
        c = d["customer"]
        notify(f"New order {oid}: EUR {row['total_eur']}" + (" (existing cover)" if stock else ""),
               f"{c['name']} <{c['email']}>\n{status_url}\n{what}\n(admin page, Orders)",
               ref=f"order-new:{oid}")  # fmt: skip
        out = {"order": oid, "status_url": status_url,
               "checkout_url": d.get("checkout_url") or None, "total_eur": row["total_eur"],
               "status": row["status"],
               "stock": {"model_id": stock["model_id"], "name": stock["name"]}
               if stock else None}  # fmt: skip
        if repeat:
            out["repeat"] = True
        return out

    app.state.shop_finish_order = finish_order  # a dealer site's hosted checkout (ADR-150)

    @app.post("/api/shop/order")
    def shop_order(req: OrderIn, request: Request) -> dict[str, Any]:
        limit(request, per_minute=10)
        no_bots(req.website)
        # Turnstile (QUESTIONS 32): a token works once, so a retry of the same checkout (its
        # idempotency key, ADR-129) is not asked again: it gets the order the first one made
        if repeated_order(req) is None and not turnstile_ok(req.turnstile, client_ip(request)):
            raise HTTPException(400, "please try again")
        if not req.terms:
            raise HTTPException(400, "please accept the terms")
        if not EMAIL.match(req.email.strip()):
            raise HTTPException(400, "please give a valid e-mail address")
        path = quotes / f"{req.quote_id}.json"
        if not path.is_file():
            raise HTTPException(404, "the proposal has expired; please make it again")
        record = json.loads(path.read_text(encoding="utf-8"))
        # delivery: the carrier's rate by weight and box once it is set up, else the country's
        # fixed amount (QUESTIONS 28/29, coverapi/shipping.py)
        rate = delivery.quote(settings()["shipping"], req.country, req.postcode,
                              record["quote"].get("fabric_m2"), shop_params(auth))  # fmt: skip
        if rate is None:
            raise HTTPException(400, "we do not deliver to this country yet")
        shipping = rate.eur
        total = round(record["quote"]["price"]["sale_eur"] + record["support_eur"] + shipping, 2)
        token = secrets.token_urlsafe(18)
        # an existing cover (ADR-118): the order names the model and the price it was sold at
        stock = record.get("stock")
        data = {
            "customer": req.model_dump(exclude={"idempotency_key", "turnstile"}),
            "quote": record,
            "shipping_eur": shipping,
            "shipping_source": rate.source,
            "lang": req.lang,
            "stock": stock,
        }
        # one checkout, one order (ADR-129): a repeat gets the order the first request made
        earlier = repeated_order(req)
        if earlier is not None:
            return finish_order(int(earlier["id"]), request, repeat=True)
        try:
            with sqlite3.connect(auth.path) as db:
                cur = db.execute(
                    "INSERT INTO orders (created, token, status, email, data, total_eur, updated,"
                    " idempotency_key) VALUES (?, ?, 'awaiting_payment', ?, ?, ?, ?, ?)",
                    (time.time(), token, req.email.strip(), json.dumps(data), total, time.time(),
                     req.idempotency_key),
                )  # fmt: skip
                oid = cur.lastrowid
        except sqlite3.IntegrityError:  # the same key at the same moment: the other one won
            earlier = repeated_order(req)
            if earlier is None:
                raise
            return finish_order(int(earlier["id"]), request, repeat=True)
        return finish_order(int(oid or 0), request, repeat=False)

    @app.get("/api/shop/order/{token}")
    def shop_order_status(token: str) -> dict[str, Any]:
        with sqlite3.connect(auth.path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM orders WHERE token=?", (token,)).fetchone()
        if row is None:
            raise HTTPException(404, "no such order")
        d = json.loads(row["data"])
        # to the customer, waiting for production is simply "paid" (ADR-128)
        shown = "paid" if row["status"] == WAITING_PRODUCTION else row["status"]
        return {"order": row["id"], "status": shown, "total_eur": row["total_eur"],
                "created": row["created"], "product": d["quote"]["quote"]["product"],
                "colour": d["quote"]["quote"]["colour"],
                "stock": (d["quote"].get("stock") or {}).get("name")}  # fmt: skip

    @app.post("/api/shop/mollie")
    async def mollie_webhook(request: Request) -> dict[str, Any]:
        limit(request, per_minute=60)  # each call makes us ask Mollie
        form = await request.form()
        pid = str(form.get("id") or "")
        if not re.fullmatch(r"tr_[A-Za-z0-9]{4,40}", pid):
            raise HTTPException(400, "no payment id")
        # asking Mollie, SQLite and the mails block: in the threadpool, never on the event loop,
        # so a slow Mollie delays this request only (review H1)
        return await run_in_threadpool(mollie_payment_changed, pid)

    def mollie_payment_changed(pid: str) -> dict[str, Any]:
        try:
            pay = mollie("GET", f"/payments/{pid}")  # never trust the webhook: ask Mollie
        except urllib.error.HTTPError as exc:
            if exc.code == 404:  # not a payment Mollie knows: nothing of ours, and no retries
                return {"ok": True}
            raise
        status = {"paid": "paid", "failed": "failed", "canceled": "cancelled",
                  "expired": "cancelled"}.get(pay.get("status", ""), None)  # fmt: skip
        if status:
            with sqlite3.connect(auth.path) as db:
                row = db.execute("SELECT id, total_eur FROM orders WHERE mollie_id=?",
                                 (pid,)).fetchone()  # fmt: skip
            if row is None:
                return {"ok": True}
            if status == "paid":
                problem = payment_mismatch(pay, int(row[0]), float(row[1]),
                                           payment_mode(settings()))  # fmt: skip
                if problem:  # never produce on a payment that is not this order's (ADR-123)
                    notify(f"Order {row[0]}: Mollie payment {pid} does not match", problem)
                    return {"ok": True}
            # paid: waiting for production until someone in the studio sends it (ADR-128); the
            # update takes an order only once, so a repeated webhook changes nothing
            new = WAITING_PRODUCTION if status == "paid" else status
            # the payment's mode goes with the order: a Mollie test payment moved no money, and
            # Send to production refuses it (security review 10 Dec 2026, F7; ADR-172)
            mode = str(pay.get("mode") or "") if status == "paid" else ""
            with sqlite3.connect(auth.path) as db:
                cur = db.execute("UPDATE orders SET status=?, updated=?, data=CASE WHEN ?='' "
                                 "THEN data ELSE json_set(data, '$.payment_mode', ?) END "
                                 "WHERE mollie_id=? AND status='awaiting_payment'",
                                 (new, time.time(), mode, mode, pid))  # fmt: skip
            if status == "paid" and cur.rowcount and mode == "test":
                notify(f"Order {row[0]}: a Mollie TEST payment, no money received",
                       f"Order {row[0]} was paid with a Mollie test payment (EUR {row[1]}): no "
                       "money moved. Send to production refuses it; cancel it in Shop → Orders. "
                       "A live shop needs a live_ Mollie key (Shop → Settings).")  # fmt: skip
            elif status == "paid" and cur.rowcount:
                notify(f"Order {row[0]} is paid: waiting for production",
                       f"Order {row[0]} is paid (EUR {row[1]}). It waits for production: Shop → "
                       "Orders or Work → Workshop, Send to production.")  # fmt: skip
        return {"ok": True}

    # ---- the customer's sizes against our range, and the learning mode (ADR-064) -------------
    def _match_row(token: str) -> dict[str, Any] | None:
        with sqlite3.connect(auth.path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM match_requests WHERE token=?", (token,)).fetchone()
        return dict(row) if row else None

    def _lang_prefix(lang: str) -> str:
        langs = site_languages(auth)
        return "" if not langs or lang == langs[0] else f"{lang}/"

    @app.post("/api/shop/match")
    def shop_match(req: MatchIn, request: Request) -> dict[str, Any]:
        """Which existing cover fits these sizes. Learning mode (shadow): the customer leaves an
        e-mail address and a colleague confirms the proposal first; auto: the answer at once."""
        from coverengine import match as mt

        limit(request)
        no_bots(req.website)
        # Turnstile guards the form that mails us (an e-mail given); the configurator's own
        # automatic look-up while sizes change stays free, limited per minute as before
        if req.email and not turnstile_ok(req.turnstile, client_ip(request)):
            raise HTTPException(400, "please try again")
        bbq_refused(req.product, auth, request)
        p = shop_params(auth)
        mode = str(p["match.mode"])
        email = (req.email or "").strip()
        if mode == "shadow" and not EMAIL.match(email):
            raise HTTPException(400, "please give your e-mail address: we answer within a day")
        try:
            r = mt.match(
                req.product,
                req.sizes,
                store.models,
                p,
                top=8,  # param-ok: candidates
                listing=match_list.for_data(data),
            )
        except (ValueError, CoverError) as exc:
            raise HTTPException(400, str(exc)) from None
        best = r["matches"][0] if r["matches"] else None
        token = secrets.token_urlsafe(18)
        auto = mode == "auto"
        chosen = (
            (best["model_id"] if best and r["decision"] != "custom" else "custom") if auto else None
        )
        with sqlite3.connect(auth.path) as db:
            cur = db.execute(
                "INSERT INTO match_requests (created, token, email, name, lang, product, given, "
                "result, best_model, best_pct, decision, mode, status, chosen, chosen_by, "
                "answered) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (time.time(), token, email or None, req.name, req.lang, req.product,
                 json.dumps(req.sizes), json.dumps(r), best["model_id"] if best else None,
                 best["score_pct"] if best else 0.0, r["decision"], mode,
                 "answered" if auto else "open", chosen, "auto" if auto else None,
                 time.time() if auto else None),
            )  # fmt: skip
            mid = cur.lastrowid
        if auto:
            return {"mode": mode, "token": token, "decision": r["decision"],
                    "match": best, "threshold_pct": r["threshold_pct"]}  # fmt: skip
        pct = f"{best['score_pct']} % {best['model_id']}" if best else "no cover of this kind"
        notify(f"Match request {mid}: {req.product}, best {pct}",
               f"{req.name or ''} <{email}> asks which cover fits:\n{json.dumps(req.sizes)}\n"
               f"Best: {pct}. Confirm or change it on the admin page, Matches.")  # fmt: skip
        return {"mode": mode, "token": token, "status": "open"}

    @app.get("/api/shop/match/{token}")
    def shop_match_answer(token: str) -> dict[str, Any]:
        row = _match_row(token)
        if row is None:
            raise HTTPException(404, "no such request")
        if row["status"] != "answered":
            return {"status": "open"}
        r = json.loads(row["result"])
        chosen = row["chosen"]
        match = None
        if chosen and chosen != "custom":
            match = next((m for m in r["matches"] if m["model_id"] == chosen), None) or r.get(
                "chosen_entry"
            )
        return {"status": "answered", "product": row["product"], "sizes": json.loads(row["given"]),
                "decision": "custom" if chosen == "custom" else r["decision"] if match is None
                else ("existing" if match["score_pct"] >= r["threshold_pct"] else "choice"),
                "match": match, "note": row["note"]}  # fmt: skip

    @app.get("/api/admin/matches")
    def matches(request: Request) -> dict[str, Any]:
        require(request, "edit")
        with sqlite3.connect(auth.path) as db:
            db.row_factory = sqlite3.Row
            rows = [dict(x) for x in db.execute(
                "SELECT * FROM match_requests ORDER BY id DESC LIMIT 300")]  # fmt: skip
        for x in rows:
            x["result"], x["given"] = json.loads(x["result"]), json.loads(x["given"])
        return {"requests": rows, "mode": str(shop_params(auth)["match.mode"])}

    @app.put("/api/admin/matches/{mid}")
    def answer_match(mid: int, req: MatchAnswer, request: Request) -> dict[str, Any]:
        """A colleague's answer: the proposed cover, another one, or custom. Every change of the
        proposal is stored: that is what the learning page counts."""
        from coverengine import match as mt

        user = require(request, "edit")
        with sqlite3.connect(auth.path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM match_requests WHERE id=?", (mid,)).fetchone()
        if row is None:
            raise HTTPException(404, "no such request")
        r = json.loads(row["result"])
        proposed = (
            row["best_model"] if row["decision"] != "custom" and row["best_model"] else "custom"
        )
        if req.chosen != "custom" and not any(m["model_id"] == req.chosen for m in r["matches"]):
            e = mt.entry(store.models, req.chosen, row["product"], json.loads(row["given"]),
                         shop_params(auth), match_list.for_data(data))  # fmt: skip
            if e is None:
                raise HTTPException(400, f"no cover {req.chosen}")
            r["chosen_entry"] = e
        with sqlite3.connect(auth.path) as db:
            db.execute("UPDATE match_requests SET status='answered', chosen=?, chosen_by=?, "
                       "changed=?, note=?, answered=?, result=? WHERE id=?",
                       (req.chosen, user.username, int(req.chosen != proposed), req.note,
                        time.time(), json.dumps(r), mid))  # fmt: skip
        auth.log(user, "match answered", {"request": mid, "chosen": req.chosen,
                                          "changed": req.chosen != proposed})  # fmt: skip
        if row["email"]:
            c = site.read("live")["ui"]["words"]
            lang = row["lang"] or "nl"
            link = f"{shop_root(auth, request)}{_lang_prefix(lang)}match/{row['token']}"
            notify(tr(c["proposal"], lang), f"{tr(c['proposal'], lang)}:\n{link}\n",
                   to=row["email"])  # fmt: skip
        return {"ok": True, "changed": req.chosen != proposed}

    @app.get("/api/admin/learning")
    def learning(request: Request) -> dict[str, Any]:
        """Per match band: how many requests, how often a colleague changed the proposal, and
        how the delivered covers fit (the customers' answers, returns)."""
        require(request, "admin")  # Shop → Requests is the admins' (ADR-164)
        with sqlite3.connect(auth.path) as db:
            db.row_factory = sqlite3.Row
            reqs = [dict(x) for x in db.execute("SELECT * FROM match_requests")]
            orders_ = [dict(x) for x in db.execute("SELECT id, status, data FROM orders")]
            fb = {x["order_id"]: x["score"] for x in db.execute("SELECT * FROM fit_feedback")}
        pct_of = {x["token"]: float(x["best_pct"] or 0) for x in reqs}
        out = []
        for lo, hi in BANDS:
            rs = [x for x in reqs if lo <= float(x["best_pct"] or 0) < hi]
            staff = [x for x in rs if x["chosen_by"] not in (None, "auto")]
            os_ = []
            for o in orders_:
                tok = json.loads(o["data"]).get("quote", {}).get("match_token")
                if tok in pct_of and lo <= pct_of[tok] < hi:
                    os_.append(o)
            scores = [fb[o["id"]] for o in os_ if o["id"] in fb]
            out.append({
                "band": f"{lo}–{min(hi, 100)} %", "requests": len(rs),
                "answered_by_staff": len(staff),
                "changed": sum(1 for x in staff if x["changed"]),
                "custom_chosen": sum(1 for x in rs if x["chosen"] == "custom"),
                "orders": len(os_), "fit_answers": len(scores),
                "fit_avg": round(sum(scores) / len(scores), 2) if scores else None,
                "returns": sum(1 for o in os_ if o["status"] == "returned"),
            })  # fmt: skip
        p = shop_params(auth)
        return {"bands": out, "threshold_pct": float(p["match.threshold_pct"]),
                "choice_pct": float(p["match.choice_pct"]),
                "mode": str(p["match.mode"])}  # fmt: skip

    # ---- the scroll story's data (ADR-067) ---------------------------------------------------
    story_dir = data / "story"

    def _story(model: str) -> Path:
        from coverengine import story as st

        if model != settings()["story_model"] or not re.fullmatch(r"suns-[a-z0-9-]{1,120}", model):
            raise HTTPException(404, "no such story")
        out = story_dir / model
        if not (out / "story.bin").is_file():
            out.mkdir(parents=True, exist_ok=True)
            try:
                meta, blob = st.build(store.models / model, shop_params(auth))
                glb = st.furniture_glb(store.models / model)
            except (OSError, ValueError, CoverError) as exc:
                raise HTTPException(404, f"no story for {model}: {exc}") from None
            (out / "story.json").write_text(json.dumps(meta), encoding="utf-8")
            (out / "furniture.glb").write_bytes(glb)
            (out / "story.bin").write_bytes(blob)
        return out

    @app.get("/api/shop/story/{model}.json")
    def story_meta(model: str) -> Response:
        return Response((_story(model) / "story.json").read_bytes(), media_type="application/json",
                        headers={"Cache-Control": "public, max-age=3600"})  # fmt: skip

    @app.get("/api/shop/story/{model}.bin")
    def story_bin(model: str, request: Request) -> Response:
        return model_response(request, (_story(model) / "story.bin").read_bytes(),
                              "application/octet-stream", "public, max-age=3600")  # fmt: skip

    @app.get("/api/shop/story/{model}-furniture.glb")
    def story_furniture(model: str, request: Request) -> Response:
        return model_response(request, (_story(model) / "furniture.glb").read_bytes(),
                              "model/gltf-binary", "public, max-age=3600")  # fmt: skip

    # ---- the fit question after delivery -----------------------------------------------------
    def fit_mails() -> int:
        """Shipped orders older than fit_mail.days get one question: how does it fit?"""
        s = settings()
        if not s["fit_mail"].get("enabled") or not s["domain"] or not mailer.configured(auth):
            return 0
        days = float(s["fit_mail"].get("days") or 14)  # noqa: PLR2004 - two weeks
        base = "https://" + str(s["domain"]).removeprefix("https://").strip("/")
        sent = 0
        with sqlite3.connect(auth.path) as db:
            rows = db.execute(
                "SELECT id, email, data FROM orders WHERE status='shipped' AND feedback_sent IS "
                "NULL AND updated < ?", (time.time() - days * DAY_S,)).fetchall()  # fmt: skip
        words = site.read("live")["ui"]["words"]
        for oid, email, d in rows:
            ref = f"fit:{oid}"  # one question per order, through the outbox (ADR-129)
            if mailer.queued(auth, ref):
                continue  # queued before; feedback_sent follows once the server accepts it
            lang = json.loads(d).get("lang") or "nl"
            token = secrets.token_urlsafe(18)
            link = f"{base}/{_lang_prefix(lang)}fit/{token}"
            with sqlite3.connect(auth.path) as db:
                db.execute("UPDATE orders SET feedback_token=? WHERE id=?", (token, oid))
            if notify(tr(words["fit_title"], lang), f"{tr(words['fit_title'], lang)}\n{link}\n",
                      to=email, kind="fit", ref=ref) is not None:  # fmt: skip
                sent += 1
        return sent

    def fit_loop() -> None:
        while True:
            try:
                fit_mails()
            except Exception:  # noqa: BLE001 - said in the journal; again in an hour
                log.exception("fit mails")
            time.sleep(3600)  # noqa: PLR2004 - hourly

    threading.Thread(target=fit_loop, daemon=True, name="fit-mails").start()
    app.state.fit_mails = fit_mails

    def _order_by_fit(token: str) -> tuple[int, str]:
        with sqlite3.connect(auth.path) as db:
            row = db.execute("SELECT id, data FROM orders WHERE feedback_token=?",
                             (token,)).fetchone()  # fmt: skip
        if row is None or not re.fullmatch(r"[A-Za-z0-9_-]{10,40}", token):
            raise HTTPException(404, "no such order")
        return int(row[0]), str(json.loads(row[1])["quote"]["quote"]["product"])

    @app.get("/api/shop/fit/{token}")
    def fit_get(token: str) -> dict[str, Any]:
        oid, product = _order_by_fit(token)
        with sqlite3.connect(auth.path) as db:
            done = db.execute("SELECT 1 FROM fit_feedback WHERE order_id=?", (oid,)).fetchone()
        return {"order": oid, "product": product, "answered": bool(done)}

    @app.post("/api/shop/fit/{token}")
    def fit_post(token: str, req: FitIn, request: Request) -> dict[str, Any]:
        limit(request, per_minute=10)
        oid, _ = _order_by_fit(token)
        with sqlite3.connect(auth.path) as db:
            db.execute("DELETE FROM fit_feedback WHERE order_id=?", (oid,))
            db.execute("INSERT INTO fit_feedback (created, order_id, score, comment) "
                       "VALUES (?, ?, ?, ?)",
                       (time.time(), oid, req.score, req.comment))  # fmt: skip
        notify(f"Fit answer, order {oid}: {req.score}/5", req.comment or "")
        return {"ok": True}

    @app.post("/api/shop/fit/{token}/photo")
    async def fit_photo(token: str, request: Request) -> dict[str, Any]:
        limit(request, per_minute=10)
        oid, _ = _order_by_fit(token)
        body = await request.body()
        kind = {b"\xff\xd8\xff": "jpg", b"\x89PNG": "png", b"RIFF": "webp"}
        ext = next((v for k, v in kind.items() if body.startswith(k)), None)
        if ext is None or len(body) > PHOTO_MAX:
            raise HTTPException(400, "a JPEG, PNG or WebP photo up to 6 MB")
        name = f"order-{oid}.{ext}"
        (photos / name).write_bytes(body)
        with sqlite3.connect(auth.path) as db:
            db.execute("UPDATE fit_feedback SET photo=? WHERE order_id=?", (name, oid))
        return {"ok": True}

    @app.get("/api/admin/feedback")
    def feedback(request: Request) -> dict[str, Any]:
        require(request, "admin")  # customers' answers and photos (ADR-164)
        with sqlite3.connect(auth.path) as db:
            db.row_factory = sqlite3.Row
            # the cover the order was cut from, for Work → Workshop (ADR-124), whatever its age
            rows = [dict(x) for x in db.execute(
                "SELECT f.*, o.model_id AS model_id FROM fit_feedback f "
                "LEFT JOIN orders o ON o.id = f.order_id ORDER BY f.id DESC")]  # fmt: skip
        return {"feedback": rows}

    @app.get("/api/admin/feedback/photo/{name}")
    def feedback_photo(name: str, request: Request) -> Response:
        require(request, "edit")  # also on Work → Workshop's fits (ADR-124)
        if not re.fullmatch(r"order-\d+\.(jpg|png|webp)", name) or not (photos / name).is_file():
            raise HTTPException(404, "no such photo")
        media = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[
            name.rsplit(".", 1)[1]
        ]
        return Response((photos / name).read_bytes(), media_type=media)

    # ---- orders (admin) and the way into production ------------------------------------------
    producing = threading.Lock()  # one order made at a time: two clicks never build it twice

    def produce(oid: int) -> str:
        """An order someone in the studio sent to production (`released`, ADR-128) as a cover
        model, calculated to the end, on the Desk as an order for its quick approval; the
        cutting table's DXF follows that approval. Never an order that was not released."""
        with producing:
            return _produce(oid)

    def _produce(oid: int) -> str:
        from coverengine import drawn
        from coverengine.catalogue import set_info
        from coverengine.cli import main as cover
        from coverengine.io.kind import confirm

        from coverapi import desk
        from coverapi.cover_file import cover_lock, write_cover
        from coverapi.jobs import JobSpec

        with sqlite3.connect(auth.path) as db:
            row = db.execute("SELECT data, model_id, released, released_by FROM orders WHERE id=?",
                             (oid,)).fetchone()  # fmt: skip
        if row is None:
            raise HTTPException(404, "no such order")
        if row[1]:
            return str(row[1])
        if row[2] is None:  # the click is the only way in (owner, 13 Oct 2026, question 86 b)
            raise HTTPException(409, f"order {oid} is not sent to production yet")
        who = str(row[3] or "the studio")
        d = json.loads(row[0])
        b2b = bool(d.get("b2b"))
        learning = store.root / "learning"
        if d["quote"].get("stock"):  # an existing cover: cut from its own, tested pattern
            model_id = str(d["quote"]["stock"]["model_id"])
            if not (store.models / model_id).is_dir():
                raise HTTPException(409, f"order {oid}: the existing cover {model_id} is gone")
            st = desk.mark_order(store.models / model_id, oid, who, learning, b2b)
            with sqlite3.connect(auth.path) as db:
                db.execute("UPDATE orders SET model_id=?, status='in_production', updated=? "
                           "WHERE id=?", (model_id, time.time(), oid))  # fmt: skip
            held = (st.get("order") or {}).get("approved")
            ready = ("its approval holds: the DXF is ready" if held
                     else "it waits on the Desk for a quick approval; the DXF follows")  # fmt: skip
            notify(f"Order {oid}: cut the existing cover {model_id}",
                   f"Order {oid} was sent to production by {who}. It is an existing cover from "
                   f"the range: {model_id} (cut.dxf of that model); {ready}.")  # fmt: skip
            return model_id
        qd = d["quote"]["quote"]
        p = shop_params(auth)
        roll = float(p["roll.usable_width_mm"]) - 2 * float(p["stitching.allowance_mm"])
        pieces = drawn.build(qd["shape"], qd["sizes_cm"], roll, float(p["hem.allowance_mm"]))
        model_id = f"order-{oid}"
        model = store.models / model_id
        src = store.uploads / model_id / "cover.glb"
        src.parent.mkdir(parents=True, exist_ok=True)
        drawn.scene(pieces).export(src)
        if cover(["import", str(src), "--out", str(model), "--units", "mm", "--up", "z"]):
            raise HTTPException(500, "the order's cover could not be made")
        confirm(model, "cover")
        c = d["customer"]
        sizes = ", ".join(f"{k} {v}" for k, v in qd["sizes_cm"].items())
        support = d["quote"]["input"]["support"]
        notes = (f"Shop order {oid}: {c['name']} ({c['city']}), {qd['product']} {sizes}, "
                 f"{qd['colour']}, support {support}")  # fmt: skip
        # cover.json's read-modify-writes under the cover's lock, never half written (review M1)
        with cover_lock(model):
            if qd["product"] in ("dining_set", "round_set"):
                doc = json.loads((model / "cover.json").read_text())
                doc.setdefault("parameters", {}).setdefault("features", {})["middle_cord"] = True
                write_cover(model / "cover.json", doc)
            set_info(model, {"status": "draft", "tags": ["order", "shop"], "notes": notes})
        desk.mark_order(model, oid, who, learning, b2b)  # first in the Desk's queue (ADR-128)
        jobs.submit(JobSpec(model_id, ["hull", "cut", "flatten", "export"], {}))
        with sqlite3.connect(auth.path) as db:
            db.execute("UPDATE orders SET model_id=?, status='in_production', updated=? "
                       "WHERE id=?", (model_id, time.time(), oid))  # fmt: skip
        notify(f"Order {oid} in production: {model_id}",
               f"Order {oid} was sent to production by {who}. Its cover {model_id} is being "
               "calculated and waits on the Desk for a quick approval; the DXF "
               "follows.")  # fmt: skip
        return model_id

    app.state.shop_produce = produce  # a B2B order on account goes the same way (ADR-104)

    def release(oid: int, who: str, test_payment_ok: bool = False) -> str:
        """Send to production (ADR-128): marks the order released, once, then makes its cover.
        A second click finds it released and returns the same cover. A B2B line's outbox row is
        marked dispatched after the cover is made; a crash in between is picked up by the B2B
        outbox's restart recovery, which drains released lines only. An order paid with a
        Mollie test payment only with `test_payment_ok` (an admin's deliberate test, ADR-172)."""
        now = time.time()
        marks = ",".join("?" * len(RELEASABLE))
        with sqlite3.connect(auth.path) as db:
            row = db.execute("SELECT status, released, model_id, "
                             "json_extract(data, '$.payment_mode') FROM orders WHERE id=?",
                             (oid,)).fetchone()  # fmt: skip
            if row is None:
                raise HTTPException(404, "no such order")
            if row[1] is None and not row[2] and row[3] == "test" and not test_payment_ok:
                raise HTTPException(409, f"order {oid} was paid with a Mollie TEST payment: no "
                                    "money was received. Cancel it; an admin can still send it "
                                    "to production as a test")  # fmt: skip
            if row[1] is None and not row[2]:
                cur = db.execute(
                    f"UPDATE orders SET released=?, released_by=?, updated=? WHERE id=? "  # noqa: S608
                    f"AND released IS NULL AND status IN ({marks})",
                    (now, who, now, oid, *RELEASABLE),
                )  # fmt: skip
                if not cur.rowcount:
                    raise HTTPException(409, f"order {oid} is {row[0]}: only a paid order, or one "
                                        "on account, goes to production")  # fmt: skip
            elif row[2]:
                return str(row[2])  # sent before and made: the same cover, nothing again
            try:
                done = db.execute("SELECT dispatched FROM b2b_dispatch WHERE order_id=?",
                                  (oid,)).fetchone()  # fmt: skip
            except sqlite3.OperationalError:  # no B2B shop installed
                done = None
            if done and done[0]:
                return ""  # a B2B line already dispatched: never twice
        model_id = str(app.state.shop_produce(oid) or "")
        with sqlite3.connect(auth.path) as db:
            try:
                db.execute("UPDATE b2b_dispatch SET dispatched=1 WHERE order_id=?", (oid,))
            except sqlite3.OperationalError:  # no B2B shop installed
                pass
        return model_id

    def workshop_orders() -> list[dict[str, Any]]:
        """The orders waiting for production or in it, for Work → Workshop: what to make, never
        a price or an e-mail address (the workshop login sees this, ADR-128)."""
        with sqlite3.connect(auth.path) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT id, created, status, data, model_id, released, released_by FROM orders "
                "WHERE status IN ('paid', 'waiting_production', 'on_account', 'in_production') "
                "ORDER BY id DESC LIMIT 300"
            ).fetchall()  # fmt: skip
        out = []
        for r in rows:
            d = json.loads(r["data"])
            q = (d.get("quote") or {}).get("quote") or {}
            c = d.get("customer") or {}
            b = d.get("b2b") or {}
            waiting = r["released"] is None and r["status"] in RELEASABLE
            out.append({
                "id": r["id"], "created": r["created"],
                "status": WAITING_PRODUCTION if waiting else r["status"],
                "model_id": r["model_id"], "released": r["released"],
                "released_by": r["released_by"], "product": q.get("product"),
                "colour": q.get("colour"), "sizes_cm": q.get("sizes_cm"),
                "stock": ((d.get("quote") or {}).get("stock") or {}).get("name"),
                "qty": b.get("qty") or 1, "company": b.get("company"),
                "customer": c.get("name"), "city": c.get("city"),
            })  # fmt: skip
        return out

    app.state.workshop_orders = workshop_orders

    @app.get("/api/admin/orders")
    def orders(request: Request) -> dict[str, Any]:
        require(request, "admin")  # customers' details and order tokens: Shop → Orders (ADR-164)
        with sqlite3.connect(auth.path) as db:
            db.row_factory = sqlite3.Row
            rows = [dict(r) for r in db.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 300")]
        for r in rows:
            r["data"] = json.loads(r["data"])
        return {"orders": rows, "statuses": list(STATUSES)}

    @app.put("/api/admin/orders/{oid}")
    def change_order(oid: int, request: Request, req: dict[str, Any]) -> dict[str, Any]:
        user = require(request, "admin")  # Shop → Orders is the admins' (ADR-164)
        status = str(req.get("status", ""))
        if status not in STATUSES:
            raise HTTPException(400, f"status: one of {', '.join(STATUSES)}")
        if status == "in_production":  # only through Send to production (ADR-128)
            with sqlite3.connect(auth.path) as db:
                row = db.execute("SELECT released FROM orders WHERE id=?", (oid,)).fetchone()
            if row is None or row[0] is None:
                raise HTTPException(400, "use Send to production: it makes the cover and sends it "
                                    "to the Desk")  # fmt: skip
        with sqlite3.connect(auth.path) as db:
            db.execute(
                "UPDATE orders SET status=?, updated=? WHERE id=?", (status, time.time(), oid)
            )
            row = db.execute("SELECT email, token FROM orders WHERE id=?", (oid,)).fetchone()
        auth.log(user, "order status", {"order": oid, "status": status})
        if row:
            words = {"paid": "is betaald / is paid",
                     "in_production": "wordt gemaakt / is being made",
                     "sewn": "is genaaid / is sewn", "shipped": "is verzonden / has been shipped",
                     "cancelled": "is geannuleerd / is cancelled"}  # fmt: skip
            if status in words:
                notify(f"Je hoes {words[status]}", f"Bestelling / order {oid}: {words[status]}.\n"
                       f"{shop_root(auth, request)}order/{row[1]}\n", to=row[0])  # fmt: skip
        return {"ok": True}

    @app.post("/api/admin/orders/{oid}/produce")
    def order_produce(oid: int, request: Request, test_payment: bool = False) -> dict[str, Any]:
        """Send to production: someone in the studio decides when a paid order (or one on
        account) is made (owner, 13 Oct 2026, question 86 b; ADR-128). `test_payment`: an
        admin sends an order paid in Mollie's test mode anyway (ADR-172)."""
        user = require(request, "admin" if test_payment else "edit")
        model_id = release(oid, user.name or user.username, test_payment)
        detail = {
            "order": oid,
            "model": model_id,
            **({"test_payment": True} if test_payment else {}),
        }
        auth.log(user, "order to production", detail)
        return {"model_id": model_id}


# ---- the shop's pages for people, search engines and AI assistants (ADR-062) ------------------


def _esc(s: Any) -> str:
    import html

    return html.escape(str(s or ""), quote=True)


OG_LOCALES = {"nl": "nl_NL", "en": "en_GB", "de": "de_DE", "fr": "fr_FR", "es": "es_ES",
              "it": "it_IT", "da": "da_DK", "sv": "sv_SE", "no": "nb_NO", "pl": "pl_PL",
              "pt": "pt_PT"}  # fmt: skip


def legal_html(text: str) -> str:
    """A legal text as HTML: "## " a heading, "- " list items, a blank line a paragraph; the
    "draft — to approve" line stands out (ADR-103)."""
    out = []
    for block in (b.strip() for b in text.split("\n\n")):
        if not block:
            continue
        lines = block.split("\n")
        if shop_legal.is_draft(block):
            out.append(f'<p class="s-draft"><strong>{_esc(block)}</strong></p>')
        elif block.startswith("## "):
            out.append(f"<h2>{_esc(lines[0][3:])}</h2>")
            if lines[1:]:
                out.append(legal_html("\n".join(lines[1:])))
        elif all(x.startswith("- ") for x in lines):
            out.append("<ul>" + "".join(f"<li>{_esc(x[2:])}</li>" for x in lines) + "</ul>")
        else:
            out.append("<p>" + "<br />".join(_esc(x) for x in lines) + "</p>")
    return "".join(out)


def install_pages(app: FastAPI, auth: Any, web_dir: Path) -> None:
    """/shop/... : shop.html with the content already in it (title, description, JSON-LD, the
    text), so search engines and AI assistants read the site without running JavaScript; plus
    robots.txt, sitemap.xml and llms.txt."""
    from coverengine import quote as q
    from fastapi.responses import HTMLResponse, PlainTextResponse

    template = web_dir / "shop.html"

    def site() -> Site:
        s: Site = app.state.site
        return s

    def lang_of(request: Request, prefix: str | None) -> str:
        langs = site_languages(auth)
        if prefix in langs:
            return str(prefix)
        want = request.query_params.get("lang", "")
        return want if want in langs else langs[0]

    def base(request: Request) -> str:
        s = merged(SHOP_DEFAULTS, auth.setting(SHOP_SETTING, {}) or {})
        if s["domain"]:
            return "https://" + str(s["domain"]).removeprefix("https://").rstrip("/")
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
        scheme = "https" if request.headers.get("x-forwarded-proto") == "https" else "http"
        return f"{scheme}://{host}"

    def render(request: Request, page: str, prefix: str | None = None) -> HTMLResponse:
        if not template.is_file():
            raise HTTPException(404, "the shop is not built")
        token = request.query_params.get("preview")
        draft = bool(token) and secrets.compare_digest(
            token or "", auth.setting(PREVIEW_SETTING, "") or "x"
        )
        c = site().read("draft" if draft else "live")
        langs = site_languages(auth)
        lang = lang_of(request, prefix)
        s = merged(SHOP_DEFAULTS, auth.setting(SHOP_SETTING, {}) or {})
        company = s["company"]
        tail = "" if page == "home" else page

        def url_in(x: str) -> str:
            return shop_root(auth, request) + ("" if x == langs[0] else f"{x}/") + tail

        url = url_in(lang)
        w = c["ui"]["words"]
        site_title = title = tr(c["meta"]["title"], lang)
        desc = tr(c["meta"]["description"], lang)
        own = (c["meta"].get("pages") or {}).get(page)  # ADR-103: per page, per language
        if own:
            title = f"{tr(own['title'], lang)} · {site_title}"
            desc = tr(own.get("description"), lang) or desc
        private = page.startswith(("order/", "match/", "fit/"))  # a customer's own link
        missing = page == "404"
        if missing:
            title = f"{tr(w.get('not_found'), lang) or 'Not found'} · {site_title}"
        image = str(s.get("og_image") or "") or "/brand/og-shop.png"
        if image.startswith("/"):
            image = shop_root(auth, request).rstrip("/") + image
            if image.startswith("http") and "/shop/" in image:  # the studio's own /shop/
                image = image.replace("/shop/", "/", 1)
        ld: list[dict[str, Any]] = [
            {"@context": "https://schema.org", "@type": "Organization",
             "name": company["name"] or "Covers", "url": shop_root(auth, request),
             "email": company["email"] or None, "telephone": company["phone"] or None,
             "address": {"@type": "PostalAddress", "streetAddress": company["street"] or None,
                         "postalCode": company["postcode"] or None,
                         "addressLocality": company["city"] or None,
                         "addressCountry": company["country"] or None}},
            {"@context": "https://schema.org", "@type": "Product",
             "name": tr(c["hero"]["title"], lang), "description": desc,
             "brand": company["name"] or "Covers",
             "material": "Sunbrella Coverlast: polyester with an acrylic coating",
             "offers": {"@type": "AggregateOffer", "priceCurrency": "EUR",
                        "availability": "https://schema.org/MadeToOrder"}},
            {"@context": "https://schema.org", "@type": "HowTo",
             "name": tr(c["hero"]["cta"], lang), "inLanguage": lang,
             "step": [{"@type": "HowToStep", "position": i + 1, "name": tr(st["title"], lang),
                       "text": tr(st["text"], lang)} for i, st in enumerate(c["steps"])]},
            {"@context": "https://schema.org", "@type": "FAQPage", "inLanguage": lang,
             "mainEntity": [{"@type": "Question", "name": tr(f["q"], lang),
                             "acceptedAnswer": {"@type": "Answer", "text": tr(f["a"], lang)}}
                            for f in c["faq"]]},
        ]  # fmt: skip
        alternates = (
            "".join(
                f'<link rel="alternate" hreflang="{x}" href="{_esc(url_in(x))}" />\n' for x in langs
            )
            + f'<link rel="alternate" hreflang="x-default" href="{_esc(url_in(langs[0]))}" />\n'
        )
        hidden = draft or private or missing
        head = (
            f"<title>{_esc(title)}</title>\n"
            f'<meta name="description" content="{_esc(desc)}" />\n'
            + ("" if hidden else f'<link rel="canonical" href="{_esc(url)}" />\n' + alternates)
            + f'<meta property="og:title" content="{_esc(title)}" />\n'
            f'<meta property="og:description" content="{_esc(desc)}" />\n'
            f'<meta property="og:locale" content="{_esc(OG_LOCALES.get(lang, lang))}" />\n'
            + "".join(
                f'<meta property="og:locale:alternate" content="{_esc(OG_LOCALES.get(x, x))}" />\n'
                for x in langs
                if x != lang
            )
            + f'<meta property="og:type" content="website" />\n'
            f'<meta property="og:url" content="{_esc(url)}" />\n'
            f'<meta property="og:site_name" content="{_esc(company["name"] or site_title)}" />\n'
            f'<meta property="og:image" content="{_esc(image)}" />\n'
            '<meta property="og:image:width" content="1200" />\n'
            '<meta property="og:image:height" content="630" />\n'
            '<meta name="twitter:card" content="summary_large_image" />\n'
            + ('<meta name="robots" content="noindex" />\n' if hidden else "")
            + "".join(
                '<script type="application/ld+json">'
                + json.dumps(x, ensure_ascii=False).replace("</", "<\\/")
                + "</script>\n"
                for x in ld
            )
        )
        if page in shop_legal.PAGES:
            legal = shop_legal.texts(c, company)[page]
            body_html = f"<h1>{_esc(title.split(' · ')[0])}</h1>" + legal_html(tr(legal, lang))
        elif missing or private:
            body_html = f"<h1>{_esc(title.split(' · ')[0])}</h1>"
        else:
            body_html = (
                f"<h1>{_esc(tr(c['hero']['title'], lang))}</h1>"
                f"<p>{_esc(tr(c['hero']['subtitle'], lang))}</p>"
                f"<h2>{_esc(tr(w['how'], lang))}</h2><ol>"
                + "".join(
                    f"<li><h3>{_esc(tr(st['title'], lang))}</h3>"
                    f"<p>{_esc(tr(st['text'], lang))}</p></li>"
                    for st in c["steps"]
                )
                + f"</ol><h2>{_esc(tr(c['green']['title'], lang))}</h2><ul>"
                + "".join(f"<li>{_esc(tr(x, lang))}</li>" for x in c["green"]["points"])
                + f"</ul><h2>{_esc(tr(w['faq'], lang))}</h2>"
                + "".join(
                    f"<h3>{_esc(tr(f['q'], lang))}</h3><p>{_esc(tr(f['a'], lang))}</p>"
                    for f in c["faq"]
                )
                + f'<p><a href="{_esc(url_in(lang).removesuffix(tail))}configure">'
                + _esc(tr(c["hero"]["cta"], lang))
                + "</a></p>"
                + "<nav>"
                + "".join(
                    f'<a href="{_esc(url_in(x))}" hreflang="{x}">{x.upper()}</a> ' for x in langs
                )  # fmt: skip
                + "</nav>"
            )
        html = template.read_text(encoding="utf-8")
        html = (
            html.replace("<!--SSR-HEAD-->", head)
            .replace("<!--SSR-BODY-->", f'<main class="ssr">{body_html}</main>')
            .replace('<html lang="nl">', f'<html lang="{lang}">')
        )
        headers = {"Cache-Control": "no-cache"} if draft else {}
        if hidden:
            headers["X-Robots-Tag"] = "noindex"
        return HTMLResponse(html, status_code=404 if missing else 200, headers=headers)

    @app.get("/shop", include_in_schema=False)
    @app.get("/shop/", include_in_schema=False)
    def shop_home(request: Request) -> HTMLResponse:
        return render(request, "home")

    @app.get("/shop/{page:path}", include_in_schema=False)
    def shop_page(page: str, request: Request) -> HTMLResponse:
        parts = page.strip("/").split("/", 1)
        prefix = None
        if parts[0] in site_languages(auth):
            prefix = parts[0]
            page = parts[1] if len(parts) > 1 else ""
        page = page.strip("/")
        known = (
            page in ("", "configure", *shop_legal.PAGES)
            or re.fullmatch(r"(order|match|fit)/[A-Za-z0-9_-]{1,80}", page) is not None
        )
        if not known and (page == "b2b" or page.startswith("b2b/")):
            return render(request, "home", prefix)  # the business shop's pages (not ours)
        # ADR-103: an unknown address is a real 404 (no soft copy of the home page for search
        # engines), with the shop around it
        return render(request, (page or "home") if known else "404", prefix)

    media = Path(app.state.store.root) / "media"

    @app.get("/media/{name}", include_in_schema=False)
    def media_file(name: str) -> Response:
        """The shop's films and pictures (data/media; ADR-065), with byte ranges for video."""
        from fastapi.responses import FileResponse

        if not re.fullmatch(r"[a-z0-9_-]{1,80}\.(mp4|webm|jpg|png|webp)", name):
            raise HTTPException(404, "no such file")
        path = media / name
        if not path.is_file():
            raise HTTPException(404, "no such file")
        return FileResponse(path, headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/api/shop/demo.glb", include_in_schema=False)
    def demo_scene(request: Request) -> Response:
        """The landing page's 3D: a dining set under its cover with balloons, turning."""
        p = shop_params(auth)
        glb = q.scene_glb(
            "dining_set", {"table_length_cm": 220, "chairs": True}, p, "balloons"
        )  # param-ok
        return model_response(request, glb, "model/gltf-binary", "max-age=3600")

    @app.get("/robots.txt", include_in_schema=False)
    def robots(request: Request) -> PlainTextResponse:
        s = merged(SHOP_DEFAULTS, auth.setting(SHOP_SETTING, {}) or {})
        if s["website_link"].get("closed") and not link_ok(auth, request):
            return PlainTextResponse("User-agent: *\nDisallow: /\n")  # the studio itself
        if link_ok(auth, request):  # the website: the shop is the whole site (ADR-103)
            private = "".join(
                f"Disallow: {p}\n"
                for p in ("/api/", "/b2b", "/*/b2b", "/order/", "/*/order/", "/match/",
                          "/*/match/", "/fit/", "/*/fit/", "/*?preview=")
            )  # fmt: skip
            return PlainTextResponse(
                "User-agent: *\nAllow: /\n"
                + private
                + f"Sitemap: {shop_root(auth, request)}sitemap.xml\n"
            )
        return PlainTextResponse(
            "User-agent: *\nAllow: /shop/\nDisallow: /api/\nDisallow: /#/\n"
            f"Sitemap: {base(request)}/sitemap.xml\n"
        )

    @app.get("/sitemap.xml", include_in_schema=False)
    def sitemap(request: Request) -> Response:
        """Every public page in every language, each with its alternates (hreflang)."""
        root = shop_root(auth, request)
        langs = site_languages(auth)

        def loc(x: str, p: str) -> str:
            return _esc(f"{root}{'' if x == langs[0] else x + '/'}{p}")

        urls = "".join(
            f"<url><loc>{loc(x, p)}</loc>"
            + "".join(
                f'<xhtml:link rel="alternate" hreflang="{y}" href="{loc(y, p)}"/>' for y in langs
            )
            + f'<xhtml:link rel="alternate" hreflang="x-default" href="{loc(langs[0], p)}"/>'
            + "</url>"
            for x in langs
            for p in SITEMAP_PAGES
        )
        xml = ('<?xml version="1.0" encoding="UTF-8"?>'
               f'<urlset xmlns="{SITEMAP_NS}" xmlns:xhtml="http://www.w3.org/1999/xhtml">'
               f'{urls}</urlset>')  # fmt: skip
        return Response(xml, media_type="application/xml")

    @app.get("/llms.txt", include_in_schema=False)
    def llms(request: Request) -> PlainTextResponse:
        """For AI assistants: what this shop is, in plain words, from the live content."""
        c = site().read("live")
        s = merged(SHOP_DEFAULTS, auth.setting(SHOP_SETTING, {}) or {})
        b = shop_root(auth, request)
        lines = [f"# {s['company']['name'] or 'Covers'}", "",
                 f"> {tr(c['meta']['description'], 'en')}", "",
                 "## How it works"]  # fmt: skip
        lines += [f"- {tr(st['title'], 'en')}: {tr(st['text'], 'en')}" for st in c["steps"]]
        lines += ["", "## Sustainability"] + [f"- {tr(p, 'en')}" for p in c["green"]["points"]]
        lines += ["", "## Questions"] + [
            f"- {tr(f['q'], 'en')} {tr(f['a'], 'en')}" for f in c["faq"]
        ]
        lines += ["", "## Pages", f"- [Design your cover]({b}configure)",
                  f"- [Terms]({b}terms)", f"- [Privacy]({b}privacy)",
                  f"- [Returns]({b}returns)", f"- [Cookies]({b}cookies)",
                  f"- [Contact]({b}contact)", f"- [Warranty]({b}warranty)", "",
                  "## Languages",
                  "The shop is in " + ", ".join(site_languages(auth)) + "."]  # fmt: skip
        from coverapi.agent_api import agent_on

        sub = getattr(app.state, "agent_api", None)
        if sub is not None and agent_on(auth, request):  # ADR-139: where the agent API is open
            from coverapi.agent_pages import agent_section

            lines += ["", *agent_section(sub.state.site_root(request), sub.state.api_root(request),
                                         sub.state.feeds_root(request))]  # fmt: skip
        return PlainTextResponse("\n".join(lines) + "\n")
