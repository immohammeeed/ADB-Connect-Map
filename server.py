#!/usr/bin/env python3
"""
server.py - serves the phone dashboard on your own computer.

    python3 server.py              # then open http://127.0.0.1:8000
    python3 server.py -s SERIAL    # pick a phone if several are connected
    python3 server.py --port 9000

It listens on 127.0.0.1 only, so nobody else on the Wi-Fi can reach it.
It uses phone_stats.py (same folder) to read the phone, and it is read-only.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import phone_stats

def resource_path(name):
    """Folder of bundled files: next to this script, or inside the packaged executable."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / name


DASHBOARD_DIR = resource_path("dashboard")
CACHE_SECONDS = 1.0   # reading the phone takes a moment, so reuse the result for a second

_cache = {"time": 0.0, "data": None, "error": None}
_lock = threading.Lock()


def get_stats(serial):
    """Return (data, error). Talks to the phone at most once per CACHE_SECONDS."""
    with _lock:
        if time.time() - _cache["time"] > CACHE_SECONDS:
            try:
                _cache["data"] = phone_stats.read_phone(serial)
                _cache["error"] = None
            except Exception as error:   # phone unplugged, adb missing, odd output...
                _cache["data"] = None
                _cache["error"] = str(error)
            _cache["time"] = time.time()
        return _cache["data"], _cache["error"]


# ---------- screen mirror (starts scrcpy when the dashboard's button is pressed) ----------
_mirror = {"process": None, "log": None}


def start_mirror(serial):
    """Start scrcpy for the phone. Returns (ok, message)."""
    exe = shutil.which("scrcpy")
    if not exe:
        return False, "scrcpy is not installed or not on your PATH. Install it to use screen mirroring."
    process = _mirror["process"]
    if process is not None and process.poll() is None:
        return True, "The screen mirror is already open."

    command = [exe, "--no-audio"] + (["-s", serial] if serial else [])
    env = dict(os.environ)
    adb_path = shutil.which("adb")
    if adb_path:
        env["ADB"] = adb_path          # use the same adb as the dashboard so versions never clash
    log = tempfile.TemporaryFile()     # errors go to a file, so a full pipe can never block scrcpy
    try:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=log, env=env,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as error:
        return False, f"Could not start scrcpy: {error}"
    _mirror["process"], _mirror["log"] = process, log

    try:
        process.wait(timeout=2)        # still running after 2 seconds = it started fine
    except subprocess.TimeoutExpired:
        return True, "Screen mirror opened in its own window."
    log.seek(0)
    details = log.read().decode("utf-8", "replace").strip()[-300:]
    return False, "scrcpy stopped right away: " + (details or "no details")


class Handler(SimpleHTTPRequestHandler):
    serial = None   # set in main()

    def do_GET(self):
        if self.path.split("?")[0] == "/api/stats":
            data, error = get_stats(self.serial)
            body = json.dumps(data if data else {"error": error}).encode("utf-8")
            self.send_response(200 if data else 503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()   # everything else: files from the dashboard/ folder

    def do_POST(self):
        # Only the dashboard page itself may press the mirror button. Requiring our own header
        # (a web page from another site cannot send it) and a local Host name keeps other
        # websites from starting programs on your computer.
        host = self.headers.get("Host", "").rsplit(":", 1)[0]
        allowed = host in ("127.0.0.1", "localhost") and self.headers.get("X-Requested-With") == "dashboard"
        if self.path != "/api/mirror" or not allowed:
            self.send_response(403 if self.path == "/api/mirror" else 404)
            self.end_headers()
            return
        ok, message = start_mirror(self.serial)
        body = json.dumps({"ok": ok, "message": message}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass   # keep the terminal quiet


def make_server(serial=None, port=8000):
    """Create the dashboard server (does not start it)."""
    Handler.serial = serial
    handler = partial(Handler, directory=str(DASHBOARD_DIR))
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def bind_server(serial=None, port=8000):
    """Create the dashboard server on the first free port from `port` up. Returns (server, port)."""
    Handler.serial = serial
    handler = partial(Handler, directory=str(DASHBOARD_DIR))
    for candidate in range(port, port + 10):
        try:
            return ThreadingHTTPServer(("127.0.0.1", candidate), handler), candidate
        except OSError:
            continue
    return None, None


def run(serial=None, port=8000, open_browser=False):
    """Start the dashboard and keep serving until Ctrl+C. Used by server.py and adb_connect_map.py.
    If the port is busy (for example an old server is still running) the next free port is used."""
    server, chosen = bind_server(serial, port)
    if server is None:
        print(f"Could not find a free port between {port} and {port + 9}.")
        return
    url = f"http://127.0.0.1:{chosen}"
    print(f"Dashboard running at {url}  (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description="Phone dashboard server")
    parser.add_argument("-s", "--serial", help="device serial from `adb devices`")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    run(args.serial, args.port)


if __name__ == "__main__":
    main()
