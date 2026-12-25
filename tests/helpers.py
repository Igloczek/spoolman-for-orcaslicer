"""Shared fixtures: a system profile catalog, Spoolman data and a fake Spoolman server."""

import copy
import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from spoolman_for_orcaslicer.catalog import Catalog, SystemFilament
from spoolman_for_orcaslicer.config import SYNCED
from spoolman_for_orcaslicer.spoolman import Spoolman, SpoolmanError
from spoolman_for_orcaslicer.sync import Syncer


def system(name, vendor, material, compatible=True, **config):
    base = {
        "filament_type": f'"{material}"',
        "filament_vendor": f'"{vendor}"',
        "nozzle_temperature": "220",
        "filament_flow_ratio": "0.98",
        "filament_max_volumetric_speed": "12",
        "filament_start_gcode": '"; Filament gcode\\n"',
        "compatible_printers": "",
        "filament_retraction_length": "nil",
        # A system profile names every retraction override, "nil" when it sets none.
        **{
            k: "nil"
            for k in SYNCED
            if k.startswith(("filament_retract", "filament_deretract", "filament_wipe", "filament_z_hop"))
        },
        "inherits": "",
        "filament_settings_id": f'"{name}"',
    }
    base.update(config)
    return SystemFilament(name, vendor, material, compatible), base


CATALOG_ENTRIES = [
    system("Generic PLA @System", "Generic", "PLA"),
    system("Generic PLA @Elegoo Centauri", "Generic", "PLA", filament_max_volumetric_speed="21"),
    system("Generic PLA Matte @System", "Generic", "PLA"),
    system("Generic PETG @System", "Generic", "PETG", nozzle_temperature="245"),
    system("Generic TPU @System", "Generic", "TPU", filament_max_volumetric_speed="3.2"),
    system("SUNLU PLA Matte @System", "SUNLU", "PLA"),
    system("SUNLU PLA+ @System", "SUNLU", "PLA"),
    system("eSUN PLA+ @System", "eSUN", "PLA"),
    system("Elegoo PLA PRO @System", "Elegoo", "PLA"),
    system("Elegoo PLA PRO @Elegoo Giga", "Elegoo", "PLA", compatible=False),
]


def catalog():
    configs = {f.name: c for f, c in CATALOG_ENTRIES}
    return Catalog([f for f, _ in CATALOG_ENTRIES], lambda name: dict(configs[name]))


def filament(fid, vendor, name, material, **extra):
    return {
        "id": fid,
        "registered": "2026-01-01T10:00:00Z",
        "name": name,
        "material": material,
        "vendor": {"name": vendor},
        "color_hex": "FFFFFF",
        "density": 1.24,
        "diameter": 1.75,
        "price": 20.0,
        "weight": 1000.0,
        "settings_extruder_temp": 215,
        "settings_bed_temp": 60,
        "extra": {f"orca_{k}": v for k, v in extra.items()},
    }


def spool(sid, fid, remaining=500.0, last_used=None, archived=False):
    return {
        "id": sid,
        "filament": {"id": fid},
        "remaining_weight": remaining,
        "last_used": last_used,
        "archived": archived,
    }


class FakeSpoolman(Spoolman):
    """In-memory Spoolman speaking the same API subset."""

    merges = False  # True: `extra` is merged on PATCH and null clears a field, like Spoolman 0.26 and newer

    def __init__(self, filaments, fields=None):
        super().__init__("http://spoolman.test")
        self.data = [{"id": i + 1, "archived": False, "filament": f} for i, f in enumerate(filaments)]
        self.field_defs = {k: {"key": k, "field_type": "float"} for k in (fields or [])}
        self.patches = []

    def request(self, method, path, body=None):
        if method == "GET" and path.startswith("/api/v1/spool"):
            return copy.deepcopy([s for s in self.data if not s["archived"]])
        if method == "GET" and path == "/api/v1/info":
            return {"version": "0.26.0" if self.merges else "0.25.1"}
        if method == "GET" and path == "/api/v1/field/filament":
            return list(copy.deepcopy(self.field_defs).values())
        if method == "POST" and path.startswith("/api/v1/field/filament/"):
            key = path.rsplit("/", 1)[1]
            self.field_defs[key] = {"key": key, **body}
            return self.field_defs[key]
        if method == "GET" and path.startswith("/api/v1/filament/"):
            fid = int(path.rsplit("/", 1)[1])
            return copy.deepcopy(next(s["filament"] for s in self.data if s["filament"]["id"] == fid))
        if method == "PATCH" and path.startswith("/api/v1/filament/"):
            # Like Spoolman 0.23 to 0.25: `extra` replaces the filament's extra fields as a whole.
            fid = int(path.rsplit("/", 1)[1])
            self.patches.append((fid, body["extra"]))
            if not self.merges and None in body["extra"].values():
                raise SpoolmanError(f"Spoolman PATCH {path}: HTTP 422", refused=True)
            for spool in self.data:
                if spool["filament"]["id"] == fid:
                    extra = {**(spool["filament"]["extra"] if self.merges else {}), **body["extra"]}
                    spool["filament"]["extra"] = {k: v for k, v in extra.items() if v is not None}
            return self.request("GET", path)
        if method == "PUT" and path.endswith("/use"):
            sid = int(path.split("/")[-2])
            self.uses = [*getattr(self, "uses", []), (sid, body["use_weight"])]
            return {}
        raise AssertionError(f"unexpected {method} {path}")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.profiles = root / "user" / "u1" / "filament"
        # OrcaSlicer keeps user presets without a parent (all of the plugin's) in base/.
        self.files = self.profiles / "base"
        self.state = root / "plugin_data" / "state.json"
        self.spoolman = FakeSpoolman(
            [
                filament(1, "SUNLU", "SUNLU pla matte white", "PLA", filament_flow_ratio='"1.0136"'),
                filament(2, "Geeetech", "Geeetech PLA Marble", "PLA"),
                filament(3, "Keleidi", "Keleidi TPU 95A white", "Flexible (TPU)"),
            ]
        )

    def tearDown(self):
        self.tmp.cleanup()

    def syncer(self):
        return Syncer(self.spoolman, catalog(), self.profiles, self.state, per_spool=False)

    def profile(self, name):
        return json.loads((self.files / f"{name}.json").read_text(encoding="utf-8"))


GCODE = """; HEADER_BLOCK_START
;TYPE:Custom
; filament start gcode
G1 X0 Y0
;LAYER_CHANGE
G1 Z0.2
T1
G1 X1
T0
; EXECUTABLE_BLOCK_END
; CONFIG_BLOCK_START
; filament_ids = SPOOLMAN_3;GFL99
; CONFIG_BLOCK_END
"""


@contextmanager
def unreadable(name, reads_before=0):
    """Files of this name can't be read, as when another program locks them, after `reads_before` reads."""
    reads = []

    def locked(read):
        def wrapper(path, *args, **options):
            if path.name == name:
                reads.append(path)
                if len(reads) > reads_before:
                    raise PermissionError(f"locked: {name}")
            return read(path, *args, **options)

        return wrapper

    # Bytes stand for text: read_text may call either.
    text = lambda path, encoding=None, errors="strict", newline=None: path.read_bytes().decode(encoding, errors)  # noqa: E731
    with mock.patch.object(Path, "read_bytes", locked(Path.read_bytes)), mock.patch.object(Path, "read_text", text):
        yield
