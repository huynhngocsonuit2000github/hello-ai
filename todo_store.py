"""Lightweight SQLite persistence layer for Todo items."""

from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

DEFAULT_DB_PATH = "todos.db"
DB_PATH_ENV_VAR = "TODO_DB_PATH"

_SQLITE_INT_MIN = -(2**63)
_SQLITE_INT_MAX = 2**63 - 1

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0,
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
        conn.execute(_CREATE_TABLE_SQL)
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
        "created_at": str(row["created_at"]),
    }


def _is_valid_todo_id(todo_id: Any) -> bool:
    """Return True if todo_id is an integer within SQLite 64-bit signed range."""
    return (
        isinstance(todo_id, int)
        and not isinstance(todo_id, bool)
        and _SQLITE_INT_MIN <= todo_id <= _SQLITE_INT_MAX
    )


def list_todos() -> List[Dict[str, Any]]:
    """Return all Todo items ordered by id as a list of plain dictionaries."""
    with closing(_get_connection()) as conn:
        rows = conn.execute(
            "SELECT id, title, completed, created_at FROM todos ORDER BY id ASC"
        ).fetchall()
    return [_row_to_dict(row) for row in rows]


def create_todo(title: str) -> Dict[str, Any]:
    """Insert a new Todo item and return it as a plain dictionary."""
    created_at = datetime.now(timezone.utc).isoformat()
    with closing(_get_connection()) as conn:
        with conn:
            cursor = conn.execute(
                "INSERT INTO todos (title, completed, created_at) VALUES (?, 0, ?)",
                (title, created_at),
            )
            todo_id = cursor.lastrowid
        row = conn.execute(
            "SELECT id, title, completed, created_at FROM todos WHERE id = ?",
            (todo_id,),
        ).fetchone()
    return _row_to_dict(row)


def update_todo(
    todo_id: int,
    title: Optional[str] = None,
    completed: Optional[bool] = None,
) -> Optional[Dict[str, Any]]:
    """Update a Todo item's title and/or completed state, or return None if missing."""
    if not _is_valid_todo_id(todo_id):
        return None

    fields: List[str] = []
    params: List[Any] = []
    if title is not None:
        fields.append("title = ?")
        params.append(title)
    if completed is not None:
        fields.append("completed = ?")
        params.append(1 if completed else 0)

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
            "SELECT id, title, completed, created_at FROM todos WHERE id = ?",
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
