"""The Spoolman tab and the settings window."""

from __future__ import annotations

from html import escape

from .assets import asset
from .spoolman import SpoolmanError, redact_url

ICON_SVG = asset("tab-icon.svg")


SIGN_IN_NOTE_SECONDS = 5


def spoolman_tab_html(url: str) -> str:
    """A page that opens Spoolman's own web UI in its place; a hint while no address is set.

    Not in a frame: on Windows OrcaSlicer's page has no origin of its own, a page framed in it gets no
    localStorage, and Spoolman then shows "500 Internal Error". A user:password in the address stays out of
    the page source: the tab opens the bare address, Spoolman's server asks for the login, and a note
    says so first, as nothing of ours is on screen afterwards."""
    try:
        shown, problem = redact_url(url), ""
    except SpoolmanError as exc:
        shown, problem = "", str(exc)
    address = escape(shown, quote=True)
    has_login = shown != url
    note = (
        "<p>Your Spoolman address has a user name and password, which OrcaSlicer's tab can't pass on. "
        "Sign in when Spoolman asks, or open Spoolman in your browser.</p>"
        if has_login
        else ""
    )
    body = (
        f'<meta http-equiv="refresh" content="{SIGN_IN_NOTE_SECONDS if has_login else 0};url={address}">'
        f'{note}<p><a href="{address}">Open Spoolman</a></p>'
        if shown
        else f"<p>{escape(problem)} Change it in Spoolman Settings (Space, then type Spoolman).</p>"
        if problem
        else "<p>Set your Spoolman address in Spoolman Settings (Space, then type Spoolman), "
        "then come back to this tab.</p>"
    )
    return (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "html,body{margin:0;height:100%;background:#1c1c1f}"
        "p{color:#a0a4ab;font:14px/1.5 system-ui,sans-serif;padding:24px 24px 0;margin:0}"
        "a{color:#a0a4ab}"
        f"</style></head><body>{body}</body></html>"
    )


SETTINGS_HTML = asset("settings.html")
ICON_INLINE = asset("icon.svg")

LIVE_NOTE = (
    "Loading changes without a restart needs an OrcaSlicer 2.6 nightly build. On this version, "
    "restart OrcaSlicer after a sync that changes presets."
)
