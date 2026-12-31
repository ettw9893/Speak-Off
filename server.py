"""The small local web server that Izabela talks to. Needs only standard Python.

Izabela sends:   POST /list-voices          -> we answer with the voice list
                 POST /synthesize-speech    -> we answer with the audio (.wav)
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import engine

PORT = 3331
# Use 127.0.0.1, not "localhost": some programs try the IPv6 address first.
ADDRESS = f"http://127.0.0.1:{PORT}"


def make_handler(root, log):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):   # keep the console quiet
            pass

        def send(self, code, body, kind="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):   # browsers ask this before a POST
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.end_headers()

        def do_GET(self):     # the "open in browser" button and the connection test
            self.send(200, b"<h3>Speak-Off voice server is running.</h3>", "text/html")

        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size) or b"{}")
                path = self.path.split("?")[0].rstrip("/")
                if path == "/list-voices":
                    self.send(200, engine.voice_list(root))
                elif path in ("/synthesize-speech", "/synthesize-speech/stream"):
                    payload = body.get("payload") or {}
                    voice = payload.get("voice") or {}
                    name = voice.get("id") or voice.get("name") or ""
                    log(f"Speaking as '{name}'...")
                    audio = engine.speak(payload.get("text", ""), name, root)
                    log(f"Done ({name}).")
                    self.send(200, audio, "audio/wav")
                else:
                    self.send(404, {"error": "Unknown address " + self.path})
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as problem:   # tell Izabela, and the window
                log(f"Problem: {problem}")
                try:
                    self.send(500, {"error": str(problem)})
                except OSError:
                    pass
    return Handler


def start(port=PORT, root=engine.ROOT, log=lambda message: None):
    """Start the server in the background and return it (call .shutdown() to stop)."""
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(root, log))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
