"""Spoolman's REST API."""

from __future__ import annotations

import base64
import http.client
import json
import re
import urllib.parse
from typing import Any

from .config import CHOICES, EXTRA_PREFIX, SHARE_FIELD, SYNCED
from .values import is_finite


class SpoolmanError(RuntimeError):
    """`refused`: Spoolman certainly didn't do what was asked. Otherwise it may have, and only the
    answer is missing."""

    def __init__(self, text: str, refused: bool = False):
        super().__init__(text)
        self.refused = refused


def normalize_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    return url if not url or "://" in url else "http://" + url


ENCODE_HINT = "In the user name and password, write / as %2F, # as %23, ? as %3F, @ as %40, [ as %5B and ] as %5D."


def split_address(url: str) -> urllib.parse.SplitResult:
    """The parts of an address, refusing one that would be read wrongly: a / ? or # in the password
    ends the host there, and part of the login would be taken for the host. The errors never quote
    the address, as it isn't clear which part of it is the login."""
    try:
        parts = urllib.parse.urlsplit(url)
        readable = parts.port != 0
    except ValueError:  # its text quotes the address
        parts, readable = None, False
    if not readable:
        raise SpoolmanError(
            "Your Spoolman address can't be read. Check the host and the port (a number from 1 to 65535)."
            + (f" {ENCODE_HINT}" if "@" in url else "")
        )
    if "@" in parts.path + parts.query + parts.fragment:
        raise SpoolmanError(f"Your Spoolman address can't be read. {ENCODE_HINT}")
    return parts


def redact_url(url: str) -> str:
    """The URL without user:password, for messages and logs."""
    parts = split_address(url)
    return urllib.parse.urlunsplit(parts._replace(netloc=parts.netloc.rpartition("@")[2])) if "@" in url else url


# Far above any real answer (a spool is about 2 KB); keeps a wrong or broken server from filling the memory.
MAX_ANSWER_BYTES = 64 * 1024 * 1024


def parse_answer(payload: bytes) -> Any:
    """JSON with the numbers no weight or price can be (NaN, Infinity, 1e999) as None."""

    def number(text: str, kind: type) -> int | float | None:
        return kind(text) if is_finite(float(text)) else None

    return json.loads(
        payload,
        parse_constant=lambda _: None,
        parse_float=lambda text: number(text, float),
        parse_int=lambda text: number(text, int),
    )


def looks_like_spool(item: Any) -> bool:
    """The shape the plugin relies on: ids are numbers, names are text, nested objects are objects."""
    if not isinstance(item, dict) or not isinstance(item.get("id"), int):
        return False
    filament = item.get("filament")
    if not isinstance(filament, dict) or not isinstance(filament.get("id"), int):
        return False
    kinds = {"vendor": dict, "extra": dict, "name": str, "material": str, "color_hex": str}
    return all(filament.get(key) is None or isinstance(filament[key], kind) for key, kind in kinds.items())


class Spoolman:
    """The bits of Spoolman's REST API the plugin uses."""

    def __init__(self, url: str, timeout: float = 10):
        self.url = normalize_url(url)
        self.shown_url = redact_url(self.url)
        self.timeout = timeout
        self.version: tuple[int, int] | None = None  # (0, 0): couldn't be read

    def request(self, method: str, path: str, body: Any = None) -> Any:
        parts = split_address(self.url + path)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise SpoolmanError(f"Not an http(s) address: {self.shown_url}")
        headers = {"Accept": "application/json"}
        if parts.username is not None:  # https://user:pass@host -> HTTP Basic auth
            login = f"{urllib.parse.unquote(parts.username)}:{urllib.parse.unquote(parts.password or '')}"
            headers["Authorization"] = "Basic " + base64.b64encode(login.encode("utf-8", "replace")).decode()
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        try:
            status, payload = self.exchange(method, parts, data, headers)
        except OSError as exc:
            raise self.unreachable(exc) from exc
        except (http.client.InvalidURL, ValueError) as exc:  # a space or another character no address has
            raise SpoolmanError(f"Not a valid address: {self.shown_url}") from exc
        except http.client.HTTPException as exc:
            raise SpoolmanError(
                f"Spoolman {method} {path}: the answer broke off or isn't HTTP ({type(exc).__name__}); "
                f"is {self.shown_url} Spoolman's address?"
            ) from exc
        if not 200 <= status < 300:
            raise SpoolmanError(f"Spoolman {method} {path}: HTTP {status}", refused=400 <= status < 500)
        if len(payload) > MAX_ANSWER_BYTES:
            raise SpoolmanError(f"Spoolman {method} {path}: the answer is too large")
        try:
            return parse_answer(payload) if payload else None
        except (ValueError, RecursionError) as exc:
            raise SpoolmanError(
                f"Spoolman {method} {path} didn't answer with JSON; is {self.shown_url} Spoolman's address?"
            ) from exc

    def exchange(
        self, method: str, parts: urllib.parse.SplitResult, data: bytes | None, headers: dict[str, str]
    ) -> tuple[int, bytes]:
        """Send one request; the status and body of the answer."""
        # HTTPSConnection checks the certificate against the system's CAs. The port is always given:
        # without one http.client takes the end of an IPv6 address for it.
        https = parts.scheme == "https"
        connection = (http.client.HTTPSConnection if https else http.client.HTTPConnection)(
            parts.hostname, parts.port or (443 if https else 80), timeout=self.timeout
        )
        try:
            connection.putrequest(method, urllib.parse.urlunsplit(("", "", parts.path, parts.query, "")))
            for name, value in headers.items():
                connection.putheader(name, value)
            if data is not None:
                connection.putheader("Content-Length", str(len(data)))
            try:
                connection.connect()  # nothing is sent before; request() wouldn't tell which one failed
            except OSError as exc:
                raise self.unreachable(exc, refused=True) from exc
            connection.endheaders(data)
            response = connection.getresponse()
            if not 200 <= response.status < 300:  # the status says it all, also when the rest breaks off
                return response.status, b""
            payload = response.read(MAX_ANSWER_BYTES + 1)
            # Unlike read(), read(n) doesn't complain when the answer ends early.
            if response.length and len(payload) <= MAX_ANSWER_BYTES:
                raise http.client.IncompleteRead(b"", response.length)
            return response.status, payload
        finally:
            connection.close()

    def unreachable(self, exc: OSError, refused: bool = False) -> SpoolmanError:
        return SpoolmanError(f"Cannot reach Spoolman at {self.shown_url}: {exc}", refused=refused)

    def unexpected(self, method: str, path: str) -> SpoolmanError:
        return SpoolmanError(f"Spoolman {method} {path}: unexpected answer; is {self.shown_url} Spoolman's address?")

    def spools(self) -> list[dict]:
        """Every spool that isn't archived, with its filament."""
        path = "/api/v1/spool?allow_archived=false"
        spools = self.request("GET", path)
        if not isinstance(spools, list) or not all(looks_like_spool(s) for s in spools):
            raise self.unexpected("GET", path)
        return [s for s in spools if not s.get("archived")]

    def fields(self) -> dict[str, dict]:
        path = "/api/v1/field/filament"
        fields = self.request("GET", path)
        if not isinstance(fields, list) or not all(
            isinstance(f, dict) and isinstance(f.get("key"), str) for f in fields
        ):
            raise self.unexpected("GET", path)
        return {f["key"]: f for f in fields}

    def add_missing_fields(self, existing: dict[str, dict]) -> list[str]:
        """Create the extra fields the plugin uses that Spoolman doesn't have yet."""
        added, order = [], 100 + len(existing)
        wanted = [
            (
                EXTRA_PREFIX + key,
                {
                    "name": f"Orca: {label}",
                    "field_type": kind,
                    **({"unit": unit} if unit and kind in ("integer", "float") else {}),
                    **({"choices": CHOICES[key], "multi_choice": False} if kind == "choice" else {}),
                },
            )
            for key, (label, kind, unit) in SYNCED.items()
        ]
        wanted.append(
            (
                SHARE_FIELD,
                {"name": "Orca: Profile (filaments with the same value share settings)", "field_type": "text"},
            )
        )
        for key, definition in wanted:
            if key not in existing:
                self.request("POST", f"/api/v1/field/filament/{key}", {**definition, "order": order})
                added.append(key)
                order += 1
        return added

    def use(self, spool_id: int, grams: float) -> None:
        """Book filament used to a spool."""
        self.request("PUT", f"/api/v1/spool/{int(spool_id)}/use", {"use_weight": round(float(grams), 2)})

    def merges_extra(self) -> bool:
        """Whether this Spoolman is known to be 0.26 or newer."""
        if self.version is None:
            try:
                info = self.request("GET", "/api/v1/info")
            except SpoolmanError:
                info = None
            text = info.get("version") if isinstance(info, dict) else None
            numbers = re.match(r"(\d{1,4})\.(\d{1,4})\.", text) if isinstance(text, str) else None
            self.version = (int(numbers[1]), int(numbers[2])) if numbers else (0, 0)
        return self.version >= (0, 26)

    def set_filament_extra(self, filament_id: int, extra: dict[str, str | None]) -> None:
        """Set extra fields of a filament; None clears one. The others are kept.

        Spoolman 0.26 and newer merges them: a field left out stays, null clears one. Older releases replace
        the whole `extra` and refuse null, so the patch carries every field: the current ones with these
        changes applied. The answer tells whether a field was cleared, also when the version couldn't be read.
        """
        path = f"/api/v1/filament/{int(filament_id)}"
        if self.merges_extra():
            self.request("PATCH", path, {"extra": extra})
            return
        filament = self.request("GET", path)
        if not isinstance(filament, dict) or not isinstance(filament.get("extra"), dict):
            raise self.unexpected("GET", path)  # patching now would drop the fields it didn't give
        current = dict(filament["extra"])
        for key, value in extra.items():
            if value is None:
                current.pop(key, None)
            else:
                current[key] = value
        answer = self.request("PATCH", path, {"extra": current})
        after = answer.get("extra") if isinstance(answer, dict) else None
        left = [key for key, value in extra.items() if value is None and key in (after or {})]
        if left:
            self.request("PATCH", path, {"extra": dict.fromkeys(left)})
