"""Run the production radar analysis behind a standalone loopback page."""
import argparse
import json
import mimetypes
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from auto_update.utils.util_thunder import fetch_thunder_alert

ASSETS = {
    "/nowcast.html",
    "/favicon.ico",
    "/assets/styles/style.css",
    "/assets/styles/radar-maps.css",
    "/assets/scripts/navigation.js",
    "/assets/scripts/weather-data.js",
    "/assets/scripts/nowcast.js",
    "/assets/data/radar-coast.svg",
    "/assets/data/vacation-shenzhen.json",
    "/assets/images/profile_photo.jpg",
}


class Analysis:
    def __init__(self):
        self.lock = threading.Lock()
        self.snapshot = {"status": "running"}
        self.running = False

    def log_error(self, action, error):
        print(f"{action} · {error}", file=sys.stderr, flush=True)

    def start(self):
        with self.lock:
            if self.running:
                return
            self.running = True
            self.snapshot = {"status": "running"}
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            snapshot = fetch_thunder_alert({"default_mode": "on"}, self)
        except Exception as error:
            self.log_error("本地分析失败", error)
            snapshot = {"status": "source_error"}
        print(f"外推完成 · {snapshot['status']}", flush=True)
        with self.lock:
            self.snapshot = snapshot
            self.running = False

    def response(self):
        with self.lock:
            return {"THUNDER_ALERT_CONFIG": self.snapshot, "LOCAL_NOWCAST": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true", help="Only print the local URL")
    args = parser.parse_args()
    analysis = Analysis()

    class Handler(BaseHTTPRequestHandler):
        def send_data(self, data, content_type, status=200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != host:
                self.send_error(403)
                return
            path = urlsplit(self.path).path
            if path == "/config.json":
                self.send_data(json.dumps(analysis.response(), ensure_ascii=False).encode(), "application/json")
            elif path in ASSETS:
                asset = ROOT / path.lstrip("/")
                if not asset.is_file():
                    self.send_error(404)
                    return
                self.send_data(asset.read_bytes(), mimetypes.guess_type(asset)[0] or "application/octet-stream")
            else:
                self.send_error(404)

        def do_POST(self):
            if self.headers.get("Host") != host or self.headers.get("Origin") != origin:
                self.send_error(403)
                return
            if self.path != "/run":
                self.send_error(404)
                return
            analysis.start()
            self.send_data(b"{}", "application/json", 202)

        def log_message(self, format, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        host = f"127.0.0.1:{server.server_port}"
        origin = f"http://{host}"
        url = f"{origin}/nowcast.html"
        print(f"本地雷达预警 · {url}\n按 Ctrl+C 结束。", flush=True)
        analysis.start()
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
