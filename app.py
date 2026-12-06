"""Minimal Python standard-library HTTP server entry point for the Todo application."""

from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

import todo_store

_MIN_UTC_DATETIME = datetime.min.replace(tzinfo=timezone.utc)

_INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Todo App</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f3f4f6;
      --surface: #ffffff;
      --border: #e5e7eb;
      --text: #111827;
      --muted: #6b7280;
      --primary: #2563eb;
      --primary-hover: #1d4ed8;
      --danger: #dc2626;
      --danger-bg: #fef2f2;
    }

    * {
      box-sizing: border-box;
    }

    body {
      margin: 0;
      padding: 2rem 1rem;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background-color: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }

    .container {
      max-width: 560px;
      margin: 0 auto;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      box-shadow: 0 4px 16px rgba(17, 24, 39, 0.06);
      padding: 1.5rem;
    }

    h1 {
      margin: 0 0 1.25rem;
      font-size: 1.5rem;
      font-weight: 700;
      letter-spacing: -0.01em;
    }

    .todo-form {
      display: flex;
      gap: 0.5rem;
      margin-bottom: 1rem;
    }

    .todo-input {
      flex: 1;
      padding: 0.625rem 0.75rem;
      font-size: 1rem;
      border: 1px solid var(--border);
      border-radius: 8px;
      color: var(--text);
      background: var(--surface);
    }

    .todo-input:focus {
      outline: 2px solid var(--primary);
      outline-offset: 1px;
      border-color: var(--primary);
    }

    .add-btn {
      padding: 0.625rem 1rem;
      font-size: 0.95rem;
      font-weight: 600;
      color: #ffffff;
      background: var(--primary);
      border: 1px solid var(--primary);
      border-radius: 8px;
      cursor: pointer;
    }

    .add-btn:hover {
      background: var(--primary-hover);
      border-color: var(--primary-hover);
    }

    .add-btn:disabled {
      opacity: 0.6;
      cursor: not-allowed;
    }

    .toolbar {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.75rem;
      padding: 0.75rem 0;
      border-top: 1px solid var(--border);
      border-bottom: 1px solid var(--border);
      margin-bottom: 0.75rem;
    }

    .todo-count {
      font-size: 0.9rem;
      color: var(--muted);
      font-weight: 500;
    }

    .filters {
      display: flex;
      gap: 0.375rem;
    }

    .filter-btn {
      padding: 0.35rem 0.75rem;
      font-size: 0.875rem;
      font-weight: 500;
      color: #374151;
      background: #ffffff;
      border: 1px solid #d1d5db;
      border-radius: 6px;
      cursor: pointer;
      transition: background-color 0.15s ease, color 0.15s ease, border-color 0.15s ease;
    }

    .filter-btn:hover {
      background: #f9fafb;
      border-color: #9ca3af;
    }

    .filter-btn.active {
      color: #ffffff;
      background: var(--primary);
      border-color: var(--primary);
      font-weight: 600;
    }

    .todo-list {
      list-style: none;
      margin: 0;
      padding: 0;
    }

    .todo-item {
      display: flex;
      align-items: center;
      gap: 0.75rem;
      padding: 0.65rem 0.25rem;
      border-bottom: 1px solid var(--border);
    }

    .todo-item:last-child {
      border-bottom: none;
    }

    .todo-toggle {
      width: 1.1rem;
      height: 1.1rem;
      cursor: pointer;
      accent-color: var(--primary);
      flex-shrink: 0;
    }

    .todo-title {
      flex: 1;
      word-break: break-word;
    }

    .todo-item.completed .todo-title {
      text-decoration: line-through;
      color: var(--muted);
    }

    .todo-delete {
      padding: 0.3rem 0.6rem;
      font-size: 0.8rem;
      font-weight: 500;
      color: var(--danger);
      background: transparent;
      border: 1px solid #fecaca;
      border-radius: 6px;
      cursor: pointer;
      flex-shrink: 0;
    }

    .todo-delete:hover {
      background: var(--danger-bg);
    }

    .todo-delete:disabled {
      opacity: 0.5;
      cursor: not-allowed;
    }

    .empty-state {
      margin: 1rem 0 0.25rem;
      text-align: center;
      color: var(--muted);
      font-size: 0.925rem;
    }

    .error-message {
      margin: 0 0 0.75rem;
      padding: 0.5rem 0.75rem;
      font-size: 0.875rem;
      color: var(--danger);
      background: var(--danger-bg);
      border: 1px solid #fecaca;
      border-radius: 6px;
    }
  </style>
</head>
<body>
  <main class="container">
    <h1>Todo List</h1>

    <form id="todo-form" class="todo-form">
      <input
        id="todo-input"
        class="todo-input"
        type="text"
        placeholder="What needs to be done?"
        aria-label="New todo title"
        autocomplete="off"
        required
      />
      <button id="add-todo-btn" class="add-btn" type="submit">Add</button>
    </form>

    <p id="error-message" class="error-message" role="alert" hidden></p>

    <div class="toolbar">
      <span id="todo-count" class="todo-count" data-testid="todo-count" aria-live="polite">0 items left</span>
      <div class="filters" role="group" aria-label="Filter todos">
        <button id="filter-all" class="filter-btn active" type="button" data-filter="all" aria-pressed="true">All</button>
        <button id="filter-active" class="filter-btn" type="button" data-filter="active" aria-pressed="false">Active</button>
        <button id="filter-completed" class="filter-btn" type="button" data-filter="completed" aria-pressed="false">Completed</button>
      </div>
    </div>

    <ul id="todo-list" class="todo-list"></ul>
    <p id="empty-state" class="empty-state" hidden></p>
  </main>

  <script>
    (() => {
      const formEl = document.getElementById("todo-form");
      const inputEl = document.getElementById("todo-input");
      const addBtnEl = document.getElementById("add-todo-btn");
      const errorEl = document.getElementById("error-message");
      const countEl = document.getElementById("todo-count");
      const filterBtns = Array.from(document.querySelectorAll(".filter-btn"));
      const listEl = document.getElementById("todo-list");
      const emptyEl = document.getElementById("empty-state");

      let todos = [];
      let currentFilter = "all";

      function showError(message) {
        if (!message) {
          errorEl.hidden = true;
          errorEl.textContent = "";
          return;
        }
        errorEl.textContent = message;
        errorEl.hidden = false;
      }

      function formatRemainingCount(count) {
        return `${count} ${count === 1 ? "item" : "items"} left`;
      }

      function getFilteredTodos() {
        if (currentFilter === "active") {
          return todos.filter((todo) => !todo.completed);
        }
        if (currentFilter === "completed") {
          return todos.filter((todo) => Boolean(todo.completed));
        }
        return todos;
      }

      function getEmptyMessage() {
        if (todos.length === 0) {
          return "No todos yet.";
        }
        if (currentFilter === "active") {
          return "No active todos.";
        }
        if (currentFilter === "completed") {
          return "No completed todos.";
        }
        return "No todos to display.";
      }

      function render() {
        const activeCount = todos.filter((todo) => !todo.completed).length;
        countEl.textContent = formatRemainingCount(activeCount);

        for (const btn of filterBtns) {
          const isActive = btn.dataset.filter === currentFilter;
          btn.classList.toggle("active", isActive);
          btn.setAttribute("aria-pressed", String(isActive));
        }

        const visibleTodos = getFilteredTodos();
        listEl.replaceChildren();

        for (const todo of visibleTodos) {
          const li = document.createElement("li");
          li.className = todo.completed ? "todo-item completed" : "todo-item";
          li.dataset.todoId = String(todo.id);

          const checkbox = document.createElement("input");
          checkbox.type = "checkbox";
          checkbox.className = "todo-toggle";
          checkbox.checked = Boolean(todo.completed);
          checkbox.setAttribute(
            "aria-label",
            `${todo.completed ? "Mark as active" : "Mark as completed"}: ${todo.title}`
          );
          checkbox.addEventListener("change", () => toggleTodo(todo, checkbox));

          const titleSpan = document.createElement("span");
          titleSpan.className = "todo-title";
          titleSpan.textContent = todo.title;

          const deleteBtn = document.createElement("button");
          deleteBtn.type = "button";
          deleteBtn.className = "todo-delete";
          deleteBtn.textContent = "Delete";
          deleteBtn.setAttribute("aria-label", `Delete ${todo.title}`);
          deleteBtn.addEventListener("click", () => deleteTodo(todo, deleteBtn));

          li.append(checkbox, titleSpan, deleteBtn);
          listEl.appendChild(li);
        }

        if (visibleTodos.length === 0) {
          emptyEl.textContent = getEmptyMessage();
          emptyEl.hidden = false;
        } else {
          emptyEl.hidden = true;
          emptyEl.textContent = "";
        }
      }

      async function requestJson(url, options) {
        const response = await fetch(url, options);
        let data = null;
        try {
          data = await response.json();
        } catch (_) {
          data = null;
        }
        if (!response.ok) {
          const message = data && data.error ? data.error : `Request failed (${response.status})`;
          throw new Error(message);
        }
        return data;
      }

      async function loadTodos() {
        try {
          const data = await requestJson("/api/todos");
          todos = Array.isArray(data.items) ? data.items : [];
          showError("");
          render();
        } catch (err) {
          showError(err.message || "Failed to load todos.");
        }
      }

      async function addTodo(title) {
        addBtnEl.disabled = true;
        try {
          const created = await requestJson("/api/todos", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title }),
          });
          todos.unshift(created);
          inputEl.value = "";
          showError("");
          render();
        } catch (err) {
          showError(err.message || "Failed to add todo.");
        } finally {
          addBtnEl.disabled = false;
        }
      }

      async function toggleTodo(todo, checkboxEl) {
        checkboxEl.disabled = true;
        const nextCompleted = !todo.completed;
        try {
          const updated = await requestJson(`/api/todos/${todo.id}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ completed: nextCompleted }),
          });
          todos = todos.map((item) => (item.id === todo.id ? updated : item));
          showError("");
          render();
        } catch (err) {
          checkboxEl.checked = Boolean(todo.completed);
          checkboxEl.disabled = false;
          showError(err.message || "Failed to update todo.");
        }
      }

      async function deleteTodo(todo, deleteBtnEl) {
        deleteBtnEl.disabled = true;
        try {
          await requestJson(`/api/todos/${todo.id}`, {
            method: "DELETE",
          });
          todos = todos.filter((item) => item.id !== todo.id);
          showError("");
          render();
        } catch (err) {
          deleteBtnEl.disabled = false;
          showError(err.message || "Failed to delete todo.");
        }
      }

      formEl.addEventListener("submit", (event) => {
        event.preventDefault();
        const title = inputEl.value.trim();
        if (!title) {
          return;
        }
        addTodo(title);
      });

      for (const btn of filterBtns) {
        btn.addEventListener("click", () => {
          const nextFilter = btn.dataset.filter;
          if (!nextFilter || nextFilter === currentFilter) {
            return;
          }
          currentFilter = nextFilter;
          render();
        });
      }

      loadTodos();
    })();
  </script>
</body>
</html>
"""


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

    def _send_html(self, status_code: int, html: str) -> None:
        """Send an HTML response with the given HTTP status code."""
        body = html.encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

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

        todo = todo_store.create_todo(title)
        self._send_json(201, todo)

    def _handle_update_todo(self, todo_id: int) -> None:
        """Validate input and update an existing todo item."""
        payload, error = self._read_json_body()
        if error is not None or payload is None:
            self._send_json(400, {"error": error or "invalid json"})
            return

        title: Optional[str] = None
        completed: Optional[bool] = None

        if "title" in payload:
            raw_title = payload["title"]
            if not isinstance(raw_title, str) or not raw_title.strip():
                self._send_json(400, {"error": "title is required"})
                return
            title = raw_title.strip()

        if "completed" in payload:
            raw_completed = payload["completed"]
            if not isinstance(raw_completed, bool):
                self._send_json(400, {"error": "completed must be a boolean"})
                return
            completed = raw_completed

        if title is None and completed is None:
            self._send_json(400, {"error": "no valid fields to update"})
            return

        updated = todo_store.update_todo(todo_id, title=title, completed=completed)
        if updated is None:
            self._send_json(404, {"error": "not found"})
            return

        self._send_json(200, updated)

    def _handle_delete_todo(self, todo_id: int) -> None:
        """Delete a todo item by id or respond with 404 if not found."""
        if not todo_store.delete_todo(todo_id):
            self._send_json(404, {"error": "not found"})
            return
        self._send_json(200, {"deleted": True})

    def do_GET(self) -> None:
        """Handle GET requests."""
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send_html(200, _INDEX_HTML)
            return
        if path == "/health":
            self._send_json(200, {"status": "ok"})
            return
        if path == "/api/todos":
            items = sorted(
                todo_store.list_todos(),
                key=_todo_sort_key,
                reverse=True,
            )
            self._send_json(200, {"items": items})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        """Handle POST requests."""
        path = urlparse(self.path).path
        if path == "/api/todos":
            self._handle_create_todo()
            return
        self._send_json(404, {"error": "not found"})

    def do_PATCH(self) -> None:
        """Handle PATCH requests."""
        path = urlparse(self.path).path
        todo_id = _parse_todo_id(path)
        if todo_id is None:
            self._send_json(404, {"error": "not found"})
            return
        self._handle_update_todo(todo_id)

    def do_PUT(self) -> None:
        """Handle PUT requests."""
        self.do_PATCH()

    def do_DELETE(self) -> None:
        """Handle DELETE requests."""
        path = urlparse(self.path).path
        todo_id = _parse_todo_id(path)
        if todo_id is None:
            self._send_json(404, {"error": "not found"})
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
