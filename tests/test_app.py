"""Integration tests for the Todo HTTP server, static assets, and CRUD APIs."""

import http.client
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from typing import Any, Dict, Optional, Tuple
import unittest
from unittest.mock import patch

REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import app
import todo_store


class _QuietTodoRequestHandler(app.TodoRequestHandler):
    """TodoRequestHandler variant that suppresses HTTP request log output."""

    def log_message(self, format: str, *args: Any) -> None:
        return


class TodoAppServerTests(unittest.TestCase):
    """Integration tests for GET /health, static assets, and /api/todos CRUD APIs."""

    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self._db_path = Path(self._temp_dir.name) / "todos.db"
        self._env_patch = patch.dict(
            os.environ,
            {todo_store.DB_PATH_ENV_VAR: str(self._db_path)},
        )
        self._env_patch.start()
        self._start_server()

    def tearDown(self) -> None:
        self._stop_server()
        self._env_patch.stop()
        self._temp_dir.cleanup()

    def _start_server(self) -> None:
        self._server = app.TodoHTTPServer(("127.0.0.1", 0), _QuietTodoRequestHandler)
        self._port = self._server.server_address[1]
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self._thread.start()

    def _stop_server(self) -> None:
        if getattr(self, "_server", None) is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if getattr(self, "_thread", None) is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _request(
        self,
        method: str,
        path: str,
        body: Optional[bytes] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[int, Any, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self._port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            raw_body = response.read()
            return response.status, response.headers, raw_body
        finally:
            conn.close()

    def _request_json(
        self,
        method: str,
        path: str,
        payload: Any = None,
        raw_body: Optional[bytes] = None,
    ) -> Tuple[int, Dict[str, Any]]:
        body: Optional[bytes] = raw_body
        headers: Dict[str, str] = {}
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        status, resp_headers, response_bytes = self._request(
            method,
            path,
            body=body,
            headers=headers,
        )
        self.assertEqual(resp_headers.get("Content-Type"), "application/json")
        return status, json.loads(response_bytes.decode("utf-8"))

    def test_health_endpoint(self) -> None:
        status, data = self._request_json("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(data, {"status": "ok"})

    def test_ping_endpoint(self) -> None:
        status, body, content_type = self._request("GET", "/ping")
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "application/json")
        self.assertEqual(body, {"pong": True})

        post_status, post_body, post_content_type = self._request("POST", "/ping")
        self.assertEqual(post_status, 404)
        self.assertEqual(post_content_type, "application/json")
        self.assertEqual(post_body, {"error": "not found"})

    def test_robots_txt_endpoint(self) -> None:
        with urllib.request.urlopen(f"{self._base_url}/robots.txt", timeout=5) as resp:
            status = resp.status
            content_type = resp.headers.get("Content-Type", "")
            body = resp.read()

        self.assertEqual(status, 200)
        self.assertEqual(content_type, "text/plain; charset=utf-8")
        self.assertEqual(body, b"User-agent: *\nDisallow:\n")

    def test_version_endpoint(self) -> None:
        status, body, content_type = self._request("GET", "/version")
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "application/json")
        self.assertEqual(body, {"version": "1.0.0"})

    def test_index_page_includes_filters_and_counter(self) -> None:
        status, headers, body = self._request("GET", "/")
        content_type = headers.get("Content-Type", "")
        html = body.decode("utf-8")

        self.assertEqual(status, 200)
        self.assertEqual(content_type, "text/html; charset=utf-8")
        self.assertIn('id="todo-count"', html)
        self.assertIn("0 items left", html)
        self.assertIn('data-filter="all"', html)
        self.assertIn('data-filter="active"', html)
        self.assertIn('data-filter="completed"', html)
        self.assertIn("filter-btn active", html)

    def test_list_todos_empty_with_temp_db(self) -> None:
        status, data = self._request_json("GET", "/api/todos")
        self.assertEqual(status, 200)
        self.assertEqual(data, {"items": []})
        self.assertTrue(self._db_path.exists())

    def test_static_routes_and_unknown_paths(self) -> None:
        expected_routes = [
            ("/", "text/html; charset=utf-8", b"todo-form"),
            ("/index.html", "text/html; charset=utf-8", b"/static/app.js"),
            ("/static/app.js", "application/javascript; charset=utf-8", b"/api/todos"),
            ("/static/styles.css", "text/css; charset=utf-8", b".todo-list"),
        ]
        for path, content_type, snippet in expected_routes:
            status, headers, body = self._request("GET", path)
            self.assertEqual(status, 200)
            self.assertEqual(headers.get("Content-Type"), content_type)
            self.assertEqual(headers.get("Cache-Control"), "no-store")
            self.assertIn(snippet, body)

        for method, path, payload in (
            ("GET", "/static/../app.py", None),
            ("GET", "/static/missing.js", None),
            ("GET", "/unknown", None),
            ("GET", "/api/todos/1", None),
            ("POST", "/unknown", {"title": "x"}),
            ("POST", "/api/todos/1", {"title": "x"}),
        ):
            status, data = self._request_json(method, path, payload=payload)
            self.assertEqual(status, 404)
            self.assertEqual(data, {"error": "not found"})

    def test_create_and_list_todos(self) -> None:
        status1, created1 = self._request_json(
            "POST",
            "/api/todos",
            payload={"title": "  Buy milk  "},
        )
        self.assertEqual(status1, 201)
        self.assertIsInstance(created1["id"], int)
        self.assertEqual(created1["title"], "Buy milk")
        self.assertIs(created1["completed"], False)
        self.assertEqual(created1["priority"], "medium")
        self.assertIsInstance(created1["created_at"], str)

        status2, created2 = self._request_json(
            "POST",
            "/api/todos",
            payload={"title": "Write tests", "priority": "high"},
        )
        self.assertEqual(status2, 201)
        self.assertEqual(created2["priority"], "high")
        self.assertGreater(created2["id"], created1["id"])

        list_status, list_body = self._request_json("GET", "/api/todos")
        self.assertEqual(list_status, 200)
        self.assertEqual(
            [item["id"] for item in list_body["items"]],
            [created2["id"], created1["id"]],
        )
        self.assertEqual(
            [item["priority"] for item in list_body["items"]],
            ["high", "medium"],
        )

    def test_crud_lifecycle_and_persistence_across_restart(self) -> None:
        status, data = self._request_json("GET", "/api/todos")
        self.assertEqual(status, 200)
        self.assertEqual(data, {"items": []})

        status, first = self._request_json("POST", "/api/todos", {"title": "  Buy milk  "})
        self.assertEqual(status, 201)
        self.assertIsInstance(first["id"], int)
        self.assertEqual(first["title"], "Buy milk")
        self.assertIs(first["completed"], False)
        self.assertIsInstance(first["created_at"], str)

        status, second = self._request_json("POST", "/api/todos", {"title": "Walk dog"})
        self.assertEqual(status, 201)
        self.assertGreater(second["id"], first["id"])

        status, patched = self._request_json(
            "PATCH",
            f"/api/todos/{first['id']}",
            {"completed": True},
        )
        self.assertEqual(status, 200)
        self.assertEqual(patched["id"], first["id"])
        self.assertIs(patched["completed"], True)
        self.assertEqual(patched["title"], "Buy milk")
        self.assertEqual(patched["priority"], "medium")

        status, retitled = self._request_json(
            "PATCH",
            f"/api/todos/{first['id']}",
            {"title": "  Buy oat milk  "},
        )
        self.assertEqual(status, 200)
        self.assertEqual(retitled["title"], "Buy oat milk")
        self.assertIs(retitled["completed"], True)

        status, both_updated = self._request_json(
            "PATCH",
            f"/api/todos/{second['id']}",
            {"title": "Walk dog at park", "completed": False},
        )
        self.assertEqual(status, 200)
        self.assertEqual(both_updated["title"], "Walk dog at park")
        self.assertIs(both_updated["completed"], False)

        # Restart the HTTP server to verify persistence in SQLite.
        self._stop_server()
        self._start_server()

        status, listed = self._request_json("GET", "/api/todos")
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in listed["items"]], [second["id"], first["id"]])
        self.assertEqual(listed["items"][0]["title"], "Walk dog at park")
        self.assertIs(listed["items"][0]["completed"], False)
        self.assertEqual(listed["items"][1]["title"], "Buy oat milk")
        self.assertIs(listed["items"][1]["completed"], True)

        status, deleted = self._request_json("DELETE", f"/api/todos/{first['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(deleted, {"deleted": True, "id": first["id"]})

        status, repeat_deleted = self._request_json("DELETE", f"/api/todos/{first['id']}")
        self.assertEqual(status, 404)
        self.assertEqual(repeat_deleted, {"error": "not found"})

        status, after_delete = self._request_json("GET", "/api/todos")
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in after_delete["items"]], [second["id"]])

    def test_update_todo_priority(self) -> None:
        create_status, created = self._request_json(
            "POST",
            "/api/todos",
            payload={"title": "Initial task"},
        )
        self.assertEqual(create_status, 201)
        todo_id = created["id"]

        patch_status2, patched2 = self._request_json(
            "PATCH",
            f"/api/todos/{todo_id}",
            payload={"title": "  Updated task  ", "completed": False, "priority": "high"},
        )
        self.assertEqual(patch_status2, 200)
        self.assertEqual(patched2["title"], "Updated task")
        self.assertIs(patched2["completed"], False)
        self.assertEqual(patched2["priority"], "high")

        patch_status3, patched3 = self._request_json(
            "PATCH",
            f"/api/todos/{todo_id}",
            payload={"priority": "low"},
        )
        self.assertEqual(patch_status3, 200)
        self.assertEqual(patched3["title"], "Updated task")
        self.assertIs(patched3["completed"], False)
        self.assertEqual(patched3["priority"], "low")

        list_status, list_body = self._request_json("GET", "/api/todos")
        self.assertEqual(list_status, 200)
        self.assertEqual(len(list_body["items"]), 1)
        self.assertEqual(list_body["items"][0]["title"], "Updated task")
        self.assertIs(list_body["items"][0]["completed"], False)
        self.assertEqual(list_body["items"][0]["priority"], "low")

    def _assert_stats(self, total: int, active: int, completed: int) -> None:
        status, body = self._request_json("GET", "/api/todos/stats")
        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {"total": total, "active": active, "completed": completed},
        )

    def test_todo_stats_empty_with_temp_db(self) -> None:
        self._assert_stats(0, 0, 0)
        self.assertTrue(self._db_path.exists())

    def test_todo_stats_tracks_create_toggle_and_delete(self) -> None:
        status1, first = self._request_json(
            "POST",
            "/api/todos",
            payload={"title": "First task"},
        )
        self.assertEqual(status1, 201)
        self._assert_stats(1, 1, 0)

        status2, second = self._request_json(
            "POST",
            "/api/todos",
            payload={"title": "Second task"},
        )
        self.assertEqual(status2, 201)
        self._assert_stats(2, 2, 0)

        patch_status1, _ = self._request_json(
            "PATCH",
            f"/api/todos/{first['id']}",
            payload={"completed": True},
        )
        self.assertEqual(patch_status1, 200)
        self._assert_stats(2, 1, 1)

        patch_status2, _ = self._request_json(
            "PATCH",
            f"/api/todos/{second['id']}",
            payload={"completed": True},
        )
        self.assertEqual(patch_status2, 200)
        self._assert_stats(2, 0, 2)

        patch_status3, _ = self._request_json(
            "PATCH",
            f"/api/todos/{first['id']}",
            payload={"completed": False},
        )
        self.assertEqual(patch_status3, 200)
        self._assert_stats(2, 1, 1)

        del_status1, _ = self._request_json(
            "DELETE",
            f"/api/todos/{second['id']}",
        )
        self.assertEqual(del_status1, 200)
        self._assert_stats(1, 1, 0)

        del_status2, _ = self._request_json(
            "DELETE",
            f"/api/todos/{first['id']}",
        )
        self.assertEqual(del_status2, 200)
        self._assert_stats(0, 0, 0)

    def test_delete_todo(self) -> None:
        _, first = self._request_json("POST", "/api/todos", payload={"title": "First"})
        _, second = self._request_json("POST", "/api/todos", payload={"title": "Second"})

        del_status, del_body = self._request_json(
            "DELETE",
            f"/api/todos/{first['id']}",
        )
        self.assertEqual(del_status, 200)
        self.assertEqual(del_body, {"deleted": True, "id": first["id"]})

        _, list_body = self._request_json("GET", "/api/todos")
        self.assertEqual([item["id"] for item in list_body["items"]], [second["id"]])

        repeat_status, repeat_body = self._request_json(
            "DELETE",
            f"/api/todos/{first['id']}",
        )
        self.assertEqual(repeat_status, 404)
        self.assertEqual(repeat_body, {"error": "not found"})

    def test_delete_completed_todos(self) -> None:
        empty_status, empty_body = self._request_json(
            "DELETE",
            "/api/todos/completed",
        )
        self.assertEqual(empty_status, 200)
        self.assertEqual(empty_body, {"deleted": 0})

        _, active = self._request_json("POST", "/api/todos", payload={"title": "Active"})
        _, done_one = self._request_json("POST", "/api/todos", payload={"title": "Done 1"})
        _, done_two = self._request_json("POST", "/api/todos", payload={"title": "Done 2"})

        no_completed_status, no_completed_body = self._request_json(
            "DELETE",
            "/api/todos/completed",
        )
        self.assertEqual(no_completed_status, 200)
        self.assertEqual(no_completed_body, {"deleted": 0})

        self._request_json(
            "PATCH",
            f"/api/todos/{done_one['id']}",
            payload={"completed": True},
        )
        self._request_json(
            "PATCH",
            f"/api/todos/{done_two['id']}",
            payload={"completed": True},
        )

        del_status, del_body = self._request_json(
            "DELETE",
            "/api/todos/completed",
        )
        self.assertEqual(del_status, 200)
        self.assertEqual(del_body, {"deleted": 2})

        _, list_body = self._request_json("GET", "/api/todos")
        self.assertEqual([item["id"] for item in list_body["items"]], [active["id"]])
        self.assertIs(list_body["items"][0]["completed"], False)

        again_status, again_body = self._request_json(
            "DELETE",
            "/api/todos/completed",
        )
        self.assertEqual(again_status, 200)
        self.assertEqual(again_body, {"deleted": 0})

    def test_todo_stats_updates_after_clear_completed(self) -> None:
        _, active = self._request_json("POST", "/api/todos", payload={"title": "Keep active"})
        _, done_one = self._request_json("POST", "/api/todos", payload={"title": "Done one"})
        _, done_two = self._request_json("POST", "/api/todos", payload={"title": "Done two"})

        self._request_json("PATCH", f"/api/todos/{done_one['id']}", payload={"completed": True})
        self._request_json("PATCH", f"/api/todos/{done_two['id']}", payload={"completed": True})
        self._assert_stats(3, 1, 2)

        del_status, del_body = self._request_json("DELETE", "/api/todos/completed")
        self.assertEqual(del_status, 200)
        self.assertEqual(del_body, {"deleted": 2})
        self._assert_stats(1, 1, 0)

        self._request_json("PATCH", f"/api/todos/{active['id']}", payload={"completed": True})
        self._assert_stats(1, 0, 1)

        del_all_status, del_all_body = self._request_json("DELETE", "/api/todos/completed")
        self.assertEqual(del_all_status, 200)
        self.assertEqual(del_all_body, {"deleted": 1})
        self._assert_stats(0, 0, 0)

        _, list_body = self._request_json("GET", "/api/todos")
        self.assertEqual(list_body, {"items": []})

    def test_index_contains_clear_completed_button(self) -> None:
        status, _, html_bytes = self._request("GET", "/")
        self.assertEqual(status, 200)
        html = html_bytes.decode("utf-8")

        self.assertIn("Clear completed", html)

        js_status, _, js_bytes = self._request("GET", "/static/app.js")
        self.assertEqual(js_status, 200)
        js = js_bytes.decode("utf-8")

        self.assertIn("/api/todos/completed", js)

    def test_index_contains_search_input(self) -> None:
        status, _, html_bytes = self._request("GET", "/")
        self.assertEqual(status, 200)
        html = html_bytes.decode("utf-8")

        self.assertIn('id="todo-search-input"', html)

        js_status, _, js_bytes = self._request("GET", "/static/app.js")
        self.assertEqual(js_status, 200)
        js = js_bytes.decode("utf-8")

        self.assertIn("/api/todos?q=", js)

    def test_index_contains_app_footer(self) -> None:
        with urllib.request.urlopen(f"{self._base_url}/", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(
                resp.headers.get("Content-Type", ""),
                "text/html; charset=utf-8",
            )
            html = resp.read().decode("utf-8")

        self.assertIn('<footer class="app-footer">Todo App v1.0.0</footer>', html)

    def test_toggle_all_todos(self) -> None:
        empty_status, empty_body = self._request_json(
            "POST",
            "/api/todos/toggle-all",
        )
        self.assertEqual(empty_status, 200)
        self.assertEqual(empty_body, {"updated": 0})

        _, first = self._request_json("POST", "/api/todos", payload={"title": "First"})
        _, second = self._request_json("POST", "/api/todos", payload={"title": "Second"})

        status1, body1 = self._request_json("POST", "/api/todos/toggle-all")
        self.assertEqual(status1, 200)
        self.assertEqual(body1, {"updated": 2})

        _, list1 = self._request_json("GET", "/api/todos")
        self.assertTrue(all(item["completed"] is True for item in list1["items"]))
        self._assert_stats(2, 0, 2)

        status2, body2 = self._request_json("POST", "/api/todos/toggle-all")
        self.assertEqual(status2, 200)
        self.assertEqual(body2, {"updated": 2})

        _, list2 = self._request_json("GET", "/api/todos")
        self.assertTrue(all(item["completed"] is False for item in list2["items"]))
        self._assert_stats(2, 2, 0)

        self._request_json(
            "PATCH",
            f"/api/todos/{first['id']}",
            payload={"completed": True},
        )
        status3, body3 = self._request_json("POST", "/api/todos/toggle-all")
        self.assertEqual(status3, 200)
        self.assertEqual(body3, {"updated": 1})

        _, list3 = self._request_json("GET", "/api/todos")
        self.assertEqual(
            {item["id"]: item["completed"] for item in list3["items"]},
            {first["id"]: True, second["id"]: True},
        )
        self._assert_stats(2, 0, 2)

    def test_toggle_all_preserves_priorities_and_titles(self) -> None:
        _, low_item = self._request_json(
            "POST",
            "/api/todos",
            payload={"title": "Low task", "priority": "low"},
        )
        _, med_item = self._request_json(
            "POST",
            "/api/todos",
            payload={"title": "Medium task", "priority": "medium"},
        )
        _, high_item = self._request_json(
            "POST",
            "/api/todos",
            payload={"title": "High task", "priority": "high"},
        )

        status1, body1 = self._request_json("POST", "/api/todos/toggle-all")
        self.assertEqual(status1, 200)
        self.assertEqual(body1, {"updated": 3})

        _, list1 = self._request_json("GET", "/api/todos")
        by_id1 = {item["id"]: item for item in list1["items"]}
        self.assertEqual(by_id1[low_item["id"]]["priority"], "low")
        self.assertEqual(by_id1[low_item["id"]]["title"], "Low task")
        self.assertIs(by_id1[low_item["id"]]["completed"], True)
        self.assertEqual(by_id1[med_item["id"]]["priority"], "medium")
        self.assertIs(by_id1[med_item["id"]]["completed"], True)
        self.assertEqual(by_id1[high_item["id"]]["priority"], "high")
        self.assertIs(by_id1[high_item["id"]]["completed"], True)

        status2, body2 = self._request_json("POST", "/api/todos/toggle-all")
        self.assertEqual(status2, 200)
        self.assertEqual(body2, {"updated": 3})

        _, list2 = self._request_json("GET", "/api/todos")
        by_id2 = {item["id"]: item for item in list2["items"]}
        self.assertEqual(by_id2[low_item["id"]]["priority"], "low")
        self.assertIs(by_id2[low_item["id"]]["completed"], False)
        self.assertEqual(by_id2[med_item["id"]]["priority"], "medium")
        self.assertIs(by_id2[med_item["id"]]["completed"], False)
        self.assertEqual(by_id2[high_item["id"]]["priority"], "high")
        self.assertIs(by_id2[high_item["id"]]["completed"], False)

    def test_index_contains_toggle_all_button(self) -> None:
        status, _, html_bytes = self._request("GET", "/")
        self.assertEqual(status, 200)
        html = html_bytes.decode("utf-8")

        self.assertIn("Toggle all", html)

        js_status, _, js_bytes = self._request("GET", "/static/app.js")
        self.assertEqual(js_status, 200)
        js = js_bytes.decode("utf-8")

        self.assertIn("/api/todos/toggle-all", js)

    def test_index_contains_keyboard_shortcuts_and_empty_filter_state(self) -> None:
        status, _, html_bytes = self._request("GET", "/")
        self.assertEqual(status, 200)
        html = html_bytes.decode("utf-8")

        self.assertIn('id="todo-search"', html)
        self.assertIn('data-filter="all"', html)
        self.assertIn('data-filter="active"', html)
        self.assertIn('data-filter="completed"', html)
        self.assertIn('id="empty-state"', html)

        js_status, _, js_bytes = self._request("GET", "/static/app.js")
        self.assertEqual(js_status, 200)
        js = js_bytes.decode("utf-8")

        self.assertIn('event.key !== "/"', js)
        self.assertIn('event.key === "Enter"', js)
        self.assertIn("getEmptyStateMessage", js)

    def test_index_contains_priority_selector_and_badges(self) -> None:
        status, _, html_bytes = self._request("GET", "/")
        self.assertEqual(status, 200)
        html = html_bytes.decode("utf-8")

        self.assertIn('<select', html)
        self.assertIn('id="todo-priority"', html)
        self.assertIn('<option value="low">Low</option>', html)
        self.assertIn('<option value="medium" selected>Medium</option>', html)
        self.assertIn('<option value="high">High</option>', html)

        css_status, _, css_bytes = self._request("GET", "/static/styles.css")
        self.assertEqual(css_status, 200)
        css = css_bytes.decode("utf-8")

        self.assertIn("priority-badge--low", css)
        self.assertIn("priority-badge--medium", css)
        self.assertIn("priority-badge--high", css)

        js_status, _, js_bytes = self._request("GET", "/static/app.js")
        self.assertEqual(js_status, 200)
        js = js_bytes.decode("utf-8")

        self.assertIn("priority-badge--", js)

    def test_index_contains_inline_edit_support(self) -> None:
        js_status, _, js_bytes = self._request("GET", "/static/app.js")
        self.assertEqual(js_status, 200)
        js = js_bytes.decode("utf-8")

        self.assertIn("todo-edit-btn", js)
        self.assertIn("todo-edit-input", js)
        self.assertIn("dblclick", js)
        self.assertIn("Escape", js)
        self.assertIn("Enter", js)
        self.assertIn("/api/todos/", js)
        self.assertIn("PATCH", js)

        css_status, _, css_bytes = self._request("GET", "/static/styles.css")
        self.assertEqual(css_status, 200)
        css = css_bytes.decode("utf-8")

        self.assertIn(".todo-edit-btn", css)
        self.assertIn(".todo-edit-input", css)
        self.assertIn(".todo-inline-error", css)

    def test_list_todos_search_query(self) -> None:
        _, milk_one = self._request_json("POST", "/api/todos", payload={"title": "Buy Milk"})
        _, walk_dog = self._request_json("POST", "/api/todos", payload={"title": "Walk dog"})
        _, milk_two = self._request_json("POST", "/api/todos", payload={"title": "almond milk"})
        _, percent_item = self._request_json("POST", "/api/todos", payload={"title": "100% effort"})

        status, body = self._request_json("GET", "/api/todos?q=milk")
        self.assertEqual(status, 200)
        self.assertEqual(
            [item["id"] for item in body["items"]],
            [milk_two["id"], milk_one["id"]],
        )

        upper_status, upper_body = self._request_json("GET", "/api/todos?q=MILK")
        self.assertEqual(upper_status, 200)
        self.assertEqual(
            [item["id"] for item in upper_body["items"]],
            [milk_two["id"], milk_one["id"]],
        )

        empty_q_status, empty_q_body = self._request_json("GET", "/api/todos?q=")
        self.assertEqual(empty_q_status, 200)
        self.assertEqual(
            [item["id"] for item in empty_q_body["items"]],
            [percent_item["id"], milk_two["id"], walk_dog["id"], milk_one["id"]],
        )

        blank_q_status, blank_q_body = self._request_json("GET", "/api/todos?q=%20%20")
        self.assertEqual(blank_q_status, 200)
        self.assertEqual(
            [item["id"] for item in blank_q_body["items"]],
            [percent_item["id"], milk_two["id"], walk_dog["id"], milk_one["id"]],
        )

        none_status, none_body = self._request_json("GET", "/api/todos?q=nonexistent")
        self.assertEqual(none_status, 200)
        self.assertEqual(none_body, {"items": []})

        pct_status, pct_body = self._request_json("GET", "/api/todos?q=%25")
        self.assertEqual(pct_status, 200)
        self.assertEqual([item["id"] for item in pct_body["items"]], [percent_item["id"]])

    def test_list_todos_search_query_edge_cases(self) -> None:
        empty_status, empty_body = self._request_json("GET", "/api/todos?q=milk")
        self.assertEqual(empty_status, 200)
        self.assertEqual(empty_body, {"items": []})

        _, milk = self._request_json("POST", "/api/todos", payload={"title": "Buy Milk"})
        _, underscore = self._request_json("POST", "/api/todos", payload={"title": "snake_case"})
        _, space = self._request_json("POST", "/api/todos", payload={"title": "snake case"})

        trimmed_status, trimmed_body = self._request_json("GET", "/api/todos?q=%20milk%20")
        self.assertEqual(trimmed_status, 200)
        self.assertEqual([item["id"] for item in trimmed_body["items"]], [milk["id"]])

        underscore_status, underscore_body = self._request_json("GET", "/api/todos?q=_")
        self.assertEqual(underscore_status, 200)
        self.assertEqual(
            [item["id"] for item in underscore_body["items"]],
            [underscore["id"]],
        )

        case_status, case_body = self._request_json("GET", "/api/todos?q=case")
        self.assertEqual(case_status, 200)
        self.assertEqual(
            [item["id"] for item in case_body["items"]],
            [space["id"], underscore["id"]],
        )

    def test_priority_validation_accepts_valid_values_and_rejects_invalid(self) -> None:
        expected_error = {"error": "priority must be one of: low, medium, high"}

        created_ids = []
        for priority in ("low", "medium", "high"):
            status, created = self._request_json(
                "POST",
                "/api/todos",
                payload={"title": f"Task {priority}", "priority": priority},
            )
            self.assertEqual(status, 201)
            self.assertEqual(created["priority"], priority)
            created_ids.append(created["id"])

        for invalid_priority in ("urgent", " medium ", True):
            status, body = self._request_json(
                "POST",
                "/api/todos",
                payload={"title": "Invalid task", "priority": invalid_priority},
            )
            self.assertEqual(status, 400)
            self.assertEqual(body, expected_error)

        _, list_after_post = self._request_json("GET", "/api/todos")
        self.assertEqual(len(list_after_post["items"]), 3)

        target_id = created_ids[0]
        for invalid_priority in ("urgent", " high ", False):
            status, body = self._request_json(
                "PATCH",
                f"/api/todos/{target_id}",
                payload={"priority": invalid_priority},
            )
            self.assertEqual(status, 400)
            self.assertEqual(body, expected_error)

        _, list_after_patch = self._request_json("GET", "/api/todos")
        target_item = next(
            item for item in list_after_patch["items"] if item["id"] == target_id
        )
        self.assertEqual(target_item["priority"], "low")
        self.assertEqual(target_item["title"], "Task low")

    def test_post_validation_errors(self) -> None:
        for payload, raw_body in (
            (None, None),
            (None, b""),
            (None, b"{not-json"),
            (None, b"[]"),
            (["not", "an", "object"], None),
        ):
            status, data = self._request_json(
                "POST",
                "/api/todos",
                payload=payload,
                raw_body=raw_body,
            )
            self.assertEqual(status, 400)
            self.assertEqual(data, {"error": "invalid json"})

        for bad_payload in ({}, {"title": 123}, {"title": "   "}):
            status, data = self._request_json("POST", "/api/todos", bad_payload)
            self.assertEqual(status, 400)
            self.assertEqual(data, {"error": "title is required"})

        for bad_priority in ("urgent", "HIGH", "", None, 1, ["low"]):
            status, data = self._request_json(
                "POST",
                "/api/todos",
                {"title": "Valid", "priority": bad_priority},
            )
            self.assertEqual(status, 400)
            self.assertEqual(
                data,
                {"error": "priority must be one of: low, medium, high"},
            )

    def test_patch_and_delete_error_responses(self) -> None:
        status, created = self._request_json("POST", "/api/todos", {"title": "Existing"})
        self.assertEqual(status, 201)
        todo_id = created["id"]

        for method in ("PATCH", "DELETE"):
            for bad_id in ("abc", "0", "-1", "-5"):
                status, data = self._request_json(
                    method,
                    f"/api/todos/{bad_id}",
                    {"completed": True} if method == "PATCH" else None,
                )
                self.assertEqual(status, 400)
                self.assertEqual(data, {"error": "invalid todo id"})

            for missing_path in (
                "/api/todos/999999",
                "/api/todos",
                "/api/todos/",
                "/api/todos/1/extra",
            ):
                status, data = self._request_json(
                    method,
                    missing_path,
                    {"completed": True} if method == "PATCH" else None,
                )
                self.assertEqual(status, 404)
                self.assertEqual(data, {"error": "not found"})

        for payload, raw_body in (
            (None, None),
            (None, b""),
            (None, b"{invalid"),
            (None, b"[]"),
        ):
            status, data = self._request_json(
                "PATCH",
                f"/api/todos/{todo_id}",
                payload=payload,
                raw_body=raw_body,
            )
            self.assertEqual(status, 400)
            self.assertEqual(data, {"error": "invalid json"})

        status, data = self._request_json("PATCH", f"/api/todos/{todo_id}", {})
        self.assertEqual(status, 400)
        self.assertEqual(
            data,
            {"error": "at least one of title, completed, or priority is required"},
        )

        for bad_completed in ("yes", "true", 1):
            status, data = self._request_json(
                "PATCH",
                f"/api/todos/{todo_id}",
                {"completed": bad_completed},
            )
            self.assertEqual(status, 400)
            self.assertEqual(data, {"error": "completed must be a boolean"})

        for bad_title in ("", "   ", 42):
            status, data = self._request_json(
                "PATCH",
                f"/api/todos/{todo_id}",
                {"title": bad_title},
            )
            self.assertEqual(status, 400)
            self.assertEqual(data, {"error": "title is required"})

        for bad_priority in ("urgent", "LOW", "", None, 2, ["high"]):
            status, data = self._request_json(
                "PATCH",
                f"/api/todos/{todo_id}",
                {"priority": bad_priority},
            )
            self.assertEqual(status, 400)
            self.assertEqual(
                data,
                {"error": "priority must be one of: low, medium, high"},
            )

        self.assertIsNone(app._INT_ID_RE.fullmatch("\u0661"))

    def test_migrates_existing_todos_table_without_priority_column(self) -> None:
        conn = sqlite3.connect(str(self._db_path))
        try:
            conn.execute(
                """
                CREATE TABLE todos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    completed INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO todos (title, completed, created_at) VALUES (?, ?, ?)",
                ("Legacy item", 0, "2026-01-01T00:00:00+00:00"),
            )
            conn.commit()
        finally:
            conn.close()

        list_status, list_body = self._request_json("GET", "/api/todos")
        self.assertEqual(list_status, 200)
        self.assertEqual(len(list_body["items"]), 1)
        legacy = list_body["items"][0]
        self.assertEqual(legacy["title"], "Legacy item")
        self.assertEqual(legacy["priority"], "medium")

        create_status, created = self._request_json(
            "POST",
            "/api/todos",
            payload={"title": "New high item", "priority": "high"},
        )
        self.assertEqual(create_status, 201)
        self.assertEqual(created["priority"], "high")

        patch_status, patched = self._request_json(
            "PATCH",
            f"/api/todos/{legacy['id']}",
            payload={"priority": "low"},
        )
        self.assertEqual(patch_status, 200)
        self.assertEqual(patched["priority"], "low")


if __name__ == "__main__":
    unittest.main()
