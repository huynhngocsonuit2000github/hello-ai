"""Integration tests for the Todo HTTP server, static assets, and CRUD APIs."""

import http.client
import json
import os
from pathlib import Path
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
    """Exercise TodoHTTPServer static assets, CRUD APIs, and error handling."""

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

    def test_post_validation_errors(self) -> None:
        for payload, raw_body in (
            (None, None),
            (None, b""),
            (None, b"{not-json"),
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
        self.assertEqual(data, {"error": "title or completed is required"})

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

        self.assertIsNone(app._INT_ID_RE.fullmatch("\u0661"))


if __name__ == "__main__":
    unittest.main()
