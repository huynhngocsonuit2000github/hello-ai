"""Automated HTTP API tests for the Todo application."""

import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from typing import Any, Dict, Optional, Tuple
import unittest
import urllib.error
import urllib.request

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import app
import todo_store


class _QuietTodoRequestHandler(app.TodoRequestHandler):
    """TodoRequestHandler variant that suppresses HTTP request log output."""

    def log_message(self, format: str, *args: Any) -> None:
        return


class TodoApiTests(unittest.TestCase):
    """Integration tests for GET /health and /api/todos endpoints."""

    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp_dir.cleanup)

        self._previous_db_path = os.environ.get(todo_store.DB_PATH_ENV_VAR)
        self._db_path = Path(self._temp_dir.name) / "test_todos.db"
        os.environ[todo_store.DB_PATH_ENV_VAR] = str(self._db_path)
        self.addCleanup(self._restore_db_env)

        self._server = app.TodoHTTPServer(("127.0.0.1", 0), _QuietTodoRequestHandler)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self._thread.start()
        self.addCleanup(self._stop_server)

        host, port = self._server.server_address
        self._base_url = f"http://{host}:{port}"

    def _restore_db_env(self) -> None:
        if self._previous_db_path is None:
            os.environ.pop(todo_store.DB_PATH_ENV_VAR, None)
        else:
            os.environ[todo_store.DB_PATH_ENV_VAR] = self._previous_db_path

    def _stop_server(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    def _request(
        self,
        method: str,
        path: str,
        payload: Any = None,
        raw_body: Optional[bytes] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[int, Dict[str, Any], str]:
        url = f"{self._base_url}{path}"
        req_headers = dict(headers or {})
        data: Optional[bytes] = raw_body
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")

        req = urllib.request.Request(
            url,
            data=data,
            headers=req_headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                body_text = resp.read().decode("utf-8")
                content_type = resp.headers.get("Content-Type", "")
                return resp.status, json.loads(body_text), content_type
        except urllib.error.HTTPError as err:
            try:
                body_text = err.read().decode("utf-8")
                content_type = err.headers.get("Content-Type", "")
                return err.code, json.loads(body_text), content_type
            finally:
                err.close()

    def test_health_endpoint(self) -> None:
        status, body, content_type = self._request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "application/json")
        self.assertEqual(body, {"status": "ok"})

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
        with urllib.request.urlopen(f"{self._base_url}/", timeout=5) as resp:
            status = resp.status
            content_type = resp.headers.get("Content-Type", "")
            html = resp.read().decode("utf-8")

        self.assertEqual(status, 200)
        self.assertEqual(content_type, "text/html; charset=utf-8")
        self.assertIn('id="todo-count"', html)
        self.assertIn("0 items left", html)
        self.assertIn('data-filter="all"', html)
        self.assertIn('data-filter="active"', html)
        self.assertIn('data-filter="completed"', html)
        self.assertIn("filter-btn active", html)

    def test_list_todos_empty_with_temp_db(self) -> None:
        status, body, content_type = self._request("GET", "/api/todos")
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "application/json")
        self.assertEqual(body, {"items": []})
        self.assertTrue(self._db_path.exists())

    def test_create_and_list_todos(self) -> None:
        status1, created1, _ = self._request(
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

        status2, created2, _ = self._request(
            "POST",
            "/api/todos",
            payload={"title": "Write tests", "priority": "high"},
        )
        self.assertEqual(status2, 201)
        self.assertEqual(created2["priority"], "high")
        self.assertGreater(created2["id"], created1["id"])

        list_status, list_body, _ = self._request("GET", "/api/todos")
        self.assertEqual(list_status, 200)
        self.assertEqual(
            [item["id"] for item in list_body["items"]],
            [created2["id"], created1["id"]],
        )
        self.assertEqual(
            [item["priority"] for item in list_body["items"]],
            ["high", "medium"],
        )

    def test_patch_todo_updates_title_and_completed(self) -> None:
        status, created, _ = self._request(
            "POST",
            "/api/todos",
            payload={"title": "Initial task"},
        )
        self.assertEqual(status, 201)
        todo_id = created["id"]

        patch_status, patched, _ = self._request(
            "PATCH",
            f"/api/todos/{todo_id}",
            payload={"completed": True},
        )
        self.assertEqual(patch_status, 200)
        self.assertEqual(patched["id"], todo_id)
        self.assertEqual(patched["title"], "Initial task")
        self.assertIs(patched["completed"], True)
        self.assertEqual(patched["priority"], "medium")

        patch_status2, patched2, _ = self._request(
            "PATCH",
            f"/api/todos/{todo_id}",
            payload={"title": "  Updated task  ", "completed": False, "priority": "high"},
        )
        self.assertEqual(patch_status2, 200)
        self.assertEqual(patched2["title"], "Updated task")
        self.assertIs(patched2["completed"], False)
        self.assertEqual(patched2["priority"], "high")

        patch_status3, patched3, _ = self._request(
            "PATCH",
            f"/api/todos/{todo_id}",
            payload={"priority": "low"},
        )
        self.assertEqual(patch_status3, 200)
        self.assertEqual(patched3["title"], "Updated task")
        self.assertIs(patched3["completed"], False)
        self.assertEqual(patched3["priority"], "low")

        _, list_body, _ = self._request("GET", "/api/todos")
        self.assertEqual(len(list_body["items"]), 1)
        self.assertEqual(list_body["items"][0]["title"], "Updated task")
        self.assertIs(list_body["items"][0]["completed"], False)
        self.assertEqual(list_body["items"][0]["priority"], "low")

    def _assert_stats(self, total: int, active: int, completed: int) -> None:
        status, body, content_type = self._request("GET", "/api/todos/stats")
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "application/json")
        self.assertEqual(
            body,
            {"total": total, "active": active, "completed": completed},
        )

    def test_todo_stats_empty_with_temp_db(self) -> None:
        self._assert_stats(0, 0, 0)
        self.assertTrue(self._db_path.exists())

    def test_todo_stats_tracks_create_toggle_and_delete(self) -> None:
        status1, first, _ = self._request(
            "POST",
            "/api/todos",
            payload={"title": "First task"},
        )
        self.assertEqual(status1, 201)
        self._assert_stats(1, 1, 0)

        status2, second, _ = self._request(
            "POST",
            "/api/todos",
            payload={"title": "Second task"},
        )
        self.assertEqual(status2, 201)
        self._assert_stats(2, 2, 0)

        patch_status1, _, _ = self._request(
            "PATCH",
            f"/api/todos/{first['id']}",
            payload={"completed": True},
        )
        self.assertEqual(patch_status1, 200)
        self._assert_stats(2, 1, 1)

        patch_status2, _, _ = self._request(
            "PATCH",
            f"/api/todos/{second['id']}",
            payload={"completed": True},
        )
        self.assertEqual(patch_status2, 200)
        self._assert_stats(2, 0, 2)

        patch_status3, _, _ = self._request(
            "PATCH",
            f"/api/todos/{first['id']}",
            payload={"completed": False},
        )
        self.assertEqual(patch_status3, 200)
        self._assert_stats(2, 1, 1)

        del_status1, _, _ = self._request(
            "DELETE",
            f"/api/todos/{second['id']}",
        )
        self.assertEqual(del_status1, 200)
        self._assert_stats(1, 1, 0)

        del_status2, _, _ = self._request(
            "DELETE",
            f"/api/todos/{first['id']}",
        )
        self.assertEqual(del_status2, 200)
        self._assert_stats(0, 0, 0)

    def test_delete_todo(self) -> None:
        _, first, _ = self._request("POST", "/api/todos", payload={"title": "First"})
        _, second, _ = self._request("POST", "/api/todos", payload={"title": "Second"})

        del_status, del_body, _ = self._request(
            "DELETE",
            f"/api/todos/{first['id']}",
        )
        self.assertEqual(del_status, 200)
        self.assertEqual(del_body, {"deleted": True, "id": first["id"]})

        _, list_body, _ = self._request("GET", "/api/todos")
        self.assertEqual([item["id"] for item in list_body["items"]], [second["id"]])

        repeat_status, repeat_body, _ = self._request(
            "DELETE",
            f"/api/todos/{first['id']}",
        )
        self.assertEqual(repeat_status, 404)
        self.assertEqual(repeat_body, {"error": "not found"})

    def test_delete_completed_todos(self) -> None:
        empty_status, empty_body, empty_ct = self._request(
            "DELETE",
            "/api/todos/completed",
        )
        self.assertEqual(empty_status, 200)
        self.assertEqual(empty_ct, "application/json")
        self.assertEqual(empty_body, {"deleted": 0})

        _, active, _ = self._request("POST", "/api/todos", payload={"title": "Active"})
        _, done_one, _ = self._request("POST", "/api/todos", payload={"title": "Done 1"})
        _, done_two, _ = self._request("POST", "/api/todos", payload={"title": "Done 2"})

        no_completed_status, no_completed_body, _ = self._request(
            "DELETE",
            "/api/todos/completed",
        )
        self.assertEqual(no_completed_status, 200)
        self.assertEqual(no_completed_body, {"deleted": 0})

        self._request(
            "PATCH",
            f"/api/todos/{done_one['id']}",
            payload={"completed": True},
        )
        self._request(
            "PATCH",
            f"/api/todos/{done_two['id']}",
            payload={"completed": True},
        )

        del_status, del_body, del_ct = self._request(
            "DELETE",
            "/api/todos/completed",
        )
        self.assertEqual(del_status, 200)
        self.assertEqual(del_ct, "application/json")
        self.assertEqual(del_body, {"deleted": 2})

        _, list_body, _ = self._request("GET", "/api/todos")
        self.assertEqual([item["id"] for item in list_body["items"]], [active["id"]])
        self.assertIs(list_body["items"][0]["completed"], False)

        again_status, again_body, _ = self._request(
            "DELETE",
            "/api/todos/completed",
        )
        self.assertEqual(again_status, 200)
        self.assertEqual(again_body, {"deleted": 0})

    def test_todo_stats_updates_after_clear_completed(self) -> None:
        _, active, _ = self._request("POST", "/api/todos", payload={"title": "Keep active"})
        _, done_one, _ = self._request("POST", "/api/todos", payload={"title": "Done one"})
        _, done_two, _ = self._request("POST", "/api/todos", payload={"title": "Done two"})

        self._request("PATCH", f"/api/todos/{done_one['id']}", payload={"completed": True})
        self._request("PATCH", f"/api/todos/{done_two['id']}", payload={"completed": True})
        self._assert_stats(3, 1, 2)

        del_status, del_body, _ = self._request("DELETE", "/api/todos/completed")
        self.assertEqual(del_status, 200)
        self.assertEqual(del_body, {"deleted": 2})
        self._assert_stats(1, 1, 0)

        self._request("PATCH", f"/api/todos/{active['id']}", payload={"completed": True})
        self._assert_stats(1, 0, 1)

        del_all_status, del_all_body, _ = self._request("DELETE", "/api/todos/completed")
        self.assertEqual(del_all_status, 200)
        self.assertEqual(del_all_body, {"deleted": 1})
        self._assert_stats(0, 0, 0)

        _, list_body, _ = self._request("GET", "/api/todos")
        self.assertEqual(list_body, {"items": []})

    def test_index_contains_clear_completed_button(self) -> None:
        with urllib.request.urlopen(f"{self._base_url}/", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")

        self.assertIn("Clear completed", html)
        self.assertIn("/api/todos/completed", html)

    def test_index_contains_search_input(self) -> None:
        with urllib.request.urlopen(f"{self._base_url}/", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")

        self.assertIn('id="todo-search-input"', html)
        self.assertIn("/api/todos?q=", html)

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
        empty_status, empty_body, empty_ct = self._request(
            "POST",
            "/api/todos/toggle-all",
        )
        self.assertEqual(empty_status, 200)
        self.assertEqual(empty_ct, "application/json")
        self.assertEqual(empty_body, {"updated": 0})

        _, first, _ = self._request("POST", "/api/todos", payload={"title": "First"})
        _, second, _ = self._request("POST", "/api/todos", payload={"title": "Second"})

        status1, body1, ct1 = self._request("POST", "/api/todos/toggle-all")
        self.assertEqual(status1, 200)
        self.assertEqual(ct1, "application/json")
        self.assertEqual(body1, {"updated": 2})

        _, list1, _ = self._request("GET", "/api/todos")
        self.assertTrue(all(item["completed"] is True for item in list1["items"]))
        self._assert_stats(2, 0, 2)

        status2, body2, _ = self._request("POST", "/api/todos/toggle-all")
        self.assertEqual(status2, 200)
        self.assertEqual(body2, {"updated": 2})

        _, list2, _ = self._request("GET", "/api/todos")
        self.assertTrue(all(item["completed"] is False for item in list2["items"]))
        self._assert_stats(2, 2, 0)

        self._request(
            "PATCH",
            f"/api/todos/{first['id']}",
            payload={"completed": True},
        )
        status3, body3, _ = self._request("POST", "/api/todos/toggle-all")
        self.assertEqual(status3, 200)
        self.assertEqual(body3, {"updated": 1})

        _, list3, _ = self._request("GET", "/api/todos")
        self.assertEqual(
            {item["id"]: item["completed"] for item in list3["items"]},
            {first["id"]: True, second["id"]: True},
        )
        self._assert_stats(2, 0, 2)

    def test_toggle_all_preserves_priorities_and_titles(self) -> None:
        _, low_item, _ = self._request(
            "POST",
            "/api/todos",
            payload={"title": "Low task", "priority": "low"},
        )
        _, med_item, _ = self._request(
            "POST",
            "/api/todos",
            payload={"title": "Medium task", "priority": "medium"},
        )
        _, high_item, _ = self._request(
            "POST",
            "/api/todos",
            payload={"title": "High task", "priority": "high"},
        )

        status1, body1, _ = self._request("POST", "/api/todos/toggle-all")
        self.assertEqual(status1, 200)
        self.assertEqual(body1, {"updated": 3})

        _, list1, _ = self._request("GET", "/api/todos")
        by_id1 = {item["id"]: item for item in list1["items"]}
        self.assertEqual(by_id1[low_item["id"]]["priority"], "low")
        self.assertEqual(by_id1[low_item["id"]]["title"], "Low task")
        self.assertIs(by_id1[low_item["id"]]["completed"], True)
        self.assertEqual(by_id1[med_item["id"]]["priority"], "medium")
        self.assertIs(by_id1[med_item["id"]]["completed"], True)
        self.assertEqual(by_id1[high_item["id"]]["priority"], "high")
        self.assertIs(by_id1[high_item["id"]]["completed"], True)

        status2, body2, _ = self._request("POST", "/api/todos/toggle-all")
        self.assertEqual(status2, 200)
        self.assertEqual(body2, {"updated": 3})

        _, list2, _ = self._request("GET", "/api/todos")
        by_id2 = {item["id"]: item for item in list2["items"]}
        self.assertEqual(by_id2[low_item["id"]]["priority"], "low")
        self.assertIs(by_id2[low_item["id"]]["completed"], False)
        self.assertEqual(by_id2[med_item["id"]]["priority"], "medium")
        self.assertIs(by_id2[med_item["id"]]["completed"], False)
        self.assertEqual(by_id2[high_item["id"]]["priority"], "high")
        self.assertIs(by_id2[high_item["id"]]["completed"], False)

    def test_index_contains_toggle_all_button(self) -> None:
        with urllib.request.urlopen(f"{self._base_url}/", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")

        self.assertIn("Toggle all", html)
        self.assertIn("/api/todos/toggle-all", html)

    def test_index_contains_keyboard_shortcuts_and_empty_filter_state(self) -> None:
        with urllib.request.urlopen(f"{self._base_url}/", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")

        self.assertIn('id="todo-search"', html)
        self.assertIn('data-filter="all"', html)
        self.assertIn('data-filter="active"', html)
        self.assertIn('data-filter="completed"', html)
        self.assertIn('id="empty-state"', html)
        self.assertIn('event.key !== "/"', html)
        self.assertIn('event.key === "Enter"', html)
        self.assertIn("getEmptyStateMessage", html)

    def test_index_contains_priority_selector_and_badges(self) -> None:
        with urllib.request.urlopen(f"{self._base_url}/", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")

        self.assertIn('<select', html)
        self.assertIn('id="todo-priority"', html)
        self.assertIn('<option value="low">Low</option>', html)
        self.assertIn('<option value="medium" selected>Medium</option>', html)
        self.assertIn('<option value="high">High</option>', html)
        self.assertIn("priority-badge--low", html)
        self.assertIn("priority-badge--medium", html)
        self.assertIn("priority-badge--high", html)

    def test_index_contains_inline_edit_support(self) -> None:
        with urllib.request.urlopen(f"{self._base_url}/", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")

        self.assertIn("todo-edit-btn", html)
        self.assertIn("todo-edit-input", html)
        self.assertIn("dblclick", html)
        self.assertIn("Escape", html)
        self.assertIn("Enter", html)
        self.assertIn("/api/todos/", html)
        self.assertIn("PATCH", html)

    def test_list_todos_search_query(self) -> None:
        _, milk_one, _ = self._request("POST", "/api/todos", payload={"title": "Buy Milk"})
        _, walk_dog, _ = self._request("POST", "/api/todos", payload={"title": "Walk dog"})
        _, milk_two, _ = self._request("POST", "/api/todos", payload={"title": "almond milk"})
        _, percent_item, _ = self._request("POST", "/api/todos", payload={"title": "100% effort"})

        status, body, content_type = self._request("GET", "/api/todos?q=milk")
        self.assertEqual(status, 200)
        self.assertEqual(content_type, "application/json")
        self.assertEqual(
            [item["id"] for item in body["items"]],
            [milk_two["id"], milk_one["id"]],
        )

        upper_status, upper_body, _ = self._request("GET", "/api/todos?q=MILK")
        self.assertEqual(upper_status, 200)
        self.assertEqual(
            [item["id"] for item in upper_body["items"]],
            [milk_two["id"], milk_one["id"]],
        )

        empty_q_status, empty_q_body, _ = self._request("GET", "/api/todos?q=")
        self.assertEqual(empty_q_status, 200)
        self.assertEqual(
            [item["id"] for item in empty_q_body["items"]],
            [percent_item["id"], milk_two["id"], walk_dog["id"], milk_one["id"]],
        )

        blank_q_status, blank_q_body, _ = self._request("GET", "/api/todos?q=%20%20")
        self.assertEqual(blank_q_status, 200)
        self.assertEqual(
            [item["id"] for item in blank_q_body["items"]],
            [percent_item["id"], milk_two["id"], walk_dog["id"], milk_one["id"]],
        )

        none_status, none_body, _ = self._request("GET", "/api/todos?q=nonexistent")
        self.assertEqual(none_status, 200)
        self.assertEqual(none_body, {"items": []})

        pct_status, pct_body, _ = self._request("GET", "/api/todos?q=%25")
        self.assertEqual(pct_status, 200)
        self.assertEqual([item["id"] for item in pct_body["items"]], [percent_item["id"]])

    def test_list_todos_search_query_edge_cases(self) -> None:
        empty_status, empty_body, _ = self._request("GET", "/api/todos?q=milk")
        self.assertEqual(empty_status, 200)
        self.assertEqual(empty_body, {"items": []})

        _, milk, _ = self._request("POST", "/api/todos", payload={"title": "Buy Milk"})
        _, underscore, _ = self._request("POST", "/api/todos", payload={"title": "snake_case"})
        _, space, _ = self._request("POST", "/api/todos", payload={"title": "snake case"})

        trimmed_status, trimmed_body, _ = self._request("GET", "/api/todos?q=%20milk%20")
        self.assertEqual(trimmed_status, 200)
        self.assertEqual([item["id"] for item in trimmed_body["items"]], [milk["id"]])

        underscore_status, underscore_body, _ = self._request("GET", "/api/todos?q=_")
        self.assertEqual(underscore_status, 200)
        self.assertEqual(
            [item["id"] for item in underscore_body["items"]],
            [underscore["id"]],
        )

        case_status, case_body, _ = self._request("GET", "/api/todos?q=case")
        self.assertEqual(case_status, 200)
        self.assertEqual(
            [item["id"] for item in case_body["items"]],
            [space["id"], underscore["id"]],
        )

    def test_priority_validation_accepts_valid_values_and_rejects_invalid(self) -> None:
        expected_error = {"error": "priority must be one of: low, medium, high"}

        created_ids = []
        for priority in ("low", "medium", "high"):
            status, created, _ = self._request(
                "POST",
                "/api/todos",
                payload={"title": f"Task {priority}", "priority": priority},
            )
            self.assertEqual(status, 201)
            self.assertEqual(created["priority"], priority)
            created_ids.append(created["id"])

        for invalid_priority in ("urgent", " medium ", True):
            status, body, _ = self._request(
                "POST",
                "/api/todos",
                payload={"title": "Invalid task", "priority": invalid_priority},
            )
            self.assertEqual(status, 400)
            self.assertEqual(body, expected_error)

        _, list_after_post, _ = self._request("GET", "/api/todos")
        self.assertEqual(len(list_after_post["items"]), 3)

        target_id = created_ids[0]
        for invalid_priority in ("urgent", " high ", False):
            status, body, _ = self._request(
                "PATCH",
                f"/api/todos/{target_id}",
                payload={"priority": invalid_priority},
            )
            self.assertEqual(status, 400)
            self.assertEqual(body, expected_error)

        _, list_after_patch, _ = self._request("GET", "/api/todos")
        target_item = next(
            item for item in list_after_patch["items"] if item["id"] == target_id
        )
        self.assertEqual(target_item["priority"], "low")
        self.assertEqual(target_item["title"], "Task low")

    def test_post_todo_400_cases(self) -> None:
        invalid_requests = [
            (None, None),
            (None, b""),
            (None, b"{not valid json"),
            (None, b"[]"),
            ({}, None),
            ({"title": 123}, None),
            ({"title": "   "}, None),
            ({"title": "Valid", "priority": "urgent"}, None),
            ({"title": "Valid", "priority": "HIGH"}, None),
            ({"title": "Valid", "priority": ""}, None),
            ({"title": "Valid", "priority": None}, None),
            ({"title": "Valid", "priority": 1}, None),
            ({"title": "Valid", "priority": ["low"]}, None),
        ]
        for payload, raw_body in invalid_requests:
            status, body, _ = self._request(
                "POST",
                "/api/todos",
                payload=payload,
                raw_body=raw_body,
            )
            self.assertEqual(status, 400)
            self.assertIn("error", body)

    def test_patch_todo_400_and_404_cases(self) -> None:
        _, created, _ = self._request("POST", "/api/todos", payload={"title": "Task"})
        todo_id = created["id"]

        bad_payloads = [
            (None, b""),
            (None, b"{invalid"),
            (None, b"[]"),
            ({}, None),
            ({"title": ""}, None),
            ({"title": "   "}, None),
            ({"title": 42}, None),
            ({"completed": "true"}, None),
            ({"completed": 1}, None),
            ({"priority": "urgent"}, None),
            ({"priority": "LOW"}, None),
            ({"priority": ""}, None),
            ({"priority": None}, None),
            ({"priority": 2}, None),
            ({"priority": ["high"]}, None),
        ]
        for payload, raw_body in bad_payloads:
            status, body, _ = self._request(
                "PATCH",
                f"/api/todos/{todo_id}",
                payload=payload,
                raw_body=raw_body,
            )
            self.assertEqual(status, 400)
            self.assertIn("error", body)

        for bad_id in ("abc", "0", "-5"):
            status, body, _ = self._request(
                "PATCH",
                f"/api/todos/{bad_id}",
                payload={"completed": True},
            )
            self.assertEqual(status, 400)
            self.assertIn("error", body)

        for missing_path in ("/api/todos/999999", "/api/todos", "/api/todos/1/extra"):
            status, body, _ = self._request(
                "PATCH",
                missing_path,
                payload={"completed": True},
            )
            self.assertEqual(status, 404)
            self.assertEqual(body, {"error": "not found"})

    def test_delete_todo_400_and_404_cases(self) -> None:
        for bad_id in ("abc", "0", "-1"):
            status, body, _ = self._request("DELETE", f"/api/todos/{bad_id}")
            self.assertEqual(status, 400)
            self.assertIn("error", body)

        for missing_path in ("/api/todos/999999", "/api/todos", "/api/todos/1/extra"):
            status, body, _ = self._request("DELETE", missing_path)
            self.assertEqual(status, 404)
            self.assertEqual(body, {"error": "not found"})

    def test_unknown_routes_return_404(self) -> None:
        for method, path, payload in (
            ("GET", "/unknown", None),
            ("GET", "/api/todos/1", None),
            ("POST", "/unknown", {"title": "x"}),
            ("POST", "/api/todos/1", {"title": "x"}),
        ):
            status, body, _ = self._request(method, path, payload=payload)
            self.assertEqual(status, 404)
            self.assertEqual(body, {"error": "not found"})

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

        list_status, list_body, _ = self._request("GET", "/api/todos")
        self.assertEqual(list_status, 200)
        self.assertEqual(len(list_body["items"]), 1)
        legacy = list_body["items"][0]
        self.assertEqual(legacy["title"], "Legacy item")
        self.assertEqual(legacy["priority"], "medium")

        create_status, created, _ = self._request(
            "POST",
            "/api/todos",
            payload={"title": "New high item", "priority": "high"},
        )
        self.assertEqual(create_status, 201)
        self.assertEqual(created["priority"], "high")

        patch_status, patched, _ = self._request(
            "PATCH",
            f"/api/todos/{legacy['id']}",
            payload={"priority": "low"},
        )
        self.assertEqual(patch_status, 200)
        self.assertEqual(patched["priority"], "low")


if __name__ == "__main__":
    unittest.main()
