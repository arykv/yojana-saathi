"""Local preview: serves frontend/ and runs the Lambda handler in-process at /api/*.
Voice in/out needs AWS; locally the page falls back to typing and the browser's own voice."""
import http.server, json, os, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "backend"))
import app  # noqa: E402

class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(HERE / "frontend"), **k)
    def do_POST(self):
        n = int(self.headers.get("content-length", 0))
        path = self.path.replace("/api", "", 1)
        ev = {"rawPath": path, "body": self.rfile.read(n).decode(), "requestContext": {"http": {"method": "POST"}}}
        if path.endswith(("/voice", "/speak")) and not os.environ.get("AUDIO_BUCKET"):
            res = {"statusCode": 501, "body": json.dumps({"error": "voice needs AWS"})}
        else:
            res = app.handler(ev)
        self.send_response(res["statusCode"]); self.send_header("content-type", "application/json"); self.end_headers()
        self.wfile.write(res["body"].encode())

port = int(os.environ.get("PORT", 8787))
print(f"Yojana Saathi on http://localhost:{port}")
http.server.ThreadingHTTPServer(("", port), H).serve_forever()
