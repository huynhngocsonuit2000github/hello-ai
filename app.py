"""Minimal Python standard-library HTTP server entry point for the Todo application."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse


class TodoStore:
    """Thread-safe in-memory storage for todo items."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._todos: List[Dict[str, Any]] = []
        self._next_id = 1

    def create(self, title: str) -> Dict[str, Any]:
        """Create and store a new todo item with completed set to False."""
        with self._lock:
            todo: Dict[str, Any] = {
                "id": self._next_id,
                "title": title,
                "completed": False,
            }
            self._todos.append(todo)
            self._next_id += 1
            return dict(todo)


_DEFAULT_TODO_STORE = TodoStore()


class TodoHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server with address reuse enabled."""

    allow_reuse_address = True

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.todo_store = TodoStore()
        super().__init__(*args, **kwargs)


class TodoRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler for the Todo application."""

    def _send_json(self, status_code: int, payload: Dict[str, Any]) -> None:
        """Send a JSON response with the given HTTP status code."""
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Read and parse a JSON object from the request body."""
        content_length_header = self.headers.get("Content-Length")
        if content_length_header is None:
            return None, "invalid json"

        try:
            content_length = int(content_length_header)
        except ValueError:
            return None, "invalid json"

        if content_length <= 0:
            return None, "invalid json"

        raw_body = self.rfile.read(content_length)
        if len(raw_body) != content_length:
            return None, "invalid json"

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, "invalid json"

        if not isinstance(payload, dict):
            return None, "invalid json"

        return payload, None

    def _handle_create_todo(self) -> None:
        """Validate input and create a new todo item."""
        payload, error = self._read_json_body()
        if error is not None or payload is None:
            self._send_json(400, {"error": error or "invalid json"})
            return

        raw_title = payload.get("title")
        if not isinstance(raw_title, str):
            self._send_json(400, {"error": "title is required"})
            return

        title = raw_title.strip()
        if not title:
            self._send_json(400, {"error": "title is required"})
            return

        store = getattr(self.server, "todo_store", _DEFAULT_TODO_STORE)
        todo = store.create(title)
        self._send_json(201, todo)

    def do_GET(self) -> None:
        """Handle GET requests."""
        path = urlparse(self.path).path
        if path == "/health":
            self._send_json(200, {"status": "ok"})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        """Handle POST requests."""
        path = urlparse(self.path).path
        if path == "/api/todos":
            self._handle_create_todo()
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
