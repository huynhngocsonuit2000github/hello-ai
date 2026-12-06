"""Lightweight SQLite persistence layer for Todo items."""

from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import threading
from typing import Any, Dict, List, Optional

DEFAULT_DB_PATH = "todos.db"
DB_PATH_ENV_VAR = "TODO_DB_PATH"
VALID_PRIORITIES = ("low", "medium", "high")
DEFAULT_PRIORITY = "medium"

_SQLITE_INT_MIN = -(2**63)
_SQLITE_INT_MAX = 2**63 - 1
_SCHEMA_LOCK = threading.Lock()

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0,
    priority TEXT NOT NULL DEFAULT 'medium',
    created_at TEXT NOT NULL
)
"""


def _get_db_path() -> Path:
    """Resolve the SQLite database path from TODO_DB_PATH or default to todos.db."""
    raw_path = os.environ.get(DB_PATH_ENV_VAR, "").strip()
    return Path(raw_path) if raw_path else Path(DEFAULT_DB_PATH)


def _get_connection() -> sqlite3.Connection:
    """Open a SQLite connection and ensure the todos table exists."""
    db_path = _get_db_path()
    if str(db_path) != ":memory:" and db_path.parent != Path("."):
        db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path))
    try:
        conn.row_factory = sqlite3.Row
        with _SCHEMA_LOCK:
            conn.execute(_CREATE_TABLE_SQL)
            columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(todos)").fetchall()
            }
            if "priority" not in columns:
                try:
                    conn.execute(
                        "ALTER TABLE todos ADD COLUMN priority TEXT NOT NULL DEFAULT 'medium'"
                    )
                except sqlite3.OperationalError:
                    columns = {
                        row["name"]
                        for row in conn.execute("PRAGMA table_info(todos)").fetchall()
                    }
                    if "priority" not in columns:
                        raise
            conn.commit()
    except Exception:
        conn.close()
        raise
    return conn


def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    """Convert a SQLite row into a plain Todo dictionary."""
    return {
        "id": int(row["id"]),
        "title": str(row["title"]),
        "completed": bool(row["completed"]),
        "priority": str(row["priority"]),
        "created_at": str(row["created_at"]),
    }


def _is_valid_todo_id(todo_id: Any) -> bool:
    """Return True if todo_id is an integer within SQLite 64-bit signed range."""
    return (
        isinstance(todo_id, int)
        and not isinstance(todo_id, bool)
        and _SQLITE_INT_MIN <= todo_id <= _SQLITE_INT_MAX
    )


def list_todos(query: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return Todo items ordered by id, optionally filtered by title substring."""
    with closing(_get_connection()) as conn:
        rows = conn.execute(
            "SELECT id, title, completed, priority, created_at FROM todos ORDER BY id ASC"
        ).fetchall()
    todos = [_row_to_dict(row) for row in rows]
    if query is None:
        return todos
    normalized_query = query.strip().casefold()
    if not normalized_query:
        return todos
    return [
        todo
        for todo in todos
        if normalized_query in todo["title"].casefold()
    ]


def create_todo(title: str, priority: str = DEFAULT_PRIORITY) -> Dict[str, Any]:
    """Insert a new Todo item and return it as a plain dictionary."""
    if not isinstance(priority, str) or priority not in VALID_PRIORITIES:
        raise ValueError(f"invalid priority: {priority!r}")

    created_at = datetime.now(timezone.utc).isoformat()
    with closing(_get_connection()) as conn:
        with conn:
            cursor = conn.execute(
                "INSERT INTO todos (title, completed, priority, created_at) VALUES (?, 0, ?, ?)",
                (title, priority, created_at),
            )
            todo_id = cursor.lastrowid
        row = conn.execute(
            "SELECT id, title, completed, priority, created_at FROM todos WHERE id = ?",
            (todo_id,),
        ).fetchone()
    return _row_to_dict(row)


def update_todo(
    todo_id: int,
    title: Optional[str] = None,
    completed: Optional[bool] = None,
    priority: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Update a Todo item's title, completed state, and/or priority, or return None if missing."""
    if not _is_valid_todo_id(todo_id):
        return None
    if priority is not None and (
        not isinstance(priority, str) or priority not in VALID_PRIORITIES
    ):
        raise ValueError(f"invalid priority: {priority!r}")

    fields: List[str] = []
    params: List[Any] = []
    if title is not None:
        fields.append("title = ?")
        params.append(title)
    if completed is not None:
        fields.append("completed = ?")
        params.append(1 if completed else 0)
    if priority is not None:
        fields.append("priority = ?")
        params.append(priority)

    with closing(_get_connection()) as conn:
        if fields:
            params.append(todo_id)
            with conn:
                cursor = conn.execute(
                    f"UPDATE todos SET {', '.join(fields)} WHERE id = ?",
                    params,
                )
                if cursor.rowcount == 0:
                    return None

        row = conn.execute(
            "SELECT id, title, completed, priority, created_at FROM todos WHERE id = ?",
            (todo_id,),
        ).fetchone()

    return _row_to_dict(row) if row is not None else None


def delete_todo(todo_id: int) -> bool:
    """Delete a Todo item by id, returning True if deleted or False if missing."""
    if not _is_valid_todo_id(todo_id):
        return False

    with closing(_get_connection()) as conn:
        with conn:
            cursor = conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
            return cursor.rowcount > 0


def delete_completed_todos() -> int:
    """Delete all completed Todo items and return the number of deleted rows."""
    with closing(_get_connection()) as conn:
        with conn:
            cursor = conn.execute("DELETE FROM todos WHERE completed != 0")
            return cursor.rowcount


def toggle_all_todos() -> int:
    """Set all todos completed if any are active, otherwise active; return updated count."""
    with closing(_get_connection()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        with conn:
            has_active = (
                conn.execute(
                    "SELECT 1 FROM todos WHERE completed = 0 LIMIT 1"
                ).fetchone()
                is not None
            )
            if has_active:
                cursor = conn.execute(
                    "UPDATE todos SET completed = 1 WHERE completed = 0"
                )
            else:
                cursor = conn.execute(
                    "UPDATE todos SET completed = 0 WHERE completed != 0"
                )
            return cursor.rowcount
