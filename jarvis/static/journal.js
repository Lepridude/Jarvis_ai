const $ = (selector) => document.querySelector(selector);
const library = $("#library"),
  panel = $("#profilePanel"),
  confirm = $("#confirmDelete");

export function createJournal({
  call,
  context,
  cloud,
  stop,
  message,
  working,
  busy,
}) {
  let profile = { history: false },
    current = null,
    entries = [],
    first = null;
  let queue = Promise.resolve();
  function patch(changes) {
    const task = queue.then(async () => {
      profile = await call("/profile", changes);
      decorate();
    });
    queue = task.catch(() => {});
    return task;
  }
  function decorate() {
    $("#profileName").textContent = profile.name;
    $("#intro h1").textContent = profile.name
      ? "Чем помочь, " + profile.name + "?"
      : "Чем помочь?";
    $("#historyButton").classList.toggle("private", !profile.history);
    $("#historyButton").title = profile.history
      ? "История диалогов"
      : "Сохранение истории отключено";
    $("#historyButton span").textContent = profile.history
      ? "История"
      : "Без записи";
  }
  const action = (name, data = {}) =>
    call("/history", { action: name, ...data });
  function render(rows) {
    const fragment = document.createDocumentFragment();
    for (const row of rows) {
      message(row.question, null, fragment);
      message(row.answer, "Джарвис  /  " + row.source, fragment);
      if (row.url) {
        const source = document.createElement("small");
        source.textContent = row.url;
        fragment.lastElementChild.append(source);
      }
    }
    return fragment;
  }
  function show(data) {
    current = data.chat;
    first = data.turns[0]?.id;
    $("#log").replaceChildren(render(data.turns));
    $("#intro").hidden = data.turns.length !== 0;
    $("#older").hidden = !data.more;
    context.length = 0;
    if (!cloud()) context.push(...data.context);
    const scroll = $(".scroll");
    scroll.scrollTop = scroll.scrollHeight;
  }
  async function navigate(name, chat = null) {
    if (busy()) return;
    stop();
    working(true);
    $("#input").disabled = true;
    try {
      show(await action(name, { chat }));
      library.close();
      $("#input").disabled = false;
      $("#input").focus();
    } catch (error) {
      if (library.open) $("#historyState").textContent = error.message;
      else message(error.message, "Система");
    } finally {
      $("#input").disabled = false;
      working(false);
    }
  }
  $("#older").onclick = async () => {
    if (!current || !first || busy()) return;
    const target = current;
    $("#older").disabled = true;
    try {
      const data = await action("older", { chat: target, before: first });
      if (target !== current) return;
      first = data.turns[0]?.id;
      const scroll = $(".scroll"),
        fromBottom = scroll.scrollHeight - scroll.scrollTop;
      $("#log").prepend(render(data.turns));
      $("#older").hidden = !data.more;
      scroll.scrollTop = scroll.scrollHeight - fromBottom;
    } catch (error) {
      message(error.message, "Система");
    } finally {
      $("#older").disabled = false;
    }
  };
  function draw() {
    const list = $("#chatList");
    list.replaceChildren();
    const query = $("#filterChats").value.trim().toLocaleLowerCase("ru");
    for (const row of entries) {
      if (!row.title.toLocaleLowerCase("ru").includes(query)) continue;
      const item = document.createElement("div");
      item.className = "thread";
      const open = document.createElement("button"),
        label = document.createElement("span"),
        stamp = document.createElement("small");
      open.className = "threadOpen";
      label.textContent = row.title;
      open.title = row.title;
      open.setAttribute("aria-current", String(row.id === current));
      stamp.textContent =
        (row.id === current ? "Текущий · " : "") +
        new Date(row.updated * 1000).toLocaleString("ru-RU", {
          dateStyle: "medium",
          timeStyle: "short",
        });
      open.append(label, stamp);
      open.onclick = () => navigate("open", row.id);
      const remove = document.createElement("button");
      remove.setAttribute("aria-label", "Удалить диалог " + row.title);
      remove.title = "Удалить диалог";
      remove.append($("#clear svg").cloneNode(true));
      remove.onclick = () => discard(row.id, row.title);
      item.append(open, remove);
      list.append(item);
    }
    $("#historyState").textContent = !entries.length
      ? "Здесь появятся сохранённые диалоги."
      : !list.children.length
        ? "Ничего не найдено."
        : profile.history
          ? "История хранится на этом компьютере."
          : "Запись новых сообщений отключена.";
    $("#forgetAll").disabled = !entries.length;
  }
  function discard(id, title, all = false) {
    if (busy()) return;
    stop();
    $("#confirmText").textContent = all
      ? "Удалить все диалоги?"
      : title
        ? "Удалить «" + title + "»?"
        : "Удалить текущий диалог?";
    $("#doDelete").onclick = async () => {
      $("#doDelete").disabled = true;
      try {
        if (all) await action("clear");
        else if (id) await action("delete", { chat: id });
        if (all || id === current)
          show({ chat: null, turns: [], context: [], more: false });
        entries = all ? [] : entries.filter((row) => row.id !== id);
        draw();
        confirm.close();
      } catch (error) {
        $("#confirmText").textContent = error.message;
      } finally {
        $("#doDelete").disabled = false;
      }
    };
    confirm.showModal();
  }
  $("#cancelDelete").onclick = () => confirm.close();
  $("#forgetAll").onclick = () => discard(null, "", true);
  $("#clear").onclick = () => discard(current);
  $("#newChat").onclick = $("#startThread").onclick = () => navigate("new");
  $("#filterChats").oninput = draw;
  $("#libraryClose").onclick = () => library.close();
  $("#historyButton").onclick = async () => {
    if (busy()) return;
    stop();
    $("#filterChats").value = "";
    $("#chatList").replaceChildren();
    $("#historyState").textContent = "Загружаю диалоги…";
    $("#forgetAll").disabled = true;
    library.showModal();
    try {
      entries = (await action("list")).chats;
      draw();
    } catch (error) {
      $("#historyState").textContent = error.message;
    }
  };
  $("#openProfile").onclick = $("#editProfile").onclick = () => {
    stop();
    $("#nickname").value = profile.name || "";
    $("#tone").value = profile.tone || "neutral";
    $("#answerLength").value = profile.length || "normal";
    $("#instructions").value = profile.instructions || "";
    $("#persist").checked = profile.history;
    $("#profileError").textContent = "";
    panel.showModal();
  };
  $("#profileClose").onclick = () => panel.close();
  $("#saveProfile").onclick = async () => {
    $("#saveProfile").disabled = true;
    const wasSaving = profile.history;
    try {
      await patch({
        name: $("#nickname").value.trim(),
        tone: $("#tone").value,
        length: $("#answerLength").value,
        instructions: $("#instructions").value.trim(),
        history: $("#persist").checked,
      });
      if (wasSaving !== profile.history) await navigate("new");
      if (library.open) draw();
      panel.close();
    } catch (error) {
      $("#profileError").textContent = error.message;
    } finally {
      $("#saveProfile").disabled = false;
    }
  };
  return {
    async init() {
      try {
        profile = await call("/profile");
        decorate();
        if (profile.history) show(await action("resume"));
      } catch (error) {
        message("История недоступна. " + error.message, "Система");
      }
      return profile;
    },
    save(changes) {
      return patch(changes).catch((error) => message(error.message, "Система"));
    },
    params() {
      return { chat: current, save: profile.history };
    },
    saved(result) {
      if ("chat" in result) current = result.chat;
      if (result.save_error)
        message("Ответ получен, но сохранить диалог не удалось.", "Система");
    },
    preferred() {
      return profile.model;
    },
  };
}
