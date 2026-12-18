// Only the active task may consume a stop command, even after a slow decode.
export function createTasks(call, cancelSpeech) {
  const panel = document.querySelector("#taskBar"),
    status = document.querySelector("#taskStatus"),
    button = document.querySelector("#stopTask");
  let active;
  function show(label) {
    status.textContent = label;
    panel.hidden = !label;
  }
  async function stop() {
    cancelSpeech();
    const task = active;
    if (!task || task.stopping) return;
    task.stopping = true;
    show("Останавливаю…");
    if (!task.id) return;
    try {
      const result = await call("/task", { action: "stop", id: task.id });
      if (active !== task || !result.stopped) return;
      task.steps = result.steps;
      task.controller.abort();
    } catch {
      if (active === task) {
        task.stopping = false;
        show("Отмена не подтверждена. Повторите.");
      }
    }
  }
  button.onclick = stop;
  window.addEventListener("pagehide", stop);
  window.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.repeat || panel.hidden) return;
    event.preventDefault();
    stop();
  });
  async function run(path, data) {
    const task = { controller: new AbortController(), blocks: [], quiet: 0 };
    active = task;
    show("Обрабатываю запрос…");
    let timer;
    async function poll() {
      if (active !== task || task.stopping) return;
      try {
        const state = await call("/task", { action: "status", id: task.id });
        if (active !== task || task.stopping || state.done) return;
        show(state.stage);
      } catch {
        // The original request reports connection failures.
      }
      if (active === task) timer = setTimeout(poll, 450);
    }
    try {
      task.id = (await call("/task", { action: "begin" })).id;
      if (task.stopping) {
        await call("/task", { action: "stop", id: task.id });
        return { cancelled: true };
      }
      timer = setTimeout(poll, 350);
      return await call(
        path,
        { ...data, job: task.id },
        task.controller.signal,
      );
    } catch (error) {
      if (!task.controller.signal.aborted) throw error;
      return { cancelled: true, steps: task.steps };
    } finally {
      clearTimeout(timer);
      active = null;
      show("");
    }
  }
  async function listen(data, rms, noise) {
    const task = active;
    if (!task || task.stopping || task.decoding) return;
    if (rms > Math.max(360, noise * 2.5)) {
      task.heard = true;
      task.quiet = 0;
    } else task.quiet++;
    task.blocks.push(data);
    if (!task.heard && task.blocks.length > 6) task.blocks.shift();
    if (task.blocks.length < 90 && (!task.heard || task.quiet < 9)) return;
    const pcm = new Blob(task.blocks);
    task.blocks = [];
    task.heard = false;
    task.decoding = true;
    try {
      const result = await call("/listen-stop", pcm);
      if (active === task && result.stop) await stop();
    } catch {
      if (active === task) show("Для остановки нажмите Esc");
    } finally {
      task.decoding = false;
    }
  }
  return { run, stop, listen, active: () => !!active, show };
}
