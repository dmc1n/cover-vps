"""Settings that fail open when they are slightly wrong, checked loudly (security review 10 Dec
2026, ADR-172): logged when the served app starts, listed in /api/admin/system
(`config_warnings`), and the errors among them shown to admins as the red banner with the
watchdog's problems (/api/admin/problems).

Each check reads only what the app reads anyway and never shows a secret: a key is "set",
"missing" or "unreadable", never its value.
"""

from __future__ import annotations

import logging
import time
from typing import Any

log = logging.getLogger("coverapi.config")
ERROR, WARNING = "error", "warning"
# Cloudflare's published Turnstile test secrets: 1x… always passes, 2x… always fails, 3x… "token
# already spent". On a live shop the first is bot protection switched off.
TURNSTILE_TEST_PASS = "1x0000000000000000000000000000000AA"


def _shop(auth: Any) -> dict[str, Any]:
    from coverapi.shop import SHOP_DEFAULTS, SHOP_SETTING, merged

    return merged(SHOP_DEFAULTS, auth.setting(SHOP_SETTING, {}) or {})


def shop_live(s: dict[str, Any]) -> bool:
    """The consumer shop is public: its domain is set or it takes live Mollie payments."""
    from coverapi.shop import payment_mode

    return bool(str(s.get("domain") or "").strip()) or payment_mode(s) == "live"


def turnstile(auth: Any) -> list[dict[str, str]]:
    """F5: Turnstile is off when its secret reads as empty; say so instead of failing open."""
    from coverapi.security import env_file_label, env_state, env_value

    secret, site = env_state("TURNSTILE_SECRET_KEY"), env_state("TURNSTILE_SITE_KEY")
    live = shop_live(_shop(auth))
    out = []
    for name, state in (("TURNSTILE_SECRET_KEY", secret), ("TURNSTILE_SITE_KEY", site)):
        if state == "unreadable":
            out.append(
                _w(
                    "turnstile",
                    ERROR,
                    f"{env_file_label()} names {name} on a line the app cannot "
                    "read (write it as NAME=value): Turnstile is treated as off",
                )
            )
    if secret == "missing" and live:
        out.append(
            _w(
                "turnstile",
                ERROR,
                "the shop is live but TURNSTILE_SECRET_KEY is not set: "
                "no bot protection on the order, request and photo forms",
            )
        )
    one_only = (secret == "set") != (site == "set") and "unreadable" not in (secret, site)
    if one_only and not (secret == "missing" and live):
        which = "TURNSTILE_SITE_KEY" if secret == "set" else "TURNSTILE_SECRET_KEY"
        out.append(
            _w(
                "turnstile",
                ERROR if live else WARNING,
                f"Turnstile has one key only: "
                f"{which} is not set, so forms are refused or never checked",
            )
        )
    if live and env_value("TURNSTILE_SECRET_KEY") == TURNSTILE_TEST_PASS:
        out.append(
            _w(
                "turnstile",
                ERROR,
                "the shop is live with Cloudflare's always-pass test "
                "secret: Turnstile lets every bot through",
            )
        )
    return out


def smtp(auth: Any) -> list[dict[str, str]]:
    """F8: a mail server saved before 10 Dec 2026 with security 'none' and a login (saving it now
    is refused); the app still sends with it until an admin changes it."""
    from coverapi import mailer

    if not mailer.clear_text_login(mailer.settings(auth, with_password=True)):
        return []
    text = (
        "the mail server is set to security 'none' with a login: user name and password go over "
        "the network unencrypted. Settings → Mail: choose starttls or ssl"
    )
    return [_w("smtp", ERROR, text)]


def mollie(auth: Any) -> list[dict[str, str]]:
    """F7: a test_ key on the shop with its domain set. A warning, not the banner: before the
    launch the owner tests that way; Send to production refuses test payments either way."""
    from coverapi.shop import payment_mode

    s = _shop(auth)
    if payment_mode(s) != "test" or not shop_live(s):
        return []
    text = (
        "the shop has its domain set but a Mollie test_ key: payments are test payments, no money "
        "is received (Send to production refuses them). Live: a live_ key in Shop → Settings"
    )
    return [_w("mollie", WARNING, text)]


def approvers(auth: Any) -> list[dict[str, str]]:
    """F4: `desk.approvers`, `desk.required_approvers` and `questions.owners` grant rights by
    user name. A name no active editor or admin has is either dormant (a later account by that
    name gets the right silently) or has no effect; say which, never change the list (it is the
    owner's)."""
    from coverengine.params import Registry

    p = Registry.load(None).resolve()
    users = {u.username.lower(): u for u in auth.users()}
    out = []
    # the roles each list can reach (desk.approver; questions.is_owner refuses the workshop only)
    reach = {"desk.approvers": ("admin", "editor"),
             "desk.required_approvers": ("admin", "editor"),  # the two approvals (ADR-183)
             "questions.owners": ("admin", "editor", "viewer")}  # fmt: skip
    for key, roles in reach.items():
        for name in sorted({n.strip().lower() for n in str(p[key]).split(",") if n.strip()}):
            u = users.get(name)
            if u is None:
                why = "no user has that name: a user created with it later gets the right"
            elif not u.active:
                why = "that user is switched off"
            elif u.role not in roles:
                why = f"that user is a {u.role}, who never gets it"
            else:
                continue
            out.append(
                _w("approvers", WARNING, f"{key} names {name!r}: {why} (config/defaults.yaml)")
            )
    return out


def _w(key: str, level: str, text: str) -> dict[str, str]:
    return {"key": f"config:{key}", "level": level, "text": text}


CHECKS = (turnstile, smtp, mollie, approvers)


def warnings(auth: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for check in CHECKS:
        try:
            out += check(auth)
        except Exception as exc:  # noqa: BLE001 - a check never stops the app or the page
            out.append(_w(check.__name__, WARNING, f"check failed: {type(exc).__name__}"))
    return out


def as_problems(auth: Any, since: float) -> list[dict[str, Any]]:
    """The errors in the watchdog's problem format, for the admins' banner."""
    return [
        {
            "key": f"{w['key']}:{i}",
            "kind": "config",
            "subject": "",
            "text": w["text"],
            "since": since,
        }
        for i, w in enumerate(warnings(auth))
        if w["level"] == ERROR
    ]


def log_at_start(auth: Any) -> float:
    """Every warning to the journal once, at start-up; returns the start time."""
    for w in warnings(auth):
        (log.error if w["level"] == ERROR else log.warning)("config: %s", w["text"])
    return time.time()
