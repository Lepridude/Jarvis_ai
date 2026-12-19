import { setupAccounts } from "./accounts.js";
import { createTasks } from "./tasks.js";
import { setupRoutines } from "./routines.js";
import {
  earlyRecognition,
  endOfPhrase,
  interruptDetector,
  speechParts,
} from "./interrupt.js";
import { createJournal } from "./journal.js";
import { setupWeather } from "./weather.js";
import { NeuralOrb } from "./neuralOrb.js";
import { OrbParams } from "./orbStates.js";

const $ = (selector) => document.querySelector(selector);
const dialog = $("#preferences"),
  mic = $("#mic"),
  wake = $("#wake"),
  models = $("#models");
const history = [];
const chat = $("#chat");
let conversation = false,
  generation = 0,
  wasSpoken = false;
let info,
  busy = false,
  spoken = false,
  playback,
  capture,
  opening = false;
let phase = "idle",
  since = 0,
  level = 0;
const states = {
  idle: "На связи",
  listen: "Слушаю…",
  normal: "Думаю…",
  speak: "Говорю…",
  error: "Нет связи",
  easy: "Распознаю…",
};

function state(name) {
  phase = name;
  since = performance.now();
  $("#status").textContent = states[name];
}

let orb;
const params = new OrbParams();
let last = 0;
const light = $("#light");
light.onchange = () => {
  journal.save({ light: light.checked });
  applyLight();
};
const canvas = $("canvas"),
  fallback = $(".fallback");
const reduced = matchMedia("(prefers-reduced-motion: reduce)");
let scheduled;
function applyLight() {
  clearTimeout(scheduled);
  const mac = info?.platform === "darwin";
  if (!light.checked && orb === undefined) {
    if (mac) canvas.width = canvas.height = 384;
    orb = NeuralOrb.create(canvas, mac ? 18000 : 62000);
  }
  canvas.hidden = light.checked || !orb || orb.contextLost;
  fallback.hidden = !canvas.hidden;
  if (!canvas.hidden && !document.hidden) frame();
}
function frame() {
  if (light.checked || document.hidden) return;
  if (!orb || orb.contextLost) {
    fallback.hidden = false;
    return;
  }
  const now = performance.now();
  const dt = last ? Math.min((now - last) / 1000, 0.1) : 0;
  last = now;
  orb.render({
    t: reduced.matches ? 1 : now / 1000,
    dt: reduced.matches ? 0 : dt,
    params: params.step(phase, dt),
    stateAge: (now - since) / 1000,
    amp: phase === "speak" ? 0.5 + 0.4 * Math.sin(now / 90) : 0,
    listen: level,
    sinceWake: Infinity,
    sinceDone: Infinity,
    accent: "#36cdff",
  });
  const idle = info?.platform === "darwin" ? 180 : 90;
  scheduled = setTimeout(
    frame,
    reduced.matches ? 1000 : phase === "idle" ? idle : 50,
  );
}
document.addEventListener("visibilitychange", () => {
  if (orb) applyLight();
});

async function call(path, data = {}, signal, audio) {
  const pcm = path === "/listen" || path === "/listen-stop";
  const response = await fetch(path, {
    signal,
    // Let the authenticated stop request finish even if this page is unloaded.
    keepalive: path === "/task" && data.action === "stop",
    method: "POST",
    headers: {
      ...(audio
        ? {
            "X-Job": audio.job,
            "X-First": +audio.first,
            "X-Final": +audio.final,
          }
        : {}),
      "X-Account": sessionStorage.getItem("jarvisSession") || "",
      "X-Jarvis": $("meta[name=jarvis]").content,
      "Content-Type": pcm ? "application/octet-stream" : "application/json",
    },
    body: pcm ? data : JSON.stringify(data),
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw Error(problem.error || "Не удалось выполнить запрос.");
  }
  return path === "/speak" ? response.blob() : response.json();
}

function message(text, label, fragment = null) {
  $("#intro").hidden = true;
  const el = document.createElement("div");
  el.className = label ? "msg" : "msg me";
  if (label) {
    const source = document.createElement("small");
    source.textContent = label;
    el.append(source);
  }
  el.append(document.createTextNode(text));
  if (fragment) {
    fragment.append(el);
    return;
  }
  $("#log").append(el);
  $(".scroll").scrollTop = $(".scroll").scrollHeight;
}

const provider = $("#provider"),
  secret = $("#key");
const cloud = () => provider.value === "online";
const journal = createJournal({
  call,
  context: history,
  cloud,
  stop,
  message,
  working,
  busy: () => busy,
});
provider.onchange = () => {
  history.length = 0;
  secret.value = "";
  $("#cloud").hidden = !cloud();
  modelStatus();
};
$("#pilot").onclick = () => $("#pilotPanel").showModal();
$("#closeApps").onclick = () => $("#appsPanel").close();
$("#showApps").onclick = async () => {
  const panel = $("#appsPanel"),
    list = $("#appList"),
    status = $("#appCount"),
    field = $("#filterApps");
  field.value = "";
  field.oninput = null;
  list.replaceChildren();
  status.textContent = "Читаю меню программ…";
  panel.showModal();
  field.focus();
  try {
    const { apps } = await call("/apps");
    field.oninput = () => {
      const q = field.value.trim().toLowerCase();
      const items = apps.filter((a) =>
        [a.name, a.base, a.id, ...(a.aliases || [])].some((s) =>
          s.toLowerCase().includes(q),
        ),
      );
      status.textContent = items.length
        ? "Нажмите на программу для запуска · " + items.length
        : "Программы не найдены";
      list.replaceChildren(
        ...items.map((a) => {
          const b = document.createElement("button");
          b.textContent =
            a.name +
            (a.flatpak ? " · Flatpak" : "") +
            (a.active ? " · запущено" : "");
          b.title = a.id;
          b.onclick = () => {
            if (busy) return;
            panel.close();
            $("#pilotPanel").close();
            launchApp(a);
          };
          return b;
        }),
      );
    };
    field.oninput();
  } catch (e) {
    status.textContent = e.message;
  }
};
$("#runChecks").onclick = () => {
  if (busy) return;
  $("#pilotPanel").close();
  ask("Диагностика Джарвиса");
};
$("#demoPlan").onclick = () => {
  if (busy) return;
  $("#pilotPanel").close();
  ask("Пилот, план следующая вкладка, затем прокрути вниз два раза");
};
$("#pilotClose").onclick = () => $("#pilotPanel").close();
document.querySelectorAll("[data-task]").forEach(
  (b) =>
    (b.onclick = () => {
      $("#pilotPanel").close();
      $("#input").value = b.dataset.task;
      $("#input").focus();
    }),
);
function modelStatus() {
  const installed = info.available.includes(models.value);
  $("#engine").textContent = installed
    ? models.value.toUpperCase() + " · ЛОКАЛЬНО"
    : "БАЗОВЫЕ КОМАНДЫ";
  if (cloud()) $("#engine").textContent = "ОНЛАЙН · OPENROUTER FREE";
  $("#download").hidden = installed || !info.ollama.connected;
  const sizes = {
    "qwen3:0.6b": "0,5",
    "qwen3:1.7b": "1,4",
    "qwen3:4b": "2,5",
    "qwen3:8b": "5,2",
    "qwen3-vl:2b": "1,9",
  };
  $("#download").textContent =
    "Скачать " + models.value + " · " + sizes[models.value] + " ГБ";
  $("#install").textContent =
    info.ollama.detail +
    (installed
      ? " · Модель установлена."
      : info.available.length
        ? " · Выберите установленную модель или скачайте новую."
        : "");
}
let refreshing = false,
  downloading = false,
  configured = false,
  lastCheck = 0;
const speaker = $("#speaker"),
  englishVoice = $("#englishVoice"),
  tempo = $("#tempo"),
  preview = $("#preview");
function setupMacVoices(sound) {
  const system = speaker.querySelector('[value="system"]');
  system.textContent = "macOS · автоматически";
  if (!sound.piper) {
    for (const select of [speaker, englishVoice])
      for (const option of Array.from(select.options))
        if (option.value && option.value !== "system") option.remove();
  }
  for (const [select, names] of [
    [speaker, sound.native.ru],
    [englishVoice, sound.native.en],
  ]) {
    for (const name of names)
      select.add(new Option(name + " · macOS", "mac:" + name));
  }
}
function speechHint() {
  const native = (name) => name === "system" || name.startsWith("mac:");
  const system = native(speaker.value);
  const missing = [speaker.value, englishVoice.value].filter(
    (name) => name && !native(name) && !info.speech.installed.includes(name),
  ).length;
  tempo.disabled = info.platform !== "darwin" && system && !englishVoice.value;
  preview.textContent = missing
    ? "Скачать · " + missing * 61 + " МБ и послушать"
    : "Сохранить и послушать";
  $("#ttsInfo").textContent = missing
    ? "Модели загрузятся с Hugging Face один раз. Озвучка работает на компьютере."
    : system
      ? info.platform === "darwin"
        ? "Голоса macOS работают локально. Дополнительные голоса доступны в настройках универсального доступа macOS."
        : "Системная озвучка eSpeak NG."
      : "Piper · Голос работает локально. Для чтения ответов включите динамик.";
  if (speaker.value === "ruslan" || englishVoice.value === "ryan")
    $("#ttsInfo").textContent +=
      " Руслан и Ryan — для некоммерческого использования (CC BY-NC-SA 4.0).";
}
englishVoice.onchange = speaker.onchange = speechHint;
preview.onclick = async () => {
  if (busy || capture || opening) {
    $("#previewStatus").textContent =
      "Завершите голосовой чат или дождитесь ответа.";
    return;
  }
  preview.disabled =
    englishVoice.disabled =
    speaker.disabled =
    tempo.disabled =
      true;
  working(true);
  $("#previewStatus").textContent = "Подготавливаю голос…";
  try {
    info.speech = await call("/speech", {
      voice: speaker.value,
      english: englishVoice.value,
      speed: tempo.value,
    });
    info.tts =
      info.speech.system || info.speech.installed.includes(info.speech.voice);
    await speak(
      "Добрый вечер, сэр. Все системы в норме. Чем могу помочь?",
      true,
    );
    if (englishVoice.value)
      await speak("Good evening. How can I help you today?", true);
    $("#previewStatus").textContent = "Настройки голоса сохранены.";
  } catch (error) {
    $("#previewStatus").textContent = error.message;
  } finally {
    preview.disabled = englishVoice.disabled = speaker.disabled = false;
    speechHint();
    working(false);
  }
};
async function refresh(quick = false) {
  if (refreshing) return;
  refreshing = true;
  try {
    info = await call("/status", quick === true ? { quick: true } : {});
    $("#platform").textContent =
      info.distribution?.toUpperCase() ||
      { darwin: "macOS", win32: "WINDOWS", linux: "LINUX" }[info.platform] ||
      "DESKTOP";
    $("#desktopHint").hidden = info.desktop;
    const mac = info.platform === "darwin";
    $("#appSection").hidden = !mac && info.platform !== "linux";
    $("#macAppsHint").hidden = !mac;
    for (const item of document.querySelectorAll(".linuxOnly"))
      item.hidden = mac;
    if (mac) {
      $("#pilotMore").textContent =
        "Для управления окнами разрешите универсальный доступ. Для анализа окна нужны разрешение на запись экрана и локальная qwen3-vl:2b.";
    }
    $("#updateSection").hidden = !info.fedora;
    $("#version").textContent = "Jarvis AI · " + info.version;
    if (info.wayland) {
      $("#pilotGuide").textContent =
        "Wayland · Выберите доступное поле или окно и подтвердите действие. Если программа не предоставляет доступ, можно скопировать текст и нажать Ctrl+V.";
      $("#pilotMore").textContent =
        "Для анализа сохраните снимок окна, скачайте qwen3-vl:2b и выберите файл. Доступность действий зависит от программы.";

      $('[data-task^="Посмотри окно"]').textContent = "Выбрать снимок";
    }
    const preferred = journal.preferred();
    const selected =
      info.quick && preferred
        ? preferred
        : info.available.includes(preferred)
          ? preferred
          : info.default;
    $("#autoModel").checked = !preferred;
    const recommended = info.ollama.recommended;
    $("#betterModel").hidden =
      !info.ollama.connected ||
      !recommended ||
      info.available.includes(recommended);
    $("#betterModel").textContent = "Выбрать для загрузки " + recommended;
    $("#modelHint").textContent = info.ollama.ram
      ? "ОЗУ " +
        info.ollama.ram +
        " ГБ · Рекомендую " +
        recommended +
        ". Автовыбор использует уже установленные модели."
      : "";
    models.replaceChildren(
      ...info.models.map(
        (id) =>
          new Option(
            id + (info.available.includes(id) ? " · установлена" : ""),
            id,
          ),
      ),
    );
    if (info.quick && !info.models.includes(selected))
      models.add(new Option(selected, selected));
    models.value = selected;
    modelStatus();
    wake.disabled = !info.stt || conversation || busy;
    languageHint();
    if (!info.stt)
      $("#voiceInfo").textContent =
        "Для голоса запустите установщик Jarvis AI.";
    if (info.quick) {
      $("#ttsInfo").textContent = "Загружаю список голосов…";
    } else if (info.speech.supported) {
      $("#speechOptions").hidden = false;
      if (!configured) {
        if (mac) setupMacVoices(info.speech);
        speaker.value = info.speech.voice;
        if (!speaker.value) speaker.value = "system";
        englishVoice.value = info.speech.english || "";
        if (englishVoice.selectedIndex < 0) englishVoice.value = "";
        tempo.value = info.speech.speed;
        configured = true;
      }
      if (!preview.disabled) speechHint();
    } else
      $("#ttsInfo").textContent = info.tts
        ? {
            win32:
              "Озвучка Windows. Для русского языка установите голос ru-RU.",
            darwin: "Озвучка macOS. Нужен голос Milena.",
          }[info.platform] || "Озвучка ответов — eSpeak NG."
        : "Для озвучки установите espeak-ng.";
    if (phase === "error") state("idle");
    return true;
  } catch {
    state("error");
    $("#hint").textContent = "Перезапустите Джарвиса";
    return false;
  } finally {
    refreshing = false;
    lastCheck = Date.now();
  }
}
$("#autoModel").onchange = async () => {
  const auto = $("#autoModel").checked;
  await journal.save({ model: auto ? "" : models.value });
  if (auto) await refresh();
};
$("#betterModel").onclick = () => {
  models.value = info.ollama.recommended;
  modelStatus();
  $("#download").focus();
};
models.onchange = () => {
  $("#autoModel").checked = false;
  modelStatus();
  journal.save({ model: models.value });
};
$("#download").onclick = async () => {
  downloading = true;
  const controls = [
    models,
    $("#download"),
    $("#refresh"),
    $("#autoModel"),
    $("#betterModel"),
  ];
  controls.forEach((el) => (el.disabled = true));
  $("#install").textContent =
    "Ollama загружает модель. Это может занять несколько минут…";
  try {
    await call("/download", { model: models.value });
    await journal.save({ model: $("#autoModel").checked ? "" : models.value });
    await refresh();
  } catch (error) {
    $("#install").textContent = error.message;
  } finally {
    downloading = false;
    controls.forEach((el) => (el.disabled = false));
  }
};
$("#refresh").onclick = refresh;
let updating = false;
async function update(action) {
  if (updating || busy || downloading) return;
  const apply = $("#applyUpdate"),
    label = $("#updateStatus");
  updating = true;
  apply.hidden = true;
  label.textContent =
    action === "install" ? "Проверяю RPM перед установкой…" : "Проверяю…";
  try {
    const result = await call("/updates", {
      action,
      version: apply.dataset.version,
    });
    if (result.message) label.textContent = result.message;
    else if (result.newer) {
      apply.hidden = !info.desktop;
      apply.dataset.version = result.version;
      apply.textContent = "Скачать и установить " + result.version;
      label.textContent = info.desktop
        ? "Доступна версия " + result.version
        : "Выполните jarvis-ai --update в терминале.";
    } else label.textContent = "Установлена актуальная версия.";
  } catch (error) {
    label.textContent = error.message;
  } finally {
    updating = false;
  }
}
$("#checkUpdate").onclick = () => update("check");
$("#applyUpdate").onclick = () => update("install");
$("#systemUpdates").onclick = () => update("system");
$("#settings").onclick = () => {
  dialog.showModal();
  if (!downloading) refresh();
};
$("#close").onclick = () => dialog.close();
$("#audio").onclick = () => {
  if (!info?.tts) return dialog.showModal();
  audioEnabled(!spoken);
  if (!conversation) journal.save({ audio: spoken });
};
function audioEnabled(enabled) {
  spoken = enabled;
  $("#audio").setAttribute("aria-pressed", spoken);
  $("#slash").setAttribute("visibility", spoken ? "hidden" : "visible");
  if (!spoken) cancelSpeech();
}

let speechJob = null;
let recognition;
const jobs = createTasks(call, () => {
  cancelSpeech();
  recognition?.cancel();
});
const editRoutine = setupRoutines(call, ask, () => busy);
function cancelSpeech() {
  speechJob?.abort();
  playback?.pause();
}
async function speak(text, test = false) {
  if (!test && !spoken) return;
  const session = generation,
    job = new AbortController();
  speechJob = job;
  if (!test) jobs.show("Озвучиваю ответ");
  const listener =
    conversation && capture && !test && $("#interrupt").checked
      ? capture
      : null;
  if (listener) {
    listener.detect = interruptDetector(listener.noise);
    $("#hint").textContent = "Можно перебить · просто начните говорить";
  }
  let url;
  try {
    const parts = speechParts(text);
    const prepare = (part) =>
      call("/speak", { text: part }, job.signal).then(
        (blob) => ({ blob }),
        (error) => ({ error }),
      );
    if (!parts.length) return;
    let next = prepare(parts.shift());
    while (next) {
      const { blob, error } = await next;
      if (job.signal.aborted || (!test && !spoken) || session !== generation)
        return;
      if (error) throw error;
      url = URL.createObjectURL(blob);
      state("speak");
      playback = new Audio(url);
      next = parts.length ? prepare(parts.shift()) : null;
      await new Promise((resolve, reject) => {
        playback.onended = playback.onpause = resolve;
        playback.onerror = reject;
        job.signal.addEventListener("abort", resolve, { once: true });
        playback.play().catch(reject);
      });
      URL.revokeObjectURL(url);
      url = null;
      playback = null;
      if (job.signal.aborted) return;
    }
    if (capture && !job.signal.aborted)
      await new Promise((resolve) => {
        const timer = setTimeout(resolve, 200);
        job.signal.addEventListener(
          "abort",
          () => {
            clearTimeout(timer);
            resolve();
          },
          { once: true },
        );
      });
  } catch {
    if (job.signal.aborted || session !== generation) return;
    if (test)
      throw Error(
        "Не удалось воспроизвести голос. Проверьте аудиовыход или выберите системный голос.",
      );
    message(
      "Не удалось озвучить ответ. Проверьте голос системы и доступ к аудиовыходу.",
      "Система",
    );
  } finally {
    job.abort();
    if (listener) listener.detect = null;
    if (url) URL.revokeObjectURL(url);
    playback = null;
    speechJob = null;
    if (!test) jobs.show("");
  }
}
function working(value) {
  busy = value;
  provider.disabled = value;
  secret.disabled = value;
  for (const button of document.querySelectorAll(
    "#send,#clear,#help,#newChat,#historyButton,#openProfile,#editProfile,[data-ask],#appChoices button,#planActions button",
  ))
    button.disabled = value;
  mic.disabled = conversation || (value && !capture);
  chat.disabled = !conversation && (value || !!capture);
  wake.disabled = !info?.stt || conversation || value;
  if (!value) {
    state("idle");
    if (capture?.interrupted) {
      capture.interrupted = false;
      state("listen");
      $("#hint").textContent = "Слушаю вас…";
    } else if (capture) arm();
  }
}
function launchApp({ id, name, flatpak }) {
  return ask("Открой " + name, { id, name, flatpak });
}

function showChoices(apps, routines = false) {
  const group = document.createElement("div");
  group.id = "appChoices";
  group.setAttribute("role", "group");
  group.setAttribute(
    "aria-label",
    routines ? "Выберите сценарий" : "Выберите приложение для запуска",
  );
  for (const app of apps) {
    const button = document.createElement("button");
    button.disabled = busy;
    if (routines) {
      button.textContent = app;
      button.onclick = () => ask("Сценарий " + app, null, routines[app]);
      group.append(button);
      continue;
    }
    button.textContent = app.name + (app.flatpak ? " · Flatpak" : "");
    const id = document.createElement("small");
    id.textContent = app.id;
    button.append(id);
    button.onclick = () => launchApp(app);
    group.append(button);
  }
  const cancel = document.createElement("button");
  cancel.textContent = "Отмена";
  cancel.onclick = () => {
    group.remove();
    $("#input").focus();
  };
  group.append(cancel);
  $("#log").append(group);
  $(".scroll").scrollTop = $(".scroll").scrollHeight;
}

function showPlan(steps) {
  const panel = document.createElement("div");
  panel.id = "planActions";
  panel.setAttribute("role", "group");
  panel.setAttribute("aria-label", "Действия с планом");
  const save = document.createElement("button");
  save.textContent = "В сценарии";
  save.onclick = () => editRoutine(steps);
  const hint = document.createElement("small");
  hint.textContent = info.desktop
    ? "Каждый шаг требует подтверждения."
    : "Запуск действий с окнами доступен в приложении Qt.";
  panel.append(hint);
  if (info.desktop) {
    const run = document.createElement("button");
    run.className = "primary";
    run.textContent = "Выполнить…";
    run.onclick = () => ask("Выполнить показанный план", null, null, steps);
    panel.append(run);
  }
  panel.append(save);
  $("#log").append(panel);
  $(".scroll").scrollTop = $(".scroll").scrollHeight;
}

async function ask(text, app = null, routine, plan) {
  if (!text.trim() || busy || !info) return;
  if (capture && !wake.checked && !conversation) stop();
  const session = generation;
  working(true);
  state("normal");
  $("#appChoices")?.remove();
  $("#planActions")?.remove();
  message(text);
  if (!app) $("#input").value = "";
  try {
    if (
      !cloud() &&
      !downloading &&
      !info.available.length &&
      Date.now() - lastCheck > 5000
    )
      void refresh();
    const result = plan
      ? await jobs.run("/pilot", { steps: plan })
      : app
        ? await jobs.run("/apps", { launch: app })
        : await jobs.run("/ask", {
            ...journal.params(),
            routine,
            text,
            history,
            model: cloud() ? "openrouter/free" : models.value,
            key: cloud() ? secret.value.trim() : undefined,
          });
    if (result.cancelled) {
      message(
        result.text ||
          [
            ...(result.steps || []),
            "Задача остановлена. Уже переданные действия не отменены.",
          ].join("\n"),
        "Система",
      );
      return;
    }
    const local = app || result.appChoices ? " · локально" : "";
    message(result.text, "Джарвис  /  " + result.source + local);
    if (result.plan) showPlan(result.plan);
    if (result.appChoices) showChoices(result.appChoices);
    if (result.routineChoices)
      showChoices(result.routineChoices, result.routineVersions);
    if (
      !cloud() &&
      result.source === "Система" &&
      result.text.includes("Ollama") &&
      !downloading
    )
      await refresh();
    if (result.url) {
      const source = document.createElement("small");
      source.textContent = result.url;
      $("#log").lastElementChild.append(source);
    }
    if (
      result.conversation &&
      (cloud() || info.available.includes(result.source))
    ) {
      history.push(
        { role: "user", content: text.slice(0, 600) },
        { role: "assistant", content: result.text.slice(0, 600) },
      );
      if (history.length > 6) history.splice(0, 2);
    }
    journal.saved(result);
    if (session === generation) await speak(result.text);
  } catch (error) {
    message(
      app || plan
        ? error.message
        : "Запрос не выполнен. Проверьте, запущен ли Джарвис.",
      "Система",
    );
  } finally {
    working(false);
  }
}
$("#form").onsubmit = (event) => {
  event.preventDefault();
  ask($("#input").value);
};
document
  .querySelectorAll("[data-ask]")
  .forEach((b) => (b.onclick = () => ask(b.dataset.ask)));
$("#help").onclick = () => ask("Что ты умеешь?");

function stop() {
  generation++;
  recognition?.cancel();
  if (capture) {
    capture.decoder?.cancel();
    capture.stream.getTracks().forEach((t) => t.stop());
    capture.context.close();
  }
  capture = null;
  if (conversation) {
    cancelSpeech();
    audioEnabled(wasSpoken);
  }
  conversation = false;
  chat.setAttribute("aria-pressed", "false");
  chat.querySelector("span").textContent = "Голосовой чат";
  chat.title = "Начать разговор без обращения по имени";
  chat.disabled = busy;
  mic.disabled = busy;
  wake.disabled = !info?.stt || busy;
  wake.checked = false;
  level = 0;
  mic.setAttribute("aria-pressed", "false");
  $("#hint").textContent = "Микрофон выключен";
  if (!busy) state("idle");
}

function newDecoder() {
  return earlyRecognition((pcm, signal) => call("/listen", pcm, signal));
}

function arm() {
  capture.decoder?.cancel();
  capture.decoder = newDecoder();
  Object.assign(capture, { blocks: [], quiet: 0, heard: false });
  $("#hint").textContent = conversation
    ? "Чат включён · говорите без обращения"
    : wake.checked
      ? "Жду «Джарвис» или «Помощник»"
      : "Говорите · нажмите для остановки";
  state(wake.checked ? "idle" : "listen");
}

async function transcribe() {
  if (!capture || busy) return;
  const active = capture;
  const handsFree = wake.checked;
  const continuous = conversation || handsFree;
  const pcm = new Blob(active.blocks);
  const decoder = active.decoder;
  active.decoder = null;
  if (!continuous) stop();
  if (!pcm.size) return;
  working(true);
  state("easy");
  let text = "";
  try {
    recognition = decoder;
    jobs.show("Распознаю речь");
    const data = await recognition.finish(pcm);
    if (recognition.signal.aborted) return;
    if (continuous && active !== capture) return;
    text = data.text;
    if (
      handsFree &&
      !/^(джарвис|джервис|джар вис|джарвиз|помощник|jarvis)( |$)/i.test(text)
    )
      text = "";
    if (!continuous && !text)
      message("Не расслышал. Попробуйте ещё раз.", "Джарвис");
  } catch {
    if (recognition?.signal.aborted) return;
    stop();
    message("Не удалось распознать речь. Проверьте установку Vosk.", "Система");
  } finally {
    recognition = null;
    jobs.show("");
    working(false);
  }
  if (
    conversation &&
    /^(стоп чат|stop chat|end conversation|заверши разговор|закончи разговор|выключи голосовой чат)$/i.test(
      text,
    )
  ) {
    stop();
    return;
  }
  if (
    /^(?:(?:джарвис|джервис|помощник|jarvis) )?(?:стоп|stop|останови задачу|отмени задачу|stop task|cancel task)$/i.test(
      text,
    )
  ) {
    await jobs.stop();
    return;
  }
  if (text) await ask(text);
}

async function listen(talk = false) {
  if (!info?.stt || (talk && !info?.tts)) {
    if (!dialog.open) dialog.showModal();
    return;
  }
  if (capture && !busy) {
    arm();
    return;
  }
  if (opening || busy || capture) return;
  opening = true;
  if (info.platform === "darwin") void call("/warmup").catch(() => {});
  const session = ++generation;
  conversation = talk;
  if (talk) {
    wasSpoken = spoken;
    audioEnabled(true);
    chat.setAttribute("aria-pressed", "true");
    chat.querySelector("span").textContent = "Завершить";
    chat.title = "Завершить разговор и выключить микрофон";
  }
  wake.disabled = talk;
  mic.disabled = talk;
  chat.disabled = !talk;
  $("#hint").textContent = "Подключаю микрофон…";
  let context, stream;
  try {
    context = new AudioContext({ sampleRate: 16000 });
    await context.resume();
    await context.audioWorklet.addModule("/pcm.js");
    if (session !== generation) return;
    stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    if (session !== generation) return;
    const node = new AudioWorkletNode(context, "pcm");
    context.createMediaStreamSource(stream).connect(node);
    node.connect(context.destination);
    capture = { context, stream, node, noise: 0 };
    stream.getAudioTracks()[0].onended = () => {
      if (capture?.node === node) stop();
    };
    arm();
    mic.setAttribute("aria-pressed", "true");
    node.port.onmessage = ({ data }) => {
      if (capture?.node !== node) return;
      const c = capture;
      const canStop = jobs.active() && (conversation || wake.checked);
      if (busy && !canStop && !(conversation && c.detect && !c.interrupted))
        return;
      const rms = Math.sqrt(data.reduce((s, v) => s + v * v, 0) / data.length);
      if (busy && canStop) {
        void jobs.listen(data, rms, c.noise);
        return;
      }
      level = Math.min(1, rms / 4000);
      if (busy) {
        const onset = c.detect(data, rms);
        if (onset) {
          c.decoder?.cancel();
          c.decoder = newDecoder();
          Object.assign(c, {
            blocks: onset,
            heard: true,
            quiet: 0,
            interrupted: true,
            detect: null,
          });
          cancelSpeech();
        }
        return;
      }
      if (!c.heard && level <= 0.09) c.noise = c.noise * 0.9 + rms * 0.1;
      c.blocks.push(data);
      if (level > 0.09) {
        if (!c.heard) state("listen");
        c.heard = true;
        c.quiet = 0;
      } else c.quiet++;
      if ((wake.checked || conversation) && !c.heard && c.blocks.length > 10)
        c.blocks.shift();
      if (c.heard) c.decoder.feed(c.blocks, rms, c.noise);
      if (
        (c.heard && endOfPhrase(c.blocks.length, c.quiet)) ||
        c.blocks.length >= 900
      )
        transcribe();
    };
  } catch {
    if (session === generation) {
      stop();
      $("#hint").textContent = "Проверьте доступ к микрофону";
    }
  } finally {
    if (!capture || capture.context !== context) {
      stream?.getTracks().forEach((t) => t.stop());
      if (context && context.state !== "closed") context.close();
    }
    opening = false;
  }
}
chat.onclick = () => {
  if (!conversation) return listen(true);
  void jobs.stop();
  stop();
};
mic.onclick = () =>
  capture ? (wake.checked ? stop() : transcribe()) : listen();
wake.onchange = () => (wake.checked ? listen() : stop());
window.addEventListener("pagehide", stop);

setupWeather(call);
working(true);
await setupAccounts(
  call,
  () => {
    stop();
    secret.value = "";
  },
  () => busy || downloading,
);
const language = $("#speechLanguage"),
  getEnglish = $("#getEnglish");
function languageHint() {
  getEnglish.hidden = !!info.english || !info.stt;
  language.querySelector('[value="en"]').disabled = !info.english;
  $("#languageInfo").textContent = info.english
    ? "Распознавание на компьютере. В режиме «Авто» можно сказать «Включи Chrome» или «Open Firefox»."
    : "Пока доступен только русский. Английский распознаётся локально после загрузки Vosk.";
}
getEnglish.onclick = async () => {
  getEnglish.disabled = true;
  $("#languageInfo").textContent = "Скачиваю и проверяю модель Vosk…";
  try {
    info.english = (await call("/recognition", {})).english;
    languageHint();
  } catch (error) {
    $("#languageInfo").textContent = error.message;
  } finally {
    getEnglish.disabled = false;
  }
};
language.onchange = async () => {
  if (capture) stop();
  await journal.save({ language: language.value });
};
const savedProfile = await journal.init();
language.value = savedProfile.language || "auto";
$("#interrupt").checked = savedProfile.interrupt !== false;
$("#interrupt").onchange = () =>
  journal.save({ interrupt: $("#interrupt").checked });
light.checked = !!savedProfile.light;
await refresh(true);
applyLight();
if (savedProfile.audio && info?.tts) audioEnabled(true);
working(false);
if (info?.quick) void refresh();
let polling = false;
setInterval(async () => {
  if (
    polling ||
    busy ||
    (capture && (capture.heard || (!wake.checked && !conversation)))
  )
    return;
  polling = true;
  try {
    const events = await call("/events");
    for (const event of events) message(event, "Напоминание");
    if (events.length && !busy && spoken) {
      working(true);
      try {
        await speak("Напоминание. " + events.join(". "));
      } finally {
        working(false);
      }
    }
    if (
      phase === "error" ||
      (!cloud() &&
        !downloading &&
        !dialog.open &&
        !info?.available.length &&
        Date.now() - lastCheck > 10000)
    )
      await refresh();
  } catch {
    state("error");
  } finally {
    polling = false;
  }
}, 2000);
