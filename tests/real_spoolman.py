"""The real path against recorded Spoolman: the plugin's own HTTP client, sync, push and booking.

`scenario()` is what a user does: the first sync (the plugin creates its extra fields), a setting
edited in OrcaSlicer goes back to Spoolman, the next sync, that setting cleared again, and a print booked from the slicer's
estimate. `dev/record_spoolman.py` runs it against a real Spoolman in Docker, through a proxy that
records every request and response into `tests/fixtures/spoolman-<version>.json`;
`tests/test_real_spoolman.py` replays those recordings over HTTP and checks the plugin makes exactly
the recorded requests and gets the same result. Nothing here mocks the plugin's own code.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from spoolman_for_orcaslicer.gcode import book_estimate
from spoolman_for_orcaslicer.spoolman import Spoolman
from spoolman_for_orcaslicer.sync import Syncer

from .helpers import catalog

FIXTURES = Path(__file__).resolve().parent / "fixtures"

# Seeded into the real Spoolman before recording (not part of the recording). Made-up spools.
SEED = {
    "vendors": ["SUNLU", "Generic"],
    "foreign_field": {"key": "other_tool", "name": "Other tool", "field_type": "text"},
    "filaments": [
        {
            "name": "PLA Matte White",
            "vendor": "SUNLU",
            "material": "PLA",
            "density": 1.24,
            "diameter": 1.75,
            "weight": 1000,
            "price": 20,
            "color_hex": "F4F4F4",
            "extra": {"other_tool": '"keep me"'},
        },
        {
            "name": "PETG Black",
            "vendor": "Generic",
            "material": "PETG",
            "density": 1.27,
            "diameter": 1.75,
            "weight": 1000,
            "price": 18,
            "color_hex": "000000",
        },
    ],
    # (filament index, remaining grams, archived)
    "spools": [(0, 812.4, False), (1, 640.0, False), (0, 1000.0, True)],
}

# The statistics block OrcaSlicer writes at the end of an exported G-code, for a two-colour print.
FOOTER = [
    "; filament used [mm] = 1520.11, 310.40\n",
    "; filament used [cm3] = 3.66, 0.75\n",
    "; filament used [g] = 4.53, 0.95\n",
    "; filament cost = 0.09, 0.02\n",
    "; total filament used [g] = 5.48\n",
]
EDIT = {"filament_flow_ratio": ["0.95"], "nozzle_temperature": ["225"], "filament_z_hop": ["0.4"]}
CLEAR = {"filament_z_hop": ["nil"]}


def scenario(url: str, root: Path) -> dict:
    """Run what a user does against the Spoolman at `url`; returns what the plugin reported."""
    folder, state = root / "filament" / "base", root / "plugin_data" / "state.json"

    def syncer() -> Syncer:
        return Syncer(Spoolman(url), catalog(), folder.parent, state, per_spool=True)

    first = syncer().sync()
    spools = Spoolman(url).spools()
    white = next(s for s in spools if s["filament"]["name"] == "PLA Matte White")
    black = next(s for s in spools if s["filament"]["name"] == "PETG Black")
    name = json.loads(state.read_text(encoding="utf-8"))[f"spool:{white['id']}"]["name"]
    preset = folder / f"{name}.json"

    def orca_saves(edits: dict) -> None:
        """What OrcaSlicer writes when the user saves the preset."""
        saved = json.loads(preset.read_text(encoding="utf-8"))
        preset.write_text(json.dumps({**saved, **edits}), encoding="utf-8")

    orca_saves(EDIT)
    pushed = syncer().push_saved(name)
    second = syncer().sync()
    orca_saves(CLEAR)
    cleared = syncer().push_saved(name)
    third = syncer().sync()
    booked = book_estimate(
        ["G1 X1\n", *FOOTER],
        Spoolman(url),
        [f"SPOOLMAN_S{white['id']}", f"SPOOLMAN_{black['filament']['id']}"],
        [],
        root / "plugin_data" / "booked.json",
        now=1000.0,
    )
    return {
        "created": sorted(first.created),
        "fields_added": first.fields_added,
        "errors": first.errors + pushed.errors + second.errors + cleared.errors + third.errors,
        "pushed": pushed.pushed,
        "second": {"created": second.created, "updated": second.updated, "pushed": second.pushed},
        "cleared": cleared.pushed,
        "third": {"created": third.created, "updated": third.updated, "pushed": third.pushed},
        "booked": [[tool, spool == white["id"], grams] for tool, spool, grams in booked],
        "preset": {
            k: json.loads(preset.read_text(encoding="utf-8")).get(k)
            for k in ("filament_flow_ratio", "nozzle_temperature", "filament_z_hop")
        },
    }


class Replay:
    """An HTTP server answering with a recording, in order; it records any request that differs."""

    def __init__(self, exchanges: list[dict]):
        self.exchanges, self.position, self.mismatches = exchanges, 0, []
        replay = self

        class Handler(BaseHTTPRequestHandler):
            def handle_one(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                expected = replay.exchanges[replay.position] if replay.position < len(replay.exchanges) else None
                got = {"method": self.command, "path": self.path, "body": body}
                if expected is None or {k: expected[k] for k in got} != got:
                    replay.mismatches.append({"expected": expected, "got": got})
                    self.send_response(599)
                    self.end_headers()
                    return
                replay.position += 1
                payload = json.dumps(expected["response"]).encode() if expected["response"] is not None else b""
                self.send_response(expected["status"])
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = handle_one  # noqa: N815 (BaseHTTPRequestHandler names)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
