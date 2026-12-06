#!/usr/bin/env python3
"""
app.py - one-step launcher for the Phone Dashboard.

Starts the dashboard and shows it in an app-style window (Edge or Chrome without tabs or an
address bar). Closing that window quits the program. If no suitable browser is found, the
dashboard opens as a normal browser tab instead. This is the file packaged by build.sh.

    python3 app.py                # or ./phone-dashboard (phone-dashboard.exe on Windows)
    python3 app.py -s SERIAL      # pick a phone if several are connected
    python3 app.py --tab          # use a normal browser tab instead of the app window
    python3 app.py --no-browser   # start the server only
    python3 app.py --self-test    # check that the bundled files and tools are found
"""
import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import phone_stats
import server

WINDOW_SIZE = "1200,820"


def find_app_browser():
    """A Chromium-based browser that can show a page as an app window, or None."""
    if sys.platform == "win32":
        roots = [os.environ.get(v) for v in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
        relatives = [("Microsoft", "Edge", "Application", "msedge.exe"),    # Edge first: it ships with Windows
                     ("Google", "Chrome", "Application", "chrome.exe")]
        for relative in relatives:
            for root in roots:
                if root and Path(root, *relative).exists():
                    return str(Path(root, *relative))
        return None
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                 "microsoft-edge", "brave-browser"):
        path = shutil.which(name)
        if path:
            return path
    return None


def profile_dir():
    """Own browser profile for the app window: keeps it separate from your normal browser
    (so closing the window really ends it) and remembers settings such as the seed color."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "PhoneDashboard" / "browser-profile"


def open_app_window(browser, url):
    """Start the browser in app mode. Returns the process, or None if it could not start."""
    folder = profile_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        return subprocess.Popen([browser, f"--app={url}", f"--user-data-dir={folder}",
                                 f"--window-size={WINDOW_SIZE}", "--no-first-run",
                                 "--no-default-browser-check"])
    except OSError:
        return None


def main():
    parser = argparse.ArgumentParser(description="Phone Dashboard")
    parser.add_argument("-s", "--serial", help="device serial from `adb devices`")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--tab", action="store_true", help="use a normal browser tab, not an app window")
    parser.add_argument("--no-browser", action="store_true", help="start the server only")
    parser.add_argument("--self-test", action="store_true", help="check bundled files and tools, then exit")
    args = parser.parse_args()

    if args.self_test:
        dashboard_ok = (server.DASHBOARD_DIR / "index.html").exists()
        print(f"dashboard files: {'OK' if dashboard_ok else 'MISSING'}")
        print(f"device names:    {len(phone_stats.load_name_table())} entries")
        print(f"adb:             {shutil.which('adb') or 'NOT FOUND (install Android platform tools)'}")
        print(f"scrcpy:          {shutil.which('scrcpy') or 'not found (optional, only for screen mirroring)'}")
        print(f"app window:      {find_app_browser() or 'no Edge/Chrome found (a normal browser tab will be used)'}")
        return

    if shutil.which("adb") is None:
        print("Note: adb was not found. The dashboard will open, but it needs adb to read your phone.")

    httpd, port = server.bind_server(args.serial, args.port)
    if httpd is None:
        print(f"Could not find a free port between {args.port} and {args.port + 9}.")
        return
    url = f"http://127.0.0.1:{port}"
    print(f"Dashboard running at {url}")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    window, started = None, time.time()
    if not args.no_browser:
        browser = None if args.tab else find_app_browser()
        window = open_app_window(browser, url) if browser else None
        if window is None:
            webbrowser.open(url)

    try:
        if window is not None:
            window.wait()                      # returns when the app window is closed
            if time.time() - started >= 3:
                print("Window closed. Stopping.")
                return
            print("The browser handed the window to a program that was already running.")
        print("Press Ctrl+C to stop.")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    main()
