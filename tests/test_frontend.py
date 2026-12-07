"""Structural and behavioral tests for the Todo frontend (index.html + app.js)."""

from html.parser import HTMLParser
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from typing import Dict, List, Optional, Tuple
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import app
import todo_store

_NODE_EXECUTABLE = shutil.which("node")

_FRONTEND_RUNNER_CJS = r"""
"use strict";

const assert = require("assert");
const fs = require("fs");
const http = require("http");
const vm = require("vm");

const port = Number(process.argv[2]);
const appJsPath = process.argv[3];
const appSource = fs.readFileSync(appJsPath, "utf8");
const baseUrl = `http://127.0.0.1:${port}`;

function createElement(tagName, id, ownerRoot) {
  const listeners = new Map();
  let _text = "";
  const children = [];

  const el = {
    tagName: tagName.toUpperCase(),
    id: id || "",
    className: "",
    type: "",
    value: "",
    checked: false,
    disabled: false,
    hidden: false,
    focused: false,
    parentNode: null,
    dataset: {},
    attributes: {},
    children,
    setAttribute(name, value) {
      this.attributes[name] = String(value);
    },
    getAttribute(name) {
      return Object.prototype.hasOwnProperty.call(this.attributes, name)
        ? this.attributes[name]
        : null;
    },
    focus() {
      this.focused = true;
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) {
        listeners.set(type, []);
      }
      listeners.get(type).push(fn);
    },
    async trigger(type, event = {}) {
      const ev = {
        type,
        target: el,
        defaultPrevented: false,
        preventDefault() {
          this.defaultPrevented = true;
        },
        ...event,
      };
      const handlers = listeners.get(type) || [];
      for (const fn of handlers) {
        await fn(ev);
      }
      return ev;
    },
    appendChild(child) {
      if (child.parentNode && Array.isArray(child.parentNode.children)) {
        const idx = child.parentNode.children.indexOf(child);
        if (idx !== -1) {
          child.parentNode.children.splice(idx, 1);
        }
      }
      child.parentNode = el;
      children.push(child);
      return child;
    },
    append(...nodes) {
      for (const node of nodes) {
        el.appendChild(node);
      }
    },
    get isConnected() {
      let cur = el;
      while (cur.parentNode) {
        cur = cur.parentNode;
      }
      return cur === ownerRoot;
    },
    get textContent() {
      if (children.length === 0) {
        return _text;
      }
      return children.map((c) => c.textContent).join("") + _text;
    },
    set textContent(val) {
      for (const child of children) {
        child.parentNode = null;
      }
      children.length = 0;
      _text = val === null || val === undefined ? "" : String(val);
    },
  };

  return el;
}

function createDocument() {
  const root = { parentNode: null, children: [] };
  const docListeners = new Map();
  const byId = new Map();

  function register(tagName, id, hidden = false) {
    const el = createElement(tagName, id, root);
    el.hidden = hidden;
    el.parentNode = root;
    root.children.push(el);
    byId.set(id, el);
    return el;
  }

  const form = register("form", "todo-form");
  const input = register("input", "todo-input");
  const submit = register("button", "todo-submit");
  const statusMessage = register("div", "status-message", true);
  const emptyState = register("p", "empty-state", true);
  const todoList = register("ul", "todo-list");

  return {
    readyState: "loading",
    getElementById(id) {
      return byId.get(id) || null;
    },
    createElement(tagName) {
      return createElement(tagName, "", root);
    },
    addEventListener(type, fn) {
      if (!docListeners.has(type)) {
        docListeners.set(type, []);
      }
      docListeners.get(type).push(fn);
    },
    async trigger(type, event = {}) {
      const handlers = docListeners.get(type) || [];
      for (const fn of handlers) {
        await fn(event);
      }
    },
    elements: { form, input, submit, statusMessage, emptyState, todoList },
  };
}

function httpFetch(url, options = {}) {
  return new Promise((resolve, reject) => {
    const target = new URL(url, baseUrl);
    const method = options.method || "GET";
    const headers = Object.assign({}, options.headers || {});
    const body = options.body !== undefined ? String(options.body) : null;
    if (
      body !== null &&
      headers["Content-Length"] === undefined &&
      headers["content-length"] === undefined
    ) {
      headers["Content-Length"] = Buffer.byteLength(body, "utf8");
    }

    const req = http.request(
      {
        hostname: target.hostname,
        port: target.port,
        path: target.pathname + target.search,
        method,
        headers,
      },
      (res) => {
        const chunks = [];
        res.on("data", (chunk) => chunks.push(chunk));
        res.on("end", () => {
          const textBody = Buffer.concat(chunks).toString("utf8");
          resolve({
            ok: res.statusCode >= 200 && res.statusCode < 300,
            status: res.statusCode,
            async text() {
              return textBody;
            },
          });
        });
      }
    );
    req.on("error", reject);
    if (body !== null) {
      req.write(body);
    }
    req.end();
  });
}

async function mountApp(fetchImpl = httpFetch) {
  const doc = createDocument();
  const sandbox = {
    document: doc,
    fetch: fetchImpl,
    encodeURIComponent,
    Set,
    Promise,
    Error,
    Array,
    Boolean,
    String,
    JSON,
    console,
  };
  vm.runInNewContext(appSource, sandbox, { filename: appJsPath });
  await doc.trigger("DOMContentLoaded");
  return doc;
}

async function main() {
  // 1. Initial empty load
  const doc1 = await mountApp();
  assert.strictEqual(doc1.elements.todoList.children.length, 0);
  assert.strictEqual(doc1.elements.emptyState.hidden, false);
  assert.strictEqual(doc1.elements.statusMessage.hidden, true);

  // 2. Create first item via form submit without reload
  doc1.elements.input.value = "First <task>";
  const ev1 = await doc1.elements.form.trigger("submit");
  assert.strictEqual(ev1.defaultPrevented, true);
  assert.strictEqual(doc1.elements.input.value, "");
  assert.strictEqual(doc1.elements.input.focused, true);
  assert.strictEqual(doc1.elements.emptyState.hidden, true);
  assert.strictEqual(doc1.elements.statusMessage.hidden, true);
  assert.strictEqual(doc1.elements.todoList.children.length, 1);

  const firstItem = doc1.elements.todoList.children[0];
  assert.strictEqual(firstItem.className, "todo-item");
  assert.strictEqual(firstItem.children[0].type, "checkbox");
  assert.strictEqual(firstItem.children[0].checked, false);
  assert.strictEqual(
    firstItem.children[0].getAttribute("aria-label"),
    "Toggle First <task>"
  );
  assert.strictEqual(firstItem.children[1].textContent, "First <task>");
  assert.strictEqual(firstItem.children[2].type, "button");
  assert.strictEqual(firstItem.children[2].textContent, "Delete");
  assert.strictEqual(
    firstItem.children[2].getAttribute("aria-label"),
    "Delete First <task>"
  );

  // 3. Inline error on invalid submit
  doc1.elements.input.value = "   ";
  const evErr = await doc1.elements.form.trigger("submit");
  assert.strictEqual(evErr.defaultPrevented, true);
  assert.strictEqual(doc1.elements.statusMessage.hidden, false);
  assert.strictEqual(
    doc1.elements.statusMessage.className,
    "status-message is-error"
  );
  assert.strictEqual(
    doc1.elements.statusMessage.textContent,
    "title is required"
  );
  assert.strictEqual(doc1.elements.todoList.children.length, 1);

  // 4. Create second item; newest appears first and clears status error
  doc1.elements.input.value = "Second task";
  await doc1.elements.form.trigger("submit");
  assert.strictEqual(doc1.elements.statusMessage.hidden, true);
  assert.strictEqual(doc1.elements.todoList.children.length, 2);
  assert.strictEqual(
    doc1.elements.todoList.children[0].children[1].textContent,
    "Second task"
  );
  assert.strictEqual(
    doc1.elements.todoList.children[1].children[1].textContent,
    "First <task>"
  );

  // 5. Toggle first item and verify persistence across page reload
  const toggleTarget = doc1.elements.todoList.children[1].children[0];
  toggleTarget.checked = true;
  await toggleTarget.trigger("change");
  assert.strictEqual(
    doc1.elements.todoList.children[1].className,
    "todo-item is-completed"
  );
  assert.strictEqual(doc1.elements.todoList.children[1].children[0].checked, true);

  const doc2 = await mountApp();
  assert.strictEqual(doc2.elements.todoList.children.length, 2);
  assert.strictEqual(
    doc2.elements.todoList.children[0].children[1].textContent,
    "Second task"
  );
  assert.strictEqual(doc2.elements.todoList.children[0].children[0].checked, false);
  assert.strictEqual(
    doc2.elements.todoList.children[1].children[1].textContent,
    "First <task>"
  );
  assert.strictEqual(doc2.elements.todoList.children[1].children[0].checked, true);
  assert.strictEqual(
    doc2.elements.todoList.children[1].className,
    "todo-item is-completed"
  );

  // 6. Delete second item and verify persistence across reload
  await doc2.elements.todoList.children[0].children[2].trigger("click");
  assert.strictEqual(doc2.elements.todoList.children.length, 1);
  assert.strictEqual(
    doc2.elements.todoList.children[0].children[1].textContent,
    "First <task>"
  );

  const doc3 = await mountApp();
  assert.strictEqual(doc3.elements.todoList.children.length, 1);
  assert.strictEqual(
    doc3.elements.todoList.children[0].children[1].textContent,
    "First <task>"
  );
  assert.strictEqual(doc3.elements.todoList.children[0].children[0].checked, true);

  // 7. Inline error + state recovery on PATCH and DELETE failures
  const doc4 = await mountApp(async (url, options = {}) => {
    const method = (options.method || "GET").toUpperCase();
    if (method === "PATCH") {
      return {
        ok: false,
        status: 500,
        async text() {
          return JSON.stringify({ error: "patch failed" });
        },
      };
    }
    if (method === "DELETE") {
      throw new Error("network down");
    }
    return httpFetch(url, options);
  });

  const errRow = doc4.elements.todoList.children[0];
  errRow.children[0].checked = false;
  await errRow.children[0].trigger("change");
  assert.strictEqual(errRow.children[0].checked, true);
  assert.strictEqual(errRow.children[0].disabled, false);
  assert.strictEqual(errRow.children[2].disabled, false);
  assert.strictEqual(doc4.elements.statusMessage.hidden, false);
  assert.strictEqual(
    doc4.elements.statusMessage.className,
    "status-message is-error"
  );
  assert.strictEqual(doc4.elements.statusMessage.textContent, "patch failed");

  await errRow.children[2].trigger("click");
  assert.strictEqual(doc4.elements.todoList.children.length, 1);
  assert.strictEqual(errRow.children[0].disabled, false);
  assert.strictEqual(errRow.children[2].disabled, false);
  assert.strictEqual(doc4.elements.statusMessage.hidden, false);
  assert.strictEqual(
    doc4.elements.statusMessage.textContent,
    "Unable to reach the server. Please try again."
  );

  // 8. Inline error when initial GET /api/todos fails
  const doc5 = await mountApp(async () => {
    throw new Error("offline");
  });
  assert.strictEqual(doc5.elements.todoList.children.length, 0);
  assert.strictEqual(doc5.elements.emptyState.hidden, false);
  assert.strictEqual(doc5.elements.statusMessage.hidden, false);
  assert.strictEqual(
    doc5.elements.statusMessage.className,
    "status-message is-error"
  );
  assert.strictEqual(
    doc5.elements.statusMessage.textContent,
    "Unable to reach the server. Please try again."
  );

  // 9. Deleting the last item restores the empty state
  await doc3.elements.todoList.children[0].children[2].trigger("click");
  assert.strictEqual(doc3.elements.todoList.children.length, 0);
  assert.strictEqual(doc3.elements.emptyState.hidden, false);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""


class _ElementRecorder(HTMLParser):
    """Collect HTML elements by id and script tags for contract checks."""

    def __init__(self) -> None:
        super().__init__()
        self.by_id: Dict[str, Tuple[str, Dict[str, Optional[str]]]] = {}
        self.scripts: List[Dict[str, Optional[str]]] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        attr_map = dict(attrs)
        element_id = attr_map.get("id")
        if element_id:
            self.by_id[element_id] = (tag, attr_map)
        if tag == "script":
            self.scripts.append(attr_map)


class TodoFrontendContractTests(unittest.TestCase):
    """Verify static/index.html and static/app.js share expected DOM and API contracts."""

    def test_html_elements_and_app_js_contract(self) -> None:
        html_text = (REPO_ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js_text = (REPO_ROOT / "static" / "app.js").read_text(encoding="utf-8")

        parser = _ElementRecorder()
        parser.feed(html_text)

        expected_ids = {
            "todo-form": "form",
            "todo-input": "input",
            "todo-submit": "button",
            "status-message": "div",
            "empty-state": "p",
            "todo-list": "ul",
        }
        for element_id, expected_tag in expected_ids.items():
            self.assertIn(element_id, parser.by_id)
            tag, _ = parser.by_id[element_id]
            self.assertEqual(tag, expected_tag)
            self.assertIn(f'"{element_id}"', js_text)

        _, status_attrs = parser.by_id["status-message"]
        self.assertEqual(status_attrs.get("role"), "alert")
        self.assertIn("hidden", status_attrs)
        self.assertNotIn("aria-live", status_attrs)

        self.assertTrue(
            any(
                script.get("src") == "/static/app.js" and "defer" in script
                for script in parser.scripts
            )
        )

        for required_token in ("/api/todos", '"POST"', '"PATCH"', '"DELETE"'):
            self.assertIn(required_token, js_text)
        self.assertNotIn("innerHTML", js_text)


@unittest.skipUnless(
    _NODE_EXECUTABLE is not None,
    "Node.js is required to execute static/app.js behavioral tests",
)
class TodoFrontendBehaviorTests(unittest.TestCase):
    """Execute static/app.js against a live TodoHTTPServer and simulated DOM."""

    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self._db_path = str(Path(self._temp_dir.name) / "frontend_todos.db")
        self._env_patch = patch.dict(
            os.environ,
            {todo_store.DB_PATH_ENV_VAR: self._db_path},
        )
        self._env_patch.start()
        self._server = app.TodoHTTPServer(("127.0.0.1", 0), app.TodoRequestHandler)
        self._port = self._server.server_address[1]
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            daemon=True,
        )
        self._thread.start()

    def tearDown(self) -> None:
        if getattr(self, "_server", None) is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if getattr(self, "_thread", None) is not None:
            self._thread.join(timeout=5)
            self._thread = None
        self._env_patch.stop()
        self._temp_dir.cleanup()

    def test_frontend_crud_persistence_and_inline_errors(self) -> None:
        if _NODE_EXECUTABLE is None:
            self.fail("Node.js is required")
        runner_path = Path(self._temp_dir.name) / "frontend_test_runner.cjs"
        runner_path.write_text(_FRONTEND_RUNNER_CJS, encoding="utf-8")

        result = subprocess.run(
            [
                _NODE_EXECUTABLE,
                str(runner_path),
                str(self._port),
                str(REPO_ROOT / "static" / "app.js"),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(
            result.returncode,
            0,
            msg=f"Node frontend test failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}",
        )


if __name__ == "__main__":
    unittest.main()
