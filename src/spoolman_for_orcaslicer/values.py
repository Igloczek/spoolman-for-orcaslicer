"""Values between Spoolman extra fields and OrcaSlicer settings."""

from __future__ import annotations

import json
import re
import sys
from typing import Any

BOOLEANS = {
    **dict.fromkeys(("1", "1.0", "true", "yes", "on"), True),
    **dict.fromkeys(("0", "0.0", "false", "no", "off"), False),
}


def is_finite(value: Any) -> bool:
    """A number that fits a float: not NaN, not infinite, not an integer of 400 digits."""
    return isinstance(value, (int, float)) and abs(value) <= sys.float_info.max


def decode_extra(value: Any) -> Any:
    """Spoolman extra values are JSON, sometimes encoded more than once."""
    for _ in range(3):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            break
    return value


def canonical(value: Any) -> Any:
    """A profile value in one form, whatever its JSON shape (["250"], "250", 250, '"text"')."""
    if isinstance(value, list):
        if len(value) != 1:
            return [canonical(v) for v in value]
        value = value[0]
    if not isinstance(value, str):
        return value
    text, stripped = value, value.strip()
    if len(stripped) >= 2 and stripped[0] == stripped[-1] == '"':
        try:
            text = json.loads(stripped)
        except ValueError:
            text = stripped[1:-1]
    try:
        number = float(text.strip())
        return int(number) if number.is_integer() else number
    except (TypeError, ValueError):
        return text


def per_variant(value: Any, text: bool = False) -> list:
    """The values of a setting, one per extruder variant (nozzle type): a saved preset has them as a list,
    a system profile as "0.98,0.98", or '"a";"b"' for text."""
    if isinstance(value, str):
        stripped = value.strip()
        if re.fullmatch(r'"(?:[^"\\]|\\.)*"(?:;"(?:[^"\\]|\\.)*")+', stripped, re.DOTALL):
            value = re.findall(r'"(?:[^"\\]|\\.)*"', stripped, re.DOTALL)
        elif not text:
            value = value.split(",")
    return [canonical(v) for v in value] if isinstance(value, list) else [canonical(value)]


def same_setting(one: Any, other: Any, text: bool = False) -> bool:
    """Whether two values of a setting are the same for every extruder variant. OrcaSlicer takes a single
    value for all of them."""
    a, b = per_variant(one, text), per_variant(other, text)
    if len(a) == 1 and b:
        a *= len(b)
    elif len(b) == 1 and a:
        b *= len(a)
    return a == b


def encode_extra(field_def: dict, value: Any) -> str | None:
    """A profile value as a Spoolman extra field of that field's type; None when it doesn't fit. Spoolman
    holds one value, so a value for each extruder variant doesn't."""
    kind = field_def.get("field_type")
    values = per_variant(value, text=kind == "text")
    if len(values) != 1:
        return None
    value = values[0]
    if isinstance(value, str) and value.strip().endswith("%") and kind in ("integer", "float"):
        value = canonical(value.strip()[:-1])
    if value in (None, "", "nil"):
        return None
    try:
        if kind == "integer":
            value = int(float(value))
        elif kind == "float":
            value = float(value)
            if not is_finite(value):
                return None
        elif kind == "boolean":
            value = BOOLEANS.get(str(value).strip().lower())
            if value is None:
                return None
        elif kind == "choice":
            if str(value) not in (field_def.get("choices") or []):
                return None
            value = str(value)
        else:
            value = str(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return json.dumps(value)


def as_setting(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def first_value(serialized: str | None) -> str:
    """First element of an OrcaSlicer serialized option ('"PLA";"PETG"', 'PLA', '1.2,1.3')."""
    text = (serialized or "").strip()
    if text.startswith('"'):
        match = re.match(r'"((?:[^"\\]|\\.)*)"', text)
        if match:
            return match.group(1).replace('\\"', '"').replace("\\\\", "\\")
    return re.split(r"[;,]", text, maxsplit=1)[0].strip()
