#!/usr/bin/env python3
"""Phone-as-clicker: open the printed URL on your phone, tap to advance slides.

No dependencies beyond Python 3. Works on Windows and Linux (X11 via xdotool,
Wayland via wtype or ydotool).
"""

import argparse
import json
import secrets
import shutil
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import qr

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<title>Clicker</title>
<style>
  html, body { margin: 0; height: 100%; overflow: hidden; }
  body {
    font-family: system-ui, sans-serif; background: #111; color: #eee;
    display: flex; flex-direction: column; user-select: none;
    -webkit-user-select: none; -webkit-tap-highlight-color: transparent;
    touch-action: manipulation;
  }
  #next {
    flex: 1; display: flex; flex-direction: column; align-items: center;
    justify-content: center; font-size: 2.5rem; transition: background .15s;
  }
  #next small { font-size: 1rem; opacity: .5; margin-top: 1rem; }
  #prev {
    height: 18vh; display: flex; align-items: center; justify-content: center;
    background: #222; border-top: 1px solid #333; font-size: 1.4rem; transition: background .15s;
  }
  .flash-ok { background: #1f6f3a !important; }
  .flash-err { background: #8a1f1f !important; }
</style>
</head>
<body>
  <div id="next">Next &#9654;<small id="status">Tap anywhere</small></div>
  <div id="prev">&#9664; Back</div>
<script>
  const key = new URLSearchParams(location.search).get("k") || "";
  const status = document.getElementById("status");
  let count = 0;

  function flash(el, cls) {
    el.classList.add(cls);
    setTimeout(() => el.classList.remove(cls), 150);
  }

  async function send(action, el) {
    try {
      const r = await fetch("/" + action + "?k=" + encodeURIComponent(key), { method: "POST" });
      if (!r.ok) throw new Error({ 403: "Wrong key - rescan the URL", 503: "No laptop connected" }[r.status] || "Error " + r.status);
      count += action === "next" ? 1 : -1;
      status.textContent = "Sent: " + action + " (" + count + ")";
      flash(el, "flash-ok");
    } catch (e) {
      status.textContent = "Failed: " + e.message;
      flash(el, "flash-err");
    }
  }

  const next = document.getElementById("next");
  const prev = document.getElementById("prev");
  next.addEventListener("click", () => send("next", next));
  prev.addEventListener("click", () => send("prev", prev));

  // Keep the phone screen awake while presenting (where supported).
  async function wake() {
    try { if (navigator.wakeLock) await navigator.wakeLock.request("screen"); } catch (e) {}
  }
  wake();
  document.addEventListener("visibilitychange", () => { if (!document.hidden) wake(); });
</script>
</body>
</html>
"""


# ---------------------------------------------------------------- key sending

def make_key_sender():
    """Return a function send(direction) where direction is 'next' or 'prev'."""
    if sys.platform.startswith("win"):
        import ctypes

        user32 = ctypes.windll.user32
        VK = {"next": 0x27, "prev": 0x25}  # VK_RIGHT, VK_LEFT
        KEYEVENTF_EXTENDEDKEY = 0x0001
        KEYEVENTF_KEYUP = 0x0002

        def send(direction):
            vk = VK[direction]
            user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY, 0)
            user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)

        return send, "Windows (keybd_event)"

    if sys.platform == "darwin":
        codes = {"next": 124, "prev": 123}  # right / left arrow

        def send(direction):
            subprocess.run(
                ["osascript", "-e", f'tell application "System Events" to key code {codes[direction]}'],
                check=False,
            )

        return send, "macOS (osascript)"

    # Linux / BSD
    import os

    wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland" or os.environ.get("WAYLAND_DISPLAY")
    candidates = []
    if wayland:
        candidates += ["wtype", "ydotool"]
    candidates += ["xdotool"]
    if not wayland:
        candidates += ["wtype", "ydotool"]

    for tool in candidates:
        if not shutil.which(tool):
            continue
        if tool == "xdotool":
            keys = {"next": "Right", "prev": "Left"}
            cmd = lambda d: ["xdotool", "key", keys[d]]
        elif tool == "wtype":
            keys = {"next": "Right", "prev": "Left"}
            cmd = lambda d: ["wtype", "-k", keys[d]]
        else:  # ydotool: Linux input keycodes 106 = Right, 105 = Left
            keys = {"next": "106", "prev": "105"}
            cmd = lambda d: ["ydotool", "key", f"{keys[d]}:1", f"{keys[d]}:0"]

        def send(direction, cmd=cmd):
            subprocess.run(cmd(direction), check=False)

        return send, f"Linux ({tool})"

    sys.exit(
        "No key-sending tool found. Install one of:\n"
        "  X11:     sudo apt install xdotool   (or your distro's equivalent)\n"
        "  Wayland: wtype  or  ydotool"
    )


# ---------------------------------------------------------------- web server

def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packets are actually sent
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def make_handler(send_key, token):
    class Handler(BaseHTTPRequestHandler):
        def _authorized(self, query):
            return not token or parse_qs(query).get("k", [""])[0] == token

        def _reply(self, code, body, ctype="application/json"):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlparse(self.path)
            if url.path != "/":
                return self._reply(404, '{"error":"not found"}')
            if not self._authorized(url.query):
                return self._reply(403, "<h1>Wrong or missing key</h1>", "text/html")
            self._reply(200, PAGE, "text/html; charset=utf-8")

        def do_POST(self):
            url = urlparse(self.path)
            action = url.path.strip("/")
            if action not in ("next", "prev"):
                return self._reply(404, '{"error":"not found"}')
            if not self._authorized(url.query):
                return self._reply(403, '{"error":"forbidden"}')
            if send_key(action) is False:
                return self._reply(503, '{"error":"no device connected"}')
            print(f"  {self.client_address[0]} -> {action}")
            self._reply(200, json.dumps({"ok": True, "action": action}))

        def log_message(self, *args):
            pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Use your phone as a presentation clicker.")
    parser.add_argument("--port", type=int, default=8000, help="port to listen on (default 8000)")
    parser.add_argument("--no-key", action="store_true", help="don't require the secret key in the URL")
    args = parser.parse_args()

    send_key, backend = make_key_sender()
    token = "" if args.no_key else secrets.token_urlsafe(6)

    server = ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(send_key, token))
    url = f"http://{local_ip()}:{args.port}/" + (f"?k={token}" if token else "")

    if sys.platform.startswith("win"):
        import os
        os.system("")  # enables ANSI colors in the Windows console
        sys.stdout.reconfigure(encoding="utf-8")

    print(f"Key backend: {backend}")
    print("\nScan this with your phone (same Wi-Fi network):\n")
    print(qr.to_terminal(url))
    print(f"\nOr open: {url}\n")
    print("Then click into your presentation window so it has focus.")
    print("Press Ctrl+C to stop.\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
