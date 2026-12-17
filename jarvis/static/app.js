import { NeuralOrb } from "./neuralOrb.js";
import { OrbParams } from "./orbStates.js";

const $ = (selector) => document.querySelector(selector);
const dialog = $("dialog"),
  mic = $("#mic"),
  wake = $("#wake"),
  models = $("#models");
const history = [];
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
  $("canvas").hidden = light.checked;
  $(".fallback").hidden = !light.checked && !!orb;
  if (!light.checked) requestAnimationFrame(frame);
};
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
  if (!response.ok) throw Error(path);
  return path === "/speak" ? response.blob() : response.json();
}

function message(text, label) {
  $("#intro").hidden = true;
  const el = document.createElement("div");
  el.className = label ? "msg" : "msg me";
  if (label) {
    const source = document.createElement("small");
    source.textContent = label;
    el.append(source);
  }
  el.append(document.createTextNode(text));
  $("#log").append(el);
  $(".scroll").scrollTop = $(".scroll").scrollHeight;
}

function modelStatus() {
  const installed = info.available.includes(models.value);
  $("#engine").textContent = installed
    ? models.value.toUpperCase() + " · ЛОКАЛЬНО"
    : "БАЗОВЫЕ КОМАНДЫ";
  $("#install").textContent = installed
    ? "Модель установлена на этом компьютере."
    : "Для диалога запустите Ollama и выполните в терминале ollama pull " +
      models.value;
}
async function refresh() {
  try {
    info = await call("/status");
    const preferred = models.value || info.default;
    const selected = info.available.includes(preferred)
      ? preferred
      : info.available[0] || preferred;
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
    wake.disabled = !info.stt;
    if (!info.stt)
      $("#voiceInfo").textContent =
        "Для голоса запустите ./setup.sh и перезапустите Джарвиса.";
    $("#ttsInfo").textContent = info.tts
      ? "Озвучка ответов — eSpeak NG."
      : "Для озвучки установите espeak-ng.";
    if (phase === "error") state("idle");
    return true;
  } catch {
    state("error");
    $("#hint").textContent = "Перезапустите ./start.sh";
    return false;
  }
}
models.onchange = modelStatus;
$("#refresh").onclick = refresh;
$("#settings").onclick = () => dialog.showModal();
$("#close").onclick = () => dialog.close();
$("#clear").onclick = () => {
  history.length = 0;
  $("#log").replaceChildren();
  $("#intro").hidden = false;
};
$("#audio").onclick = () => {
  if (!info?.tts) return dialog.showModal();
  spoken = !spoken;
  $("#audio").setAttribute("aria-pressed", spoken);
  $("#slash").setAttribute("visibility", spoken ? "hidden" : "visible");
  if (!spoken && playback) playback.pause();
};

async function speak(text) {
  if (!spoken) return;
  let url;
  try {
    url = URL.createObjectURL(
      await call("/speak", { text: text.slice(0, 1500) }),
    );
    if (!spoken) return;
    state("speak");
    playback = new Audio(url);
    await new Promise((resolve, reject) => {
      playback.onended = playback.onpause = resolve;
      playback.onerror = reject;
      playback.play().catch(reject);
    });
  } catch {
    message(
      "Не удалось озвучить ответ. Проверьте eSpeak NG и разрешение браузера на звук.",
      "Система",
    );
  } finally {
    if (url) URL.revokeObjectURL(url);
    playback = null;
  }
}
function working(value) {
  busy = value;
  for (const button of document.querySelectorAll(
    "#send,#clear,#help,[data-ask]",
  ))
    button.disabled = value;
  mic.disabled = value && !capture;
  if (!value) {
    state("idle");
    if (capture) arm();
  }
}
async function ask(text) {
  if (!text.trim() || busy || !info) return;
  if (capture && !wake.checked) stop();
  working(true);
  state("normal");
  message(text);
  $("#input").value = "";
  try {
    const result = await call("/ask", { text, history, model: models.value });
    message(result.text, "Джарвис  /  " + result.source);
    if (result.source !== "Команда" && info.available.includes(result.source)) {
      history.push(
        { role: "user", content: text.slice(0, 600) },
        { role: "assistant", content: result.text.slice(0, 600) },
      );
      if (history.length > 6) history.splice(0, 2);
    }
    await speak(result.text);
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
  if (capture) {
    capture.stream.getTracks().forEach((t) => t.stop());
    capture.context.close();
  }
  capture = null;
  wake.checked = false;
  level = 0;
  mic.setAttribute("aria-pressed", "false");
  $("#hint").textContent = "Микрофон выключен";
  if (!busy) state("idle");
}
function arm() {
  Object.assign(capture, { blocks: [], quiet: 0, heard: false });
  $("#hint").textContent = wake.checked
    ? "Жду «Джарвис» или «Помощник»"
    : "Говорите · нажмите для остановки";
  state(wake.checked ? "idle" : "listen");
}
async function transcribe() {
  if (!capture || busy) return;
  const active = capture;
  const handsFree = wake.checked;
  const pcm = new Blob(active.blocks);
  if (!handsFree) stop();
  if (!pcm.size) return;
  working(true);
  state("easy");
  let text = "";
  try {
    const data = await call("/listen", pcm);
    if (handsFree && active !== capture) return;
    text = data.text;
    if (
      handsFree &&
      !/^(джарвис|джервис|джар вис|джарвиз|помощник)( |$)/i.test(text)
    )
      text = "";
    if (!handsFree && !text)
      message("Не расслышал. Попробуйте ещё раз.", "Джарвис");
  } catch {
    stop();
    message("Не удалось распознать речь. Проверьте установку Vosk.", "Система");
  } finally {
    working(false);
  }
  if (text) await ask(text);
}
async function listen() {
  if (!info?.stt) return dialog.showModal();
  if (capture && !busy) {
    arm();
    return;
  }
  if (opening || busy || capture) {
    wake.checked = !!capture;
    return;
  }
  opening = true;
  let context, stream;
  try {
    context = new AudioContext({ sampleRate: 16000 });
    await context.resume();
    await context.audioWorklet.addModule("/pcm.js");
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true },
    });
    const node = new AudioWorkletNode(context, "pcm");
    context.createMediaStreamSource(stream).connect(node);
    node.connect(context.destination);
    capture = { context, stream, node };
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
      if (wake.checked && !c.heard && c.blocks.length > 10) c.blocks.shift();
      if ((c.heard && c.quiet > 32) || c.blocks.length >= 900) transcribe();
    };
  } catch {
    stream?.getTracks().forEach((t) => t.stop());
    context?.close();
    wake.checked = false;
    $("#hint").textContent = "Проверьте доступ к микрофону";
    $("#voiceInfo").textContent =
      "Не удалось подключить микрофон. Проверьте разрешения браузера.";
  } finally {
    opening = false;
  }
}
mic.onclick = () =>
  capture ? (wake.checked ? stop() : transcribe()) : listen();
wake.onchange = () => (wake.checked ? listen() : stop());
window.addEventListener("pagehide", stop);

await refresh();
let polling = false;
setInterval(async () => {
  if (polling || busy || (capture && !wake.checked)) return;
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
    if (phase === "error") await refresh();
  } catch {
    state("error");
  } finally {
    polling = false;
  }
}, 2000);
