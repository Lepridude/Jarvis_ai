const $ = (id) => document.getElementById(id);
export async function setupAccounts(call, stop, busy) {
  const dialog = $("accountDialog"),
    mode = $("accountMode"),
    list = $("accountList"),
    pass = $("accountPass"),
    err = $("accountError");
  let state, current;
  async function refresh() {
    state = await call("/accounts");
    current = state.items.find((x) => x.id === state.current);
    $("who").textContent = current
      ? "Сейчас используется " + current.name
      : "Выберите аккаунт для входа.";
    $("accountMenu").textContent = "Аккаунт · " + (current?.name || "Войти");
    $("accountClose").hidden = !current;
    $("logoutAccount").hidden =
      !current || (!current.locked && state.items.length === 1);
    mode.options[2].disabled = !current;
    mode.value = "login";
    list.replaceChildren(
      ...state.items.map(
        (x) => new Option(x.name + (x.locked ? " · пароль" : ""), x.id),
      ),
    );
    list.value = state.items.find((x) => x.id !== state.current)?.id || "main";
    render();
  }
  function render() {
    const login = mode.value === "login",
      change = mode.value === "password";
    $("accountPick").hidden = !login;
    $("accountNameBox").hidden = mode.value !== "create";
    $("oldBox").hidden = !change || !current?.locked;
    $("passBox").hidden =
      login && !state.items.find((x) => x.id === list.value)?.locked;
    $("accountLabel").textContent = login
      ? "Пароль"
      : "Новый пароль · минимум 8 символов";
    $("repeatBox").hidden = login;
    $("enterAccount").textContent = login
      ? "Войти"
      : change
        ? "Сохранить пароль"
        : "Создать и войти";
    err.textContent =
      pass.value =
      $("repeatPass").value =
      $("oldPass").value =
        "";
  }
  mode.onchange = list.onchange = render;
  $("accountClose").onclick = () => dialog.close();
  dialog.oncancel = (e) => {
    if (!current) e.preventDefault();
  };
  $("accountMenu").onclick = async () => {
    if (busy()) return;
    stop();
    await refresh();
    dialog.showModal();
  };
  async function request(data) {
    $("enterAccount").disabled = true;
    try {
      const result = await call("/accounts", data);
      stop();
      if (result.token) sessionStorage.setItem("jarvisSession", result.token);
      else sessionStorage.removeItem("jarvisSession");
      location.reload();
    } catch (e) {
      err.textContent = e.message;
      $("enterAccount").disabled = false;
    }
  }
  $("accountForm").onsubmit = (e) => {
    e.preventDefault();
    if (mode.value !== "login" && pass.value !== $("repeatPass").value) {
      err.textContent = "Пароли не совпали.";
      return;
    }
    request({
      action: mode.value,
      id: list.value,
      name: $("accountName").value,
      password: pass.value,
      old: $("oldPass").value,
    });
  };
  $("logoutAccount").onclick = () => request({ action: "logout" });
  try {
    await refresh();
  } catch (error) {
    $("accountForm").hidden =
      $("accountClose").hidden =
      $("logoutAccount").hidden =
        true;
    $("who").textContent =
      "Не удалось загрузить аккаунты. Проверьте права на каталог данных Джарвиса и перезапустите приложение.";
    current = null;
  }
  if (!current) {
    dialog.showModal();
    await new Promise(() => {}); // successful login reloads the page with a new session
  }
}
