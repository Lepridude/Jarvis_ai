const $ = (id) => document.getElementById(id);

export function setupRoutines(call, ask, busy) {
  const panel = $("routinesPanel"),
    picker = $("routinePicker"),
    name = $("routineName"),
    steps = $("routineSteps"),
    add = $("addStep"),
    run = $("runRoutine"),
    save = $("saveRoutine"),
    remove = $("deleteRoutine"),
    reload = $("reloadRoutines"),
    history = $("routineHistory"),
    versions = $("routineVersions"),
    status = $("routineStatus");
  let items = [],
    tools = {},
    unavailable = {},
    apps,
    current,
    snapshots = [],
    removing = false;

  function expected() {
    if (current) return { id: current.id, version: current.version };
    return null;
  }
  function stamp(item) {
    return (
      "Версия " +
      item.version +
      (item.updated
        ? " · " + new Date(item.updated).toLocaleString("ru-RU")
        : "")
    );
  }
  function updateControls(changed) {
    const blocked = steps.querySelector("option:disabled:checked");
    removing = false;
    remove.textContent = "Удалить";
    save.disabled = !!blocked;
    run.disabled = changed || !!blocked;
    if (blocked)
      status.textContent =
        blocked.textContent + " Замените или удалите этот шаг.";
    else if (changed)
      status.textContent = "Сохраните изменения перед запуском.";
    else status.textContent = current ? stamp(current) : "";
  }
  const dirty = () => updateControls(true);
  function number() {
    Array.from(steps.children).forEach((row, i) => {
      row.querySelector("select").setAttribute("aria-label", "Шаг " + (i + 1));
      row
        .querySelector("button")
        .setAttribute("aria-label", "Удалить шаг " + (i + 1));
    });
    add.disabled = steps.children.length >= 8;
  }
  function append(step = { action: "time", value: "" }) {
    const row = document.createElement("li"),
      select = document.createElement("select"),
      drop = document.createElement("button"),
      field = document.createElement("div");
    for (const [action, label] of Object.entries(tools))
      select.add(new Option(label, action));
    if (!Object.hasOwn(tools, step.action)) {
      const label = unavailable[step.action] || "Шаг недоступен.";
      const option = new Option(label, step.action);
      option.disabled = true;
      select.add(option);
    }
    select.value = step.action;
    drop.textContent = "×";
    drop.onclick = () => {
      row.remove();
      number();
      dirty();
    };
    async function parameter(value) {
      field.replaceChildren();
      const action = select.value;
      if (action === "open") {
        const choices = document.createElement("select");
        choices.setAttribute("aria-label", "Программа");
        choices.add(new Option("Выберите приложение…", ""));
        field.append(choices);
        try {
          apps ||= call("/apps");
          const result = await apps;
          if (!choices.isConnected) return;
          for (const { id, name, flatpak } of result.apps)
            choices.add(
              new Option(
                name + " · " + id,
                JSON.stringify({ id, name, flatpak }),
              ),
            );
          if (value) choices.value = JSON.stringify(value);
          if (!choices.value) choices.selectedIndex = 0;
        } catch {
          apps = null;
          if (choices.isConnected)
            status.textContent = "Не удалось получить список программ.";
        }
      } else if (["wait", "paste", "find"].includes(action)) {
        const input = document.createElement("input");
        input.placeholder =
          action === "wait" ? "Секунды от 1 до 30" : "Текст шага";
        input.setAttribute("aria-label", input.placeholder);
        input.maxLength = action === "wait" ? 2 : 600;
        input.value = value;
        field.append(input);
      }
    }
    select.onchange = () => parameter("");
    row.append(select, drop, field);
    steps.append(row);
    parameter(step.value);
    number();
  }
  function edit() {
    const item = items.find((item) => item.name === picker.value);
    current = item;
    history.hidden = !item || item.version === 1;
    versions.hidden = true;
    snapshots = [];
    versions.replaceChildren();
    name.value = item?.name || "";
    name.readOnly = !!item;
    remove.hidden = run.hidden = !item;
    steps.replaceChildren();
    if (item) item.steps.forEach(append);
    else append();
    updateControls(false);
  }
  async function refresh(data = {}) {
    const result = await call("/routines", data);
    items = result.items;
    tools = result.tools;
    unavailable = result.unavailable || {};
    picker.replaceChildren(new Option("Новый сценарий", ""));
    for (const item of items) picker.add(new Option(item.name, item.name));
    picker.value = data.action === "save" ? data.name : "";
    edit();
  }
  async function request(work) {
    if (panel.inert) return;
    panel.inert = true;
    try {
      await work();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      panel.inert = false;
    }
  }
  history.onclick = () =>
    request(async () => {
      const result = await call("/routines", {
        action: "history",
        name: current.name,
        expected: expected(),
      });
      snapshots = [current, ...result.history];
      versions.replaceChildren(
        ...snapshots.map((item, i) => new Option(stamp(item), i)),
      );
      versions.hidden = false;
      status.textContent =
        "Выберите версию. Для восстановления нажмите «Сохранить».";
    });
  versions.onchange = () => {
    steps.replaceChildren();
    const item = snapshots[versions.selectedIndex];
    item.steps.forEach(append);
    updateControls(item !== current);
  };
  reload.onclick = () =>
    request(async () => {
      const selected = picker.value;
      apps = null;
      await refresh();
      if (items.some((item) => item.name === selected)) {
        picker.value = selected;
        edit();
      }
    });
  async function open(draft) {
    if (busy()) return;
    apps = null;
    panel.showModal();
    status.textContent = "Загружаю…";
    save.disabled = true;
    await request(async () => {
      await refresh();
      if (draft) {
        steps.replaceChildren();
        for (const { action, text } of draft) append({ action, value: text });
        dirty();
        if (!save.disabled)
          status.textContent =
            "Черновик из плана. Проверьте шаги и задайте имя.";
      }
    });
    if (draft && panel.open) name.focus();
  }
  $("showRoutines").onclick = () => open();
  picker.onchange = edit;
  steps.oninput = name.oninput = dirty;
  add.onclick = () => {
    append();
    dirty();
  };
  $("routinesClose").onclick = () => panel.close();
  save.onclick = async () => {
    const title = name.value
      .toLowerCase()
      .replaceAll("ё", "е")
      .trim()
      .replace(/\s+/g, " ");
    if (!picker.value && items.some((item) => item.name === title)) {
      status.textContent =
        "Это имя занято. Выберите сценарий в списке для изменения.";
      return;
    }
    await request(async () => {
      const plan = Array.from(steps.children, (row) => {
        const action = row.querySelector("select").value;
        const value = row.querySelector("div > *")?.value || "";
        return {
          action,
          value: action === "open" && value ? JSON.parse(value) : value,
        };
      });
      await refresh({
        action: "save",
        name: title,
        steps: plan,
        expected: expected(),
      });
      status.textContent = "Сохранено. Скажите «Сценарий " + title + "».";
    });
  };
  remove.onclick = async () => {
    if (!removing) {
      removing = true;
      remove.textContent = "Да, удалить";
      status.textContent = "Удалить сценарий «" + picker.value + "»?";
      return;
    }
    await request(async () => {
      await refresh({
        action: "delete",
        name: picker.value,
        expected: expected(),
      });
      status.textContent = "Сценарий удалён.";
    });
  };
  run.onclick = () => {
    if (busy() || !picker.value) return;
    panel.close();
    $("pilotPanel").close();
    ask("Сценарий " + picker.value, null, expected());
  };
  return open;
}
