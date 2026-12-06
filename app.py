"""Minimal Python standard-library HTTP server entry point for the Todo application."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from urllib.parse import urlparse


class TodoHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server with address reuse enabled."""

    allow_reuse_address = True


class TodoRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler for the Todo application."""

    def _send_json(self, status_code: int, payload: dict) -> None:
        """Send a JSON response with the given HTTP status code."""
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        """Handle GET requests."""
        path = urlparse(self.path).path
        if path == "/health":
            self._send_json(200, {"status": "ok"})
            return
        self._send_json(404, {"error": "not found"})


def run(host: str = "0.0.0.0", port: int = 8080) -> None:
    """Start the HTTP server and serve requests until interrupted."""
    server = TodoHTTPServer((host, port), TodoRequestHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    run()
