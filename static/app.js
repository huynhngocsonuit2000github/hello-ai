(() => {
  const form = document.getElementById("todo-form");
  const input = document.getElementById("todo-input");
  const prioritySelect = document.getElementById("todo-priority");
  const submitButton = document.getElementById("todo-submit");
  const searchInput =
    document.getElementById("todo-search-input") ||
    document.getElementById("todo-search");
  const filterButtons = Array.from(document.querySelectorAll(".filter-btn"));
  const statusMessage = document.getElementById("status-message");
  const todoCountEl = document.getElementById("todo-count");
  const emptyState = document.getElementById("empty-state");
  const todoList = document.getElementById("todo-list");
  const completedCountEl = document.getElementById("completed-count");
  const toggleAllButton = document.getElementById("toggle-all-btn");
  const clearCompletedButton = document.getElementById("clear-completed-btn");

  const PRIORITY_LABELS = {
    low: "Low",
    medium: "Medium",
    high: "High",
  };

  let todos = [];
  let activeFilter = "all";
  let totalTodoCount = 0;
  let completedTodoCount = 0;
  let activeLoadId = 0;
  let activeLoadController = null;
  let lastQuery = "";
  let isSubmitting = false;
  let isTogglingAll = false;
  let isClearingCompleted = false;
  const pendingTodoIds = new Set();

  function normalizePriority(rawPriority) {
    return Object.prototype.hasOwnProperty.call(PRIORITY_LABELS, rawPriority)
      ? rawPriority
      : "medium";
  }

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

  function isEditableTarget(target) {
    if (!target || typeof target.tagName !== "string") {
      return false;
    }
    if (target.isContentEditable) {
      return true;
    }
    const tagName = target.tagName.toUpperCase();
    if (tagName === "TEXTAREA" || tagName === "SELECT") {
      return true;
    }
    if (tagName === "INPUT") {
      const type = (target.getAttribute("type") || "text").toLowerCase();
      return (
        type !== "checkbox" &&
        type !== "radio" &&
        type !== "button" &&
        type !== "submit" &&
        type !== "reset"
      );
    }
    return (
      typeof target.closest === "function" &&
      Boolean(target.closest("[contenteditable=''], [contenteditable='true']"))
    );
  }

  function getFilteredTodos(items) {
    const query = searchInput ? searchInput.value.trim().toLowerCase() : "";
    return items.filter((todo) => {
      const isCompleted = Boolean(todo && todo.completed);
      if (activeFilter === "active" && isCompleted) {
        return false;
      }
      if (activeFilter === "completed" && !isCompleted) {
        return false;
      }
      if (query) {
        const title = String((todo && todo.title) || "").toLowerCase();
        if (!title.includes(query)) {
          return false;
        }
      }
      return true;
    });
  }

  function getEmptyStateMessage(totalCount, filteredCount) {
    if (filteredCount > 0) {
      return "";
    }
    if (totalCount === 0) {
      return "No todos yet. Add one above!";
    }
    const rawQuery = searchInput ? searchInput.value.trim() : "";
    if (rawQuery && activeFilter !== "all") {
      return `No ${activeFilter} todos match "${rawQuery}". Clear the search or switch filters to see other todos.`;
    }
    if (rawQuery) {
      return `No todos match "${rawQuery}". Try a different search or clear it.`;
    }
    if (activeFilter === "active") {
      return "No active todos. Switch to All to see completed todos.";
    }
    if (activeFilter === "completed") {
      return "No completed todos yet. Switch to All to see active todos.";
    }
    return "No todos match the current filter.";
  }

  function formatRemainingCount(count) {
    return `${count} ${count === 1 ? "item" : "items"} left`;
  }

  function updateFilterButtons() {
    for (const button of filterButtons) {
      const isSelected = button.dataset.filter === activeFilter;
      button.classList.toggle("active", isSelected);
      button.classList.toggle("is-active", isSelected);
      button.setAttribute("aria-pressed", String(isSelected));
    }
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
    } catch (err) {
      if (err && err.name === "AbortError") {
        throw err;
      }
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
    const item = document.createElement("li");
    item.dataset.todoId = String(todo.id);

    function renderViewMode() {
      const titleText = typeof todo.title === "string" ? todo.title : "";
      const priority = normalizePriority(todo.priority);
      const isPending = pendingTodoIds.has(todo.id);

      item.className = todo.completed
        ? `todo-item is-completed todo-item--${priority}`
        : `todo-item todo-item--${priority}`;
      item.dataset.priority = priority;
      item.textContent = "";

      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.className = "todo-checkbox";
      checkbox.checked = Boolean(todo.completed);
      checkbox.disabled = isPending;
      checkbox.setAttribute("aria-label", `Toggle ${titleText}`);

      const title = document.createElement("span");
      title.className = "todo-title";
      title.textContent = titleText;
      title.title = "Double-click to edit";
      title.addEventListener("dblclick", enterEditMode);

      const badgeEl = document.createElement("span");
      badgeEl.className = `priority-badge priority-badge--${priority}`;
      badgeEl.textContent = PRIORITY_LABELS[priority];

      const editButton = document.createElement("button");
      editButton.type = "button";
      editButton.className = "todo-edit-btn";
      editButton.textContent = "Edit";
      editButton.disabled = isPending;
      editButton.setAttribute("aria-label", `Edit ${titleText}`);
      editButton.addEventListener("click", enterEditMode);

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
        const wasCompleted = Boolean(todo.completed);
        pendingTodoIds.add(todo.id);
        checkbox.disabled = true;
        editButton.disabled = true;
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

          const isCompleted = Boolean(
            isValidTodo(updated) ? updated.completed : nextCompleted
          );
          if (isCompleted !== wasCompleted) {
            completedTodoCount = Math.max(
              0,
              completedTodoCount + (isCompleted ? 1 : -1)
            );
          }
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
            editButton.disabled = false;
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
        editButton.disabled = true;
        deleteButton.disabled = true;
        clearStatus();

        try {
          await apiRequest(`/api/todos/${encodeURIComponent(todo.id)}`, {
            method: "DELETE",
          });

          totalTodoCount = Math.max(0, totalTodoCount - 1);
          if (todo.completed) {
            completedTodoCount = Math.max(0, completedTodoCount - 1);
          }
          todos = todos.filter((entry) => entry.id !== todo.id);
          pendingTodoIds.delete(todo.id);
          renderTodos();
        } catch (err) {
          pendingTodoIds.delete(todo.id);
          if (deleteButton.isConnected) {
            checkbox.disabled = false;
            editButton.disabled = false;
            deleteButton.disabled = false;
          } else {
            renderTodos();
          }
          showError(err.message || "Failed to delete todo.");
        }
      });

      item.append(checkbox, title, badgeEl, editButton, deleteButton);
    }

    function enterEditMode() {
      if (
        pendingTodoIds.has(todo.id) ||
        item.classList.contains("todo-item--editing")
      ) {
        return;
      }

      const priority = normalizePriority(todo.priority);
      item.className = todo.completed
        ? `todo-item is-completed todo-item--${priority} todo-item--editing`
        : `todo-item todo-item--${priority} todo-item--editing`;
      item.textContent = "";

      const container = document.createElement("div");
      container.className = "todo-edit-container";

      const editInput = document.createElement("input");
      editInput.type = "text";
      editInput.className = "todo-edit-input";
      editInput.setAttribute("aria-label", "Edit todo title");
      editInput.value = typeof todo.title === "string" ? todo.title : "";

      const inlineError = document.createElement("p");
      inlineError.className = "todo-inline-error";
      inlineError.setAttribute("role", "alert");
      inlineError.hidden = true;

      let isSaving = false;
      let isClosed = false;

      function setInlineError(message) {
        if (!message) {
          inlineError.textContent = "";
          inlineError.hidden = true;
          editInput.classList.remove("todo-edit-input--invalid");
          editInput.removeAttribute("aria-invalid");
          return;
        }
        inlineError.textContent = message;
        inlineError.hidden = false;
        editInput.classList.add("todo-edit-input--invalid");
        editInput.setAttribute("aria-invalid", "true");
      }

      function cancelEdit() {
        if (isSaving || isClosed) {
          return;
        }
        isClosed = true;
        renderViewMode();
      }

      async function commitEdit(fromEnter) {
        if (isSaving || isClosed) {
          return;
        }

        const nextTitle = editInput.value.trim();
        if (!nextTitle) {
          setInlineError("Todo title cannot be empty.");
          if (fromEnter) {
            editInput.focus();
          }
          return;
        }

        isSaving = true;
        pendingTodoIds.add(todo.id);
        setInlineError("");
        clearStatus();
        editInput.disabled = true;

        try {
          const updated = await apiRequest(
            `/api/todos/${encodeURIComponent(String(todo.id))}`,
            {
              method: "PATCH",
              headers: {
                "Content-Type": "application/json",
                Accept: "application/json",
              },
              body: JSON.stringify({ title: nextTitle }),
            }
          );

          pendingTodoIds.delete(todo.id);
          const updatedTitle =
            updated && typeof updated.title === "string"
              ? updated.title
              : nextTitle;
          const updatedCompleted =
            updated && typeof updated.completed === "boolean"
              ? updated.completed
              : todo.completed;
          const updatedPriority =
            updated && typeof updated.priority === "string"
              ? normalizePriority(updated.priority)
              : normalizePriority(todo.priority);

          todo.title = updatedTitle;
          todo.completed = updatedCompleted;
          todo.priority = updatedPriority;
          todos = todos.map((entry) =>
            entry.id === todo.id
              ? isValidTodo(updated)
                ? updated
                : {
                    ...entry,
                    title: updatedTitle,
                    completed: updatedCompleted,
                    priority: updatedPriority,
                  }
              : entry
          );

          isClosed = true;
          if (item.isConnected && getFilteredTodos([todo]).length > 0) {
            renderViewMode();
            updateCompletedSummary();
          } else {
            renderTodos();
          }
        } catch (err) {
          pendingTodoIds.delete(todo.id);
          isSaving = false;
          editInput.disabled = false;
          setInlineError(
            err instanceof Error && err.message
              ? err.message
              : "Failed to update todo."
          );
          if (fromEnter) {
            editInput.focus();
          }
        }
      }

      editInput.addEventListener("input", () => {
        if (!inlineError.hidden) {
          setInlineError("");
        }
      });

      editInput.addEventListener("keydown", (event) => {
        if (event.isComposing) {
          return;
        }
        if (event.key === "Escape") {
          event.preventDefault();
          cancelEdit();
          return;
        }
        if (event.key === "Enter") {
          event.preventDefault();
          commitEdit(true);
        }
      });

      editInput.addEventListener("blur", () => {
        commitEdit(false);
      });

      container.append(editInput, inlineError);
      item.append(container);

      editInput.focus();
      editInput.select();
    }

    renderViewMode();
    return item;
  }

  function getTodoCounts() {
    const isSearching = Boolean(searchInput && searchInput.value.trim());
    let completedInList = 0;
    for (const todo of todos) {
      if (todo && todo.completed) {
        completedInList += 1;
      }
    }
    const totalCount = isSearching ? totalTodoCount : todos.length;
    const completedCount = isSearching ? completedTodoCount : completedInList;
    const activeCount = Math.max(0, totalCount - completedCount);
    return { totalCount, completedCount, activeCount };
  }

  function updateCompletedSummary() {
    const { totalCount, completedCount, activeCount } = getTodoCounts();
    if (todoCountEl) {
      todoCountEl.textContent = formatRemainingCount(activeCount);
    }
    if (completedCountEl) {
      completedCountEl.textContent = `${completedCount} completed`;
    }
    if (toggleAllButton) {
      toggleAllButton.disabled = isTogglingAll || totalCount === 0;
    }
    if (clearCompletedButton) {
      clearCompletedButton.disabled = isClearingCompleted || completedCount === 0;
    }
  }

  function renderTodos() {
    todoList.textContent = "";
    const filteredTodos = getFilteredTodos(todos);
    const { totalCount } = getTodoCounts();
    emptyState.textContent = getEmptyStateMessage(
      totalCount,
      filteredTodos.length
    );
    emptyState.hidden = filteredTodos.length > 0;

    for (const todo of filteredTodos) {
      todoList.appendChild(createTodoElement(todo));
    }
    updateCompletedSummary();
  }

  async function loadTodos() {
    const loadId = ++activeLoadId;
    if (activeLoadController) {
      activeLoadController.abort();
    }
    const controller =
      typeof AbortController === "function" ? new AbortController() : null;
    activeLoadController = controller;

    const query = searchInput ? searchInput.value.trim() : "";
    const url = query
      ? `/api/todos?q=${encodeURIComponent(query)}`
      : "/api/todos";
    const requestOptions = controller ? { signal: controller.signal } : {};

    clearStatus();
    try {
      const [data, statsData] = await Promise.all([
        apiRequest(url, requestOptions),
        query
          ? apiRequest("/api/todos/stats", requestOptions).catch(() => null)
          : Promise.resolve(null),
      ]);
      if (loadId !== activeLoadId) {
        return;
      }
      lastQuery = query;
      todos = Array.isArray(data)
        ? data
        : data && Array.isArray(data.items)
        ? data.items
        : [];
      if (query) {
        if (
          statsData &&
          typeof statsData.total === "number" &&
          typeof statsData.completed === "number"
        ) {
          totalTodoCount = statsData.total;
          completedTodoCount = statsData.completed;
        } else {
          totalTodoCount = Math.max(totalTodoCount, todos.length);
        }
      } else {
        totalTodoCount = todos.length;
        completedTodoCount = todos.filter((todo) =>
          Boolean(todo && todo.completed)
        ).length;
      }
      renderTodos();
    } catch (err) {
      if (err && err.name === "AbortError") {
        return;
      }
      if (loadId !== activeLoadId) {
        return;
      }
      if (!query) {
        todos = [];
        totalTodoCount = 0;
        completedTodoCount = 0;
      }
      renderTodos();
      showError(err.message || "Failed to load todos.");
    }
  }

  async function submitTodo() {
    if (isSubmitting) {
      return;
    }

    clearStatus();

    const title = input.value.trim();
    if (!title) {
      showError("Please enter a todo title.");
      input.focus();
      return;
    }
    const priority = prioritySelect
      ? normalizePriority(prioritySelect.value)
      : "medium";
    isSubmitting = true;
    submitButton.disabled = true;
    if (prioritySelect) {
      prioritySelect.disabled = true;
    }

    try {
      const created = await apiRequest("/api/todos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, priority }),
      });

      if (isValidTodo(created)) {
        const existed = todos.some((entry) => entry.id === created.id);
        if (!existed) {
          totalTodoCount += 1;
          if (created.completed) {
            completedTodoCount += 1;
          }
        }
        todos = [created, ...todos.filter((entry) => entry.id !== created.id)];
        renderTodos();
      } else {
        await loadTodos();
      }

      input.value = "";
      if (prioritySelect) {
        prioritySelect.value = "medium";
      }
      input.focus();
    } catch (err) {
      showError(err.message || "Failed to create todo.");
    } finally {
      isSubmitting = false;
      submitButton.disabled = false;
      if (prioritySelect) {
        prioritySelect.disabled = false;
      }
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    submitTodo();
  });

  input.addEventListener("keydown", (event) => {
    if (
      event.key === "Enter" &&
      !event.isComposing &&
      !event.shiftKey &&
      !event.ctrlKey &&
      !event.metaKey &&
      !event.altKey
    ) {
      event.preventDefault();
      submitTodo();
    }
  });

  if (searchInput) {
    const handleSearchChange = () => {
      const nextQuery = searchInput.value.trim();
      if (nextQuery === lastQuery) {
        renderTodos();
        return;
      }
      lastQuery = nextQuery;
      loadTodos();
    };

    searchInput.addEventListener("input", handleSearchChange);
    searchInput.addEventListener("search", handleSearchChange);

    document.addEventListener("keydown", (event) => {
      if (
        event.key !== "/" ||
        event.isComposing ||
        event.ctrlKey ||
        event.metaKey ||
        event.altKey
      ) {
        return;
      }
      if (
        isEditableTarget(event.target) ||
        isEditableTarget(document.activeElement)
      ) {
        return;
      }
      event.preventDefault();
      searchInput.focus();
    });
  }

  for (const button of filterButtons) {
    button.addEventListener("click", () => {
      const nextFilter = button.dataset.filter || "all";
      if (nextFilter === activeFilter) {
        return;
      }
      activeFilter = nextFilter;
      updateFilterButtons();
      renderTodos();
    });
  }

  if (toggleAllButton) {
    toggleAllButton.addEventListener("click", async () => {
      if (isTogglingAll || toggleAllButton.disabled) {
        return;
      }

      isTogglingAll = true;
      toggleAllButton.disabled = true;
      clearStatus();

      try {
        await apiRequest("/api/todos/toggle-all", {
          method: "POST",
          headers: { Accept: "application/json" },
        });
        await loadTodos();
      } catch (err) {
        showError(
          err instanceof Error && err.message
            ? err.message
            : "Failed to toggle todos."
        );
      } finally {
        isTogglingAll = false;
        updateCompletedSummary();
      }
    });
  }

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
        await loadTodos();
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
