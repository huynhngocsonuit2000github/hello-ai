# hello-ai

Minimal Todo HTTP API application built with the Python standard library and SQLite.

## Requirements

- Python 3 (standard library only; no external dependencies)

## Running the Application

Start the server on port `8080`:

```bash
python app.py
```

By default, the server listens on `0.0.0.0:8080` and stores data in `todos.db` in the current working directory. You can override the SQLite database path with the `TODO_DB_PATH` environment variable:

```bash
TODO_DB_PATH=/tmp/todos.db python app.py
```

### Endpoints

- `GET /health` — returns `200` with `{"status":"ok"}`
- `GET /ping` — returns `200` with `{"pong":true}`
- `GET /version` — returns `200` with `{"version":"1.0.0"}`
- `GET /api/todos` — returns `200` with `{"items":[...]}` ordered newest first
- `GET /api/todos/stats` — returns `200` with `{"total":N,"active":A,"completed":C}`
- `POST /api/todos` — creates a todo from `{"title": "..."}` and returns `201`
- `POST /api/todos/toggle-all` — marks all todos completed if any are active, otherwise active, and returns `200`
- `PATCH /api/todos/<id>` — updates `title` and/or `completed` and returns `200`
- `DELETE /api/todos/completed` — deletes all completed todos and returns `200`
- `DELETE /api/todos/<id>` — deletes a todo by id and returns `200`

## Running Tests

Run the automated test suite using `unittest`:

```bash
python -m unittest discover -s tests
```

The tests in `tests/test_app.py` use `unittest`, `urllib.request`, and a temporary SQLite database via `TODO_DB_PATH`.
