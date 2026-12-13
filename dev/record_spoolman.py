"""Record the real-path fixtures: run tests/real_spoolman.py's scenario against a real Spoolman.

Starts Spoolman in Docker (a fresh, empty instance on 127.0.0.1), seeds made-up spools, and runs
the scenario through a recording proxy into tests/fixtures/spoolman-<version>.json. Run it again
after a change that alters what the plugin asks Spoolman (scripts/guard fails on the replay then),
and for every Spoolman release the plugin supports: the oldest (0.23.1) and the latest.

Usage: python3 dev/record_spoolman.py [image tag ...]   (default: 0.23.1 latest)
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from tests.real_spoolman import FIXTURES, SEED, scenario  # noqa: E402

IMAGE = "ghcr.io/donkie/spoolman"


def call(base: str, method: str, path: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method)
    request.add_header("Accept", "application/json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            status, payload = response.status, response.read()
    except urllib.error.HTTPError as exc:
        status, payload = exc.code, exc.read()
    return status, json.loads(payload) if payload else None


def start(tag: str) -> tuple[str, str]:
    container = subprocess.check_output(
        ["docker", "run", "-d", "--rm", "-p", "127.0.0.1::8000", f"{IMAGE}:{tag}"], text=True
    ).strip()
    port = subprocess.check_output(["docker", "port", container, "8000"], text=True).split(":")[-1].strip()
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            if call(base, "GET", "/api/v1/health")[0] == 200:
                return container, base
        except OSError:
            pass
        time.sleep(0.5)
    subprocess.run(["docker", "stop", container], check=False)
    raise SystemExit(f"Spoolman {tag} did not start")


def seed(base: str) -> None:
    vendors = {name: call(base, "POST", "/api/v1/vendor", {"name": name})[1]["id"] for name in SEED["vendors"]}
    field = dict(SEED["foreign_field"])
    call(base, "POST", f"/api/v1/field/filament/{field.pop('key')}", field)
    filaments = []
    for f in SEED["filaments"]:
        body = {k: v for k, v in f.items() if k != "vendor"}
        filaments.append(call(base, "POST", "/api/v1/filament", {**body, "vendor_id": vendors[f["vendor"]]})[1]["id"])
    for index, remaining, archived in SEED["spools"]:
        spool = {"filament_id": filaments[index], "remaining_weight": remaining}
        sid = call(base, "POST", "/api/v1/spool", spool)[1]["id"]
        if archived:
            call(base, "PATCH", f"/api/v1/spool/{sid}", {"archived": True})


def record(base: str) -> list[dict]:
    exchanges: list[dict] = []

    class Proxy(BaseHTTPRequestHandler):
        def forward(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length)) if length else None
            status, response = call(base, self.command, self.path, body)
            exchanges.append(
                {"method": self.command, "path": self.path, "body": body, "status": status, "response": response}
            )
            payload = json.dumps(response).encode() if response is not None else b""
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = forward  # noqa: N815 (BaseHTTPRequestHandler names)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            outcome = scenario(f"http://127.0.0.1:{server.server_address[1]}", Path(tmp))
    finally:
        server.shutdown()
        server.server_close()
    return exchanges, outcome


def main() -> int:
    FIXTURES.mkdir(exist_ok=True)
    for tag in sys.argv[1:] or ["0.23.1", "latest"]:
        container, base = start(tag)
        try:
            version = call(base, "GET", "/api/v1/info")[1]["version"]
            seed(base)
            exchanges, outcome = record(base)
            # What the real Spoolman holds afterwards: the edit merged into `extra`, the use booked.
            after = {
                "filament": call(base, "GET", "/api/v1/filament/1")[1]["extra"],
                "remaining": {s["id"]: s["remaining_weight"] for s in call(base, "GET", "/api/v1/spool")[1]},
            }
        finally:
            subprocess.run(["docker", "stop", container], check=False, capture_output=True)
        path = FIXTURES / f"spoolman-{version}.json"
        head = {"spoolman": version, "image": f"{IMAGE}:{tag}", "outcome": outcome, "after": after}
        lines = [json.dumps(head, ensure_ascii=False)[:-1] + ', "exchanges": [']
        lines += [json.dumps(e, ensure_ascii=False) + "," for e in exchanges]
        lines[-1] = lines[-1][:-1]
        path.write_text("\n".join([*lines, "]}"]) + "\n")  # one exchange per line: readable diffs
        print(f"{path.relative_to(ROOT)}: {len(exchanges)} exchanges, outcome {json.dumps(outcome)[:200]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
