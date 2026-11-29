import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            return self.respond({"status": "ok"})
        query = parse_qs(parsed.query)
        if parsed.path == "/resolve":
            return self.respond({
                "address": query.get("address", ["Тестовый адрес"])[0],
                "latitude": float(query.get("lat", [59.9343])[0]),
                "longitude": float(query.get("lon", [30.3351])[0]),
            })
        self.respond({"error": "not_found"}, 404)

    def respond(self, body, status=200):
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, _format, *_args):
        return


HTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
