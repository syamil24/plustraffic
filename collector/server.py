"""Tiny local/VPS server: static site + on-demand /api/refresh."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
COLLECTOR = Path(__file__).resolve().parent
if str(COLLECTOR) not in sys.path:
    sys.path.insert(0, str(COLLECTOR))

from collect import LIVE_PATH, collect_snapshot, fallback_live, ROOT as PROJECT_ROOT  # noqa: E402
import shutil  # noqa: E402

HOST = os.environ.get("PLUS_HOST", "127.0.0.1")
PORT = int(os.environ.get("PLUS_PORT", "8080"))
COOLDOWN_SEC = 60

_lock = threading.Lock()
_refreshing = False
_last_refresh = 0.0


def load_dotenv() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/live":
            data = fallback_live()
            self._json(200, data)
            return
        if path == "/api/health":
            self._json(200, {"ok": True, "refreshing": _refreshing})
            return
        if path == "/data/corridor.json":
            self.path = "/data/corridor.json"
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        global _refreshing, _last_refresh
        path = urlparse(self.path).path
        if path != "/api/refresh":
            self._json(404, {"ok": False, "error": "Not found"})
            return
        now = time.time()
        with _lock:
            if _refreshing:
                self._json(409, {"ok": False, "error": "Refresh already running"})
                return
            wait = COOLDOWN_SEC - (now - _last_refresh)
            if _last_refresh and wait > 0:
                self._json(
                    429,
                    {
                        "ok": False,
                        "error": "Cooldown active",
                        "retryAfterSec": int(wait) + 1,
                    },
                )
                return
            _refreshing = True
        try:
            snapshot = collect_snapshot()
            with _lock:
                _last_refresh = time.time()
            self._json(200, {"ok": True, "snapshot": snapshot})
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"ok": False, "error": str(exc)})
        finally:
            with _lock:
                _refreshing = False


def main() -> None:
    load_dotenv()
    WEB.mkdir(parents=True, exist_ok=True)
    (WEB / "data").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PROJECT_ROOT / "corridor.json", WEB / "data" / "corridor.json")
    shutil.copyfile(PROJECT_ROOT / "calendar.json", WEB / "data" / "calendar.json")
    if not LIVE_PATH.exists():
        LIVE_PATH.write_text(json.dumps(fallback_live(), indent=2), encoding="utf-8")
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Serving http://{HOST}:{PORT}")
    print("Live TomTom refresh happens only on POST /api/refresh")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
