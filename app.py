"""Minimal Python standard-library HTTP server entry point for the Todo application."""

from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import todo_store

_MIN_UTC_DATETIME = datetime.min.replace(tzinfo=timezone.utc)
_INT_ID_RE = re.compile(r"[0-9]+")
_STATIC_DIR = Path(__file__).resolve().parent / "static"
_STATIC_ROUTES: Dict[str, Tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/static/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/static/styles.css": ("styles.css", "text/css; charset=utf-8"),
}


def _parse_non_empty_title(raw_title: Any) -> Optional[str]:
    """Return a stripped non-empty title string, or None if invalid."""
    if not isinstance(raw_title, str):
        return None
    title = raw_title.strip()
    return title if title else None


def _parse_todo_id(path: str) -> Optional[int]:
    """Extract an integer todo ID from /api/todos/{id}, or return None."""
    prefix = "/api/todos/"
    if not path.startswith(prefix):
        return None
    raw_id = path[len(prefix):]
    if not raw_id or not raw_id.isascii() or not raw_id.isdigit():
        return None
    return int(raw_id)


def _todo_sort_key(todo: Dict[str, Any]) -> Tuple[int, datetime, str, int]:
    """Return a sort key ordering todos by creation time and id."""
    raw_created_at = todo.get("created_at")
    created_at = str(raw_created_at) if raw_created_at is not None else ""
    normalized = f"{created_at[:-1]}+00:00" if created_at.endswith("Z") else created_at
    try:
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        created_dt = parsed.astimezone(timezone.utc)
        has_valid_date = 1
    except ValueError:
        created_dt = _MIN_UTC_DATETIME
        has_valid_date = 0

    raw_id = todo.get("id")
    todo_id = raw_id if isinstance(raw_id, int) and not isinstance(raw_id, bool) else 0
    return (has_valid_date, created_dt, created_at, todo_id)


class TodoHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server with address reuse enabled."""

    allow_reuse_address = True


class TodoRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler for the Todo application."""

    def _send_bytes(
        self,
        status_code: int,
        content_type: str,
        body: bytes,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        """Send an HTTP response with the given status code, content type, and body."""
        self.send_response(status_code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for name, value in extra_headers.items():
                self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status_code: int, payload: Dict[str, Any]) -> None:
        """Send a JSON response with the given HTTP status code."""
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self._send_bytes(status_code, "application/json", body)

    def _send_static(self, filename: str, content_type: str) -> None:
        """Serve a static asset from the static directory."""
        file_path = _STATIC_DIR / filename
        try:
            body = file_path.read_bytes()
        except OSError:
            self._send_json(404, {"error": "not found"})
            return

        self._send_bytes(
            200,
            content_type,
            body,
            extra_headers={"Cache-Control": "no-store"},
        )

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

    def _validate_title(self, raw_title: Any) -> Optional[str]:
        """Validate and trim a todo title, or send a 400 error and return None."""
        title = _parse_non_empty_title(raw_title)
        if title is None:
            self._send_json(400, {"error": "title is required"})
            return None

        return title

    def _validate_priority(self, raw_priority: Any) -> Optional[str]:
        """Validate a priority value, sending a 400 JSON error if invalid."""
        if (
            not isinstance(raw_priority, str)
            or raw_priority not in todo_store.VALID_PRIORITIES
        ):
            self._send_json(
                400,
                {"error": "priority must be one of: low, medium, high"},
            )
            return None
        return raw_priority

    def _parse_todo_id_path(self, path: str) -> Optional[int]:
        """Parse /api/todos/{id} or send an error response and return None."""
        prefix = "/api/todos/"
        if not path.startswith(prefix):
            self._send_json(404, {"error": "not found"})
            return None

        raw_id = path[len(prefix):]
        if not raw_id or "/" in raw_id:
            self._send_json(404, {"error": "not found"})
            return None

        if not _INT_ID_RE.fullmatch(raw_id):
            self._send_json(400, {"error": "invalid todo id"})
            return None

        todo_id = int(raw_id)
        if todo_id <= 0:
            self._send_json(400, {"error": "invalid todo id"})
            return None

        return todo_id

    def _handle_create_todo(self) -> None:
        """Validate input and create a new todo item."""
        payload, error = self._read_json_body()
        if error is not None or payload is None:
            self._send_json(400, {"error": error or "invalid json"})
            return

        title = self._validate_title(payload.get("title"))
        if title is None:
            return

        priority = todo_store.DEFAULT_PRIORITY
        if "priority" in payload:
            validated_priority = self._validate_priority(payload["priority"])
            if validated_priority is None:
                return
            priority = validated_priority

        todo = todo_store.create_todo(title, priority=priority)
        self._send_json(201, todo)

    def _handle_update_todo(self, todo_id: int) -> None:
        """Validate input and update an existing todo item."""
        payload, error = self._read_json_body()
        if error is not None or payload is None:
            self._send_json(400, {"error": error or "invalid json"})
            return

        has_title = "title" in payload
        has_completed = "completed" in payload
        has_priority = "priority" in payload
        if not has_title and not has_completed and not has_priority:
            self._send_json(
                400,
                {"error": "at least one of title, completed, or priority is required"},
            )
            return

        title: Optional[str] = None
        if has_title:
            title = self._validate_title(payload.get("title"))
            if title is None:
                return

        completed: Optional[bool] = None
        if has_completed:
            raw_completed = payload.get("completed")
            if not isinstance(raw_completed, bool):
                self._send_json(400, {"error": "completed must be a boolean"})
                return
            completed = raw_completed

        priority: Optional[str] = None
        if has_priority:
            priority = self._validate_priority(payload["priority"])
            if priority is None:
                return

        updated = todo_store.update_todo(
            todo_id,
            title=title,
            completed=completed,
            priority=priority,
        )
        if updated is None:
            self._send_json(404, {"error": "not found"})
            return

        self._send_json(200, updated)

    def _handle_delete_todo(self, todo_id: int) -> None:
        """Delete a todo item by id or respond with 404 if not found."""
        if not todo_store.delete_todo(todo_id):
            self._send_json(404, {"error": "not found"})
            return
        self._send_json(200, {"deleted": True, "id": todo_id})

    def _handle_delete_completed_todos(self) -> None:
        """Delete all completed todo items and return the deleted count."""
        deleted_count = todo_store.delete_completed_todos()
        self._send_json(200, {"deleted": deleted_count})

    def _handle_toggle_all_todos(self) -> None:
        """Toggle all todo items between completed and active and return the updated count."""
        updated_count = todo_store.toggle_all_todos()
        self._send_json(200, {"updated": updated_count})

    def _handle_todo_stats(self) -> None:
        """Compute and return total, active, and completed todo counts."""
        todos = todo_store.list_todos()
        total = len(todos)
        completed = sum(1 for todo in todos if bool(todo.get("completed")))
        active = total - completed
        self._send_json(
            200,
            {
                "total": total,
                "active": active,
                "completed": completed,
            },
        )

    def do_GET(self) -> None:
        """Handle GET requests."""
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        if path == "/health":
            self._send_json(200, {"status": "ok"})
            return
        if path == "/ping":
            self._send_json(200, {"pong": True})
            return
        if path == "/robots.txt":
            self._send_bytes(
                200,
                "text/plain; charset=utf-8",
                b"User-agent: *\nDisallow:\n",
            )
            return
        if path == "/version":
            self._send_json(200, {"version": "1.0.0"})
            return
        if path == "/api/time":
            self._send_json(200, {"utc": datetime.now(timezone.utc).isoformat()})
            return
        if path == "/api/todos":
            query_params = parse_qs(parsed_url.query, keep_blank_values=True)
            search_query = query_params.get("q", [None])[0]
            items = sorted(
                todo_store.list_todos(query=search_query),
                key=_todo_sort_key,
                reverse=True,
            )
            self._send_json(200, {"items": items})
            return
        if path == "/api/todos/stats":
            self._handle_todo_stats()
            return
        static_target = _STATIC_ROUTES.get(path)
        if static_target is not None:
            self._send_static(*static_target)
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        """Handle POST requests."""
        path = urlparse(self.path).path
        if path == "/api/todos":
            self._handle_create_todo()
            return
        if path == "/api/todos/toggle-all":
            self._handle_toggle_all_todos()
            return
        self._send_json(404, {"error": "not found"})

    def do_PATCH(self) -> None:
        """Handle PATCH requests."""
        path = urlparse(self.path).path
        todo_id = self._parse_todo_id_path(path)
        if todo_id is None:
            return
        self._handle_update_todo(todo_id)

    def do_PUT(self) -> None:
        """Handle PUT requests."""
        self.do_PATCH()

    def do_DELETE(self) -> None:
        """Handle DELETE requests."""
        path = urlparse(self.path).path
        if path == "/api/todos/completed":
            self._handle_delete_completed_todos()
            return
        todo_id = self._parse_todo_id_path(path)
        if todo_id is None:
            return
        self._handle_delete_todo(todo_id)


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
