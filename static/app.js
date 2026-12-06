(() => {
  const form = document.getElementById("todo-form");
  const input = document.getElementById("todo-input");
  const submitButton = document.getElementById("todo-submit");
  const statusMessage = document.getElementById("status-message");
  const emptyState = document.getElementById("empty-state");
  const todoList = document.getElementById("todo-list");
  const completedCountEl = document.getElementById("completed-count");
  const clearCompletedButton = document.getElementById("clear-completed-btn");

  let todos = [];
  let isSubmitting = false;
  let isClearingCompleted = false;
  const pendingTodoIds = new Set();

  function isValidTodo(value) {
    return (
      Boolean(value) &&
      typeof value === "object" &&
      !Array.isArray(value) &&
      value.id !== undefined &&
      value.id !== null
    );
  }

  function showError(message) {
    statusMessage.textContent = message;
    statusMessage.className = "status-message is-error";
    statusMessage.hidden = false;
  }

  function clearStatus() {
    statusMessage.textContent = "";
    statusMessage.className = "status-message";
    statusMessage.hidden = true;
  }

  async function parseResponseBody(response) {
    const text = await response.text();
    if (!text) {
      return null;
    }
    try {
      return JSON.parse(text);
    } catch {
      return null;
    }
  }

  async function apiRequest(url, options = {}) {
    let response;
    try {
      response = await fetch(url, options);
    } catch {
      throw new Error("Unable to reach the server. Please try again.");
    }

    const data = await parseResponseBody(response);
    if (!response.ok) {
      const serverError =
        data && typeof data.error === "string" && data.error.trim()
          ? data.error.trim()
          : `Request failed with status ${response.status}`;
      throw new Error(serverError);
    }

    return data;
  }

  function createTodoElement(todo) {
    const titleText = typeof todo.title === "string" ? todo.title : "";
    const isPending = pendingTodoIds.has(todo.id);

    const item = document.createElement("li");
    item.className = todo.completed ? "todo-item is-completed" : "todo-item";
    item.dataset.todoId = String(todo.id);

    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.className = "todo-checkbox";
    checkbox.checked = Boolean(todo.completed);
    checkbox.disabled = isPending;
    checkbox.setAttribute("aria-label", `Toggle ${titleText}`);

    const title = document.createElement("span");
    title.className = "todo-title";
    title.textContent = titleText;

    const deleteButton = document.createElement("button");
    deleteButton.type = "button";
    deleteButton.className = "todo-delete";
    deleteButton.textContent = "Delete";
    deleteButton.disabled = isPending;
    deleteButton.setAttribute("aria-label", `Delete ${titleText}`);

    checkbox.addEventListener("change", async () => {
      if (pendingTodoIds.has(todo.id)) {
        checkbox.checked = Boolean(todo.completed);
        return;
      }

      const nextCompleted = checkbox.checked;
      pendingTodoIds.add(todo.id);
      checkbox.disabled = true;
      deleteButton.disabled = true;
      clearStatus();

      try {
        const updated = await apiRequest(
          `/api/todos/${encodeURIComponent(todo.id)}`,
          {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ completed: nextCompleted }),
          }
        );

        todos = todos.map((entry) =>
          entry.id === todo.id
            ? isValidTodo(updated)
              ? updated
              : { ...entry, completed: nextCompleted }
            : entry
        );
        pendingTodoIds.delete(todo.id);
        renderTodos();
      } catch (err) {
        pendingTodoIds.delete(todo.id);
        if (checkbox.isConnected) {
          checkbox.checked = !nextCompleted;
          checkbox.disabled = false;
          deleteButton.disabled = false;
        } else {
          renderTodos();
        }
        showError(err.message || "Failed to update todo.");
      }
    });

    deleteButton.addEventListener("click", async () => {
      if (pendingTodoIds.has(todo.id)) {
        return;
      }

      pendingTodoIds.add(todo.id);
      checkbox.disabled = true;
      deleteButton.disabled = true;
      clearStatus();

      try {
        await apiRequest(`/api/todos/${encodeURIComponent(todo.id)}`, {
          method: "DELETE",
        });

        todos = todos.filter((entry) => entry.id !== todo.id);
        pendingTodoIds.delete(todo.id);
        renderTodos();
      } catch (err) {
        pendingTodoIds.delete(todo.id);
        if (deleteButton.isConnected) {
          checkbox.disabled = false;
          deleteButton.disabled = false;
        } else {
          renderTodos();
        }
        showError(err.message || "Failed to delete todo.");
      }
    });

    item.append(checkbox, title, deleteButton);
    return item;
  }

  function updateCompletedSummary() {
    let completedCount = 0;
    for (const todo of todos) {
      if (todo && todo.completed) {
        completedCount += 1;
      }
    }
    if (completedCountEl) {
      completedCountEl.textContent = `${completedCount} completed`;
    }
    if (clearCompletedButton) {
      clearCompletedButton.disabled = isClearingCompleted || completedCount === 0;
    }
  }

  function renderTodos() {
    todoList.textContent = "";
    emptyState.hidden = todos.length > 0;

    for (const todo of todos) {
      todoList.appendChild(createTodoElement(todo));
    }
    updateCompletedSummary();
  }

  async function loadTodos() {
    clearStatus();
    try {
      const data = await apiRequest("/api/todos");
      todos = Array.isArray(data)
        ? data
        : data && Array.isArray(data.items)
        ? data.items
        : [];
      renderTodos();
    } catch (err) {
      todos = [];
      renderTodos();
      showError(err.message || "Failed to load todos.");
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (isSubmitting) {
      return;
    }

    clearStatus();

    const title = input.value;
    isSubmitting = true;
    submitButton.disabled = true;

    try {
      const created = await apiRequest("/api/todos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title }),
      });

      if (isValidTodo(created)) {
        todos = [created, ...todos.filter((entry) => entry.id !== created.id)];
        renderTodos();
      } else {
        await loadTodos();
      }

      input.value = "";
      input.focus();
    } catch (err) {
      showError(err.message || "Failed to create todo.");
    } finally {
      isSubmitting = false;
      submitButton.disabled = false;
    }
  });

  if (clearCompletedButton) {
    clearCompletedButton.addEventListener("click", async () => {
      if (isClearingCompleted || clearCompletedButton.disabled) {
        return;
      }

      isClearingCompleted = true;
      clearCompletedButton.disabled = true;
      clearStatus();

      try {
        await apiRequest("/api/todos/completed", {
          method: "DELETE",
          headers: { Accept: "application/json" },
        });
        todos = todos.filter((entry) => !entry.completed);
        renderTodos();
      } catch (err) {
        showError(
          err instanceof Error && err.message
            ? err.message
            : "Failed to clear completed todos."
        );
      } finally {
        isClearingCompleted = false;
        updateCompletedSummary();
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", loadTodos);
  } else {
    loadTodos();
  }
})();
