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

const orb = NeuralOrb.create($("canvas"), 62000);
const params = new OrbParams();
let last = 0;
const light = $("#light");
light.onchange = () => {
  journal.save({ light: light.checked });
  applyLight();
};
function applyLight() {
  $("canvas").hidden = light.checked;
  $(".fallback").hidden = !light.checked && !!orb;
  if (!light.checked) requestAnimationFrame(frame);
}
function frame(now) {
  if (light.checked) return;
  if (!orb || orb.contextLost) {
    $(".fallback").hidden = false;
    return;
  }
  $(".fallback").hidden = true;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (now - last > (reduced ? 1000 : phase === "idle" ? 85 : 45) || !last) {
    const dt = (now - last) / 1000;
    last = now;
    orb.render({
      t: reduced ? 1 : now / 1000,
      dt: reduced ? 0 : dt,
      params: params.step(phase, dt),
      stateAge: (now - since) / 1000,
      amp: phase === "speak" ? 0.5 + 0.4 * Math.sin(now / 90) : 0,
      listen: level,
      sinceWake: Infinity,
      sinceDone: Infinity,
      accent: "#36cdff",
    });
  }
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

async function call(path, data = {}) {
  const pcm = path === "/listen";
  const response = await fetch(path, {
    method: "POST",
    headers: {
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
        [a.name, a.base, a.id].some((s) => s.toLowerCase().includes(q)),
      );
      status.textContent = items.length
        ? "Нажмите на программу для запуска · " + items.length
        : "Программы не найдены";
      list.replaceChildren(
        ...items.map((a) => {
          const b = document.createElement("button");
          b.textContent = a.name + (a.flatpak ? " · Flatpak" : "");
          b.title = a.id;
          b.onclick = () => {
            if (busy) return;
            panel.close();
            $("#pilotPanel").close();
            ask("Открой " + a.id, "Открой " + a.name);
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
  tempo = $("#tempo"),
  preview = $("#preview");
function speechHint() {
  const system = speaker.value === "system";
  const missing = !system && !info.speech.installed.includes(speaker.value);
  tempo.disabled = system;
  preview.textContent = missing
    ? "Скачать голос · 61 МБ и послушать"
    : "Сохранить и послушать";
  $("#ttsInfo").textContent = missing
    ? "Модель загрузится с Hugging Face один раз. Озвучка работает на компьютере."
    : system
      ? "Системная озвучка eSpeak NG."
      : "Piper · Голос работает локально. Для чтения ответов включите динамик.";
}
speaker.onchange = speechHint;
preview.onclick = async () => {
  if (busy || capture || opening) {
    $("#previewStatus").textContent =
      "Завершите голосовой чат или дождитесь ответа.";
    return;
  }
  preview.disabled = speaker.disabled = tempo.disabled = true;
  working(true);
  $("#previewStatus").textContent = "Подготавливаю голос…";
  try {
    info.speech = await call("/speech", {
      voice: speaker.value,
      speed: tempo.value,
    });
    info.tts =
      info.speech.system || info.speech.installed.includes(info.speech.voice);
    await speak(
      "Добрый вечер, сэр. Все системы в норме. Чем могу помочь?",
      true,
    );
    $("#previewStatus").textContent = "Голос сохранён.";
  } catch (error) {
    $("#previewStatus").textContent = error.message;
  } finally {
    preview.disabled = speaker.disabled = false;
    speechHint();
    working(false);
  }
};
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    info = await call("/status");
    $("#platform").textContent =
      info.distribution?.toUpperCase() ||
      { darwin: "macOS", win32: "WINDOWS", linux: "LINUX" }[info.platform] ||
      "DESKTOP";
    $("#desktopHint").hidden = info.desktop;
    $("#appSection").hidden = info.platform !== "linux";
    if (info.wayland) {
      $("#pilotGuide").textContent =
        "Wayland · Выберите доступное поле или окно и подтвердите действие. Если программа не предоставляет доступ, можно скопировать текст и нажать Ctrl+V.";
      $("#pilotMore").textContent =
        "Для анализа сохраните снимок окна, скачайте qwen3-vl:2b и выберите файл. Доступность действий зависит от программы.";

      $('[data-task^="Посмотри окно"]').textContent = "Выбрать снимок";
    }
    const preferred = info.available.includes(journal.preferred())
      ? journal.preferred()
      : models.value || journal.preferred() || info.default;
    const selected = info.available.includes(preferred)
      ? preferred
      : info.available[0] ||
        (info.models.includes(preferred) ? preferred : info.models[0]);
    models.replaceChildren(
      ...info.models.map(
        (id) =>
          new Option(
            id + (info.available.includes(id) ? " · установлена" : ""),
            id,
          ),
      ),
    );
    models.value = selected;
    modelStatus();
    wake.disabled = !info.stt || conversation || busy;
    if (!info.stt)
      $("#voiceInfo").textContent =
        "Для голоса запустите установщик Jarvis AI.";
    if (info.speech.supported) {
      $("#speechOptions").hidden = false;
      if (!configured) {
        speaker.value = info.speech.voice;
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
models.onchange = () => {
  modelStatus();
  journal.save({ model: models.value });
};
$("#download").onclick = async () => {
  downloading = true;
  const controls = [models, $("#download"), $("#refresh")];
  controls.forEach((el) => (el.disabled = true));
  $("#install").textContent =
    "Ollama загружает модель. Это может занять несколько минут…";
  try {
    await call("/download", { model: models.value });
    await journal.save({ model: models.value });
    await refresh();
  } catch (error) {
    $("#install").textContent = error.message;
  } finally {
    downloading = false;
    controls.forEach((el) => (el.disabled = false));
  }
};
$("#refresh").onclick = refresh;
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
  if (!spoken && playback) playback.pause();
}

async function speak(text, test = false) {
  if (!test && !spoken) return;
  const session = generation;
  let url;
  try {
    url = URL.createObjectURL(
      await call("/speak", { text: text.slice(0, 1500) }),
    );
    if ((!test && !spoken) || session !== generation) return;
    state("speak");
    playback = new Audio(url);
    await new Promise((resolve, reject) => {
      playback.onended = playback.onpause = resolve;
      playback.onerror = reject;
      playback.play().catch(reject);
    });
    if (capture) await new Promise((resolve) => setTimeout(resolve, 300));
  } catch {
    if (test)
      throw Error(
        "Не удалось воспроизвести голос. Проверьте аудиовыход или выберите системный голос.",
      );
    message(
      "Не удалось озвучить ответ. Проверьте голос системы и доступ к аудиовыходу.",
      "Система",
    );
  } finally {
    if (url) URL.revokeObjectURL(url);
    playback = null;
  }
}
function working(value) {
  busy = value;
  provider.disabled = value;
  secret.disabled = value;
  for (const button of document.querySelectorAll(
    "#send,#clear,#help,#newChat,#historyButton,#openProfile,#editProfile,[data-ask]",
  ))
    button.disabled = value;
  mic.disabled = conversation || (value && !capture);
  chat.disabled = !conversation && (value || !!capture);
  wake.disabled = !info?.stt || conversation || value;
  if (!value) {
    state("idle");
    if (capture) arm();
  }
}
async function ask(text, displayText = text) {
  if (!text.trim() || busy || !info) return;
  if (capture && !wake.checked && !conversation) stop();
  const session = generation;
  working(true);
  state("normal");
  message(displayText);
  $("#input").value = "";
  try {
    if (
      !cloud() &&
      !downloading &&
      !info.available.length &&
      Date.now() - lastCheck > 5000
    )
      void refresh();
    const result = await call("/ask", {
      ...journal.params(),
      text,
      history,
      model: cloud() ? "openrouter/free" : models.value,
      key: cloud() ? secret.value.trim() : undefined,
    });
    message(result.text, "Джарвис  /  " + result.source);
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
  } catch {
    message("Запрос не выполнен. Проверьте, запущен ли Джарвис.", "Система");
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
  if (capture) {
    capture.stream.getTracks().forEach((t) => t.stop());
    capture.context.close();
  }
  capture = null;
  if (conversation) {
    playback?.pause();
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

function arm() {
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
  if (!continuous) stop();
  if (!pcm.size) return;
  working(true);
  state("easy");
  let text = "";
  try {
    const data = await call("/listen", pcm);
    if (continuous && active !== capture) return;
    text = data.text;
    if (
      handsFree &&
      !/^(джарвис|джервис|джар вис|джарвиз|помощник)( |$)/i.test(text)
    )
      text = "";
    if (!continuous && !text)
      message("Не расслышал. Попробуйте ещё раз.", "Джарвис");
  } catch {
    stop();
    message("Не удалось распознать речь. Проверьте установку Vosk.", "Система");
  } finally {
    working(false);
  }
  if (
    conversation &&
    /^(стоп чат|заверши разговор|закончи разговор|выключи голосовой чат)$/i.test(
      text,
    )
  ) {
    stop();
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
      audio: { channelCount: 1, echoCancellation: true },
    });
    if (session !== generation) return;
    const node = new AudioWorkletNode(context, "pcm");
    context.createMediaStreamSource(stream).connect(node);
    node.connect(context.destination);
    capture = { context, stream, node };
    stream.getAudioTracks()[0].onended = () => {
      if (capture?.node === node) stop();
    };
    arm();
    mic.setAttribute("aria-pressed", "true");
    node.port.onmessage = ({ data }) => {
      if (busy || capture?.node !== node) return;
      const c = capture;
      level = Math.min(
        1,
        Math.sqrt(data.reduce((s, v) => s + v * v, 0) / data.length) / 4000,
      );
      c.blocks.push(data);
      if (level > 0.09) {
        if (!c.heard) state("listen");
        c.heard = true;
        c.quiet = 0;
      } else c.quiet++;
      if ((wake.checked || conversation) && !c.heard && c.blocks.length > 10)
        c.blocks.shift();
      if ((c.heard && c.quiet > 32) || c.blocks.length >= 900) transcribe();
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
chat.onclick = () => (conversation ? stop() : listen(true));
mic.onclick = () =>
  capture ? (wake.checked ? stop() : transcribe()) : listen();
wake.onchange = () => (wake.checked ? listen() : stop());
window.addEventListener("pagehide", stop);

setupWeather(call);
working(true);
const savedProfile = await journal.init();
if (savedProfile.light) {
  light.checked = true;
  applyLight();
}
await refresh();
if (savedProfile.audio && info?.tts) audioEnabled(true);
working(false);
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
