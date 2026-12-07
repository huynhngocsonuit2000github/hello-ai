"""Unit tests for the SQLite Todo persistence layer."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import todo_store


class TodoStoreTests(unittest.TestCase):
    """Verify CRUD operations and edge cases in todo_store."""

    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self._db_path = str(Path(self._temp_dir.name) / "nested" / "test_todos.db")
        self._env_patch = patch.dict(
            os.environ,
            {todo_store.DB_PATH_ENV_VAR: self._db_path},
        )
        self._env_patch.start()

    def tearDown(self) -> None:
        self._env_patch.stop()
        self._temp_dir.cleanup()

    def test_list_todos_starts_empty(self) -> None:
        self.assertEqual(todo_store.list_todos(), [])

    def test_create_and_list_todos(self) -> None:
        first = todo_store.create_todo("Write tests")
        second = todo_store.create_todo("Verify API")

        self.assertEqual(first["title"], "Write tests")
        self.assertFalse(first["completed"])
        self.assertIsInstance(first["id"], int)
        self.assertTrue(first["created_at"])

        items = todo_store.list_todos()
        self.assertEqual(items, [first, second])

    def test_update_todo_fields_and_missing_ids(self) -> None:
        created = todo_store.create_todo("Initial")

        updated_completed = todo_store.update_todo(created["id"], completed=True)
        self.assertIsNotNone(updated_completed)
        self.assertTrue(updated_completed["completed"])
        self.assertEqual(updated_completed["title"], "Initial")

        updated_title = todo_store.update_todo(created["id"], title="Updated")
        self.assertIsNotNone(updated_title)
        self.assertEqual(updated_title["title"], "Updated")
        self.assertTrue(updated_title["completed"])

        self.assertIsNone(todo_store.update_todo(999999, completed=False))
        self.assertIsNone(todo_store.update_todo(True, completed=False))  # type: ignore[arg-type]
        self.assertIsNone(todo_store.update_todo(2**63, completed=False))

    def test_delete_todo_and_missing_ids(self) -> None:
        created = todo_store.create_todo("Delete me")

        self.assertTrue(todo_store.delete_todo(created["id"]))
        self.assertFalse(todo_store.delete_todo(created["id"]))
        self.assertEqual(todo_store.list_todos(), [])

        self.assertFalse(todo_store.delete_todo(False))  # type: ignore[arg-type]
        self.assertFalse(todo_store.delete_todo(-(2**63) - 1))


if __name__ == "__main__":
    unittest.main()
