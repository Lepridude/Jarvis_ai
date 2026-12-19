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
    // A lost stop reply must never restart the heartbeat. Retrying the
    // same job ID is idempotent and cannot cancel the next task.
    for (let attempt = 0; attempt < 2; attempt++) {
      const request = new AbortController();
      const timeout = setTimeout(() => request.abort(), 350);
      try {
        const result = await call(
          "/task",
          { action: "stop", id: task.id },
          request.signal,
        );
        if (active !== task) return;
        if (result.stopped) {
          task.steps = result.steps;
          task.pending = result.pending;
          task.controller.abort();
          return;
        }
        if (result.done) return; // The original request carries its final result.
      } catch {
        if (active !== task) return;
      } finally {
        clearTimeout(timeout);
      }
    }
    task.unconfirmed = true;
    task.controller.abort();
  }
  button.onclick = stop;
  window.addEventListener("pagehide", stop);
  window.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.repeat || panel.hidden) return;
    event.preventDefault();
    stop();
  });
  async function run(path, data) {
    const task = {
      controller: new AbortController(),
      blocks: [],
      queue: [],
      quiet: 0,
      sent: 0,
    };
    active = task;
    show("Обрабатываю запрос…");
    let timer;
    async function poll() {
      if (active !== task || task.stopping) return;
      try {
        const background = document.hidden;
        const state = await call("/task", {
          action: "status",
          id: task.id,
          background,
        });

        if (active !== task || task.stopping || state.done) return;
        task.steps = state.steps;
        show(
          state.steps?.length
            ? "Готово шагов — " + state.steps.length + " · " + state.stage
            : state.stage,
        );
        if (background && document.hidden) {
          void poll();
          return;
        }
      } catch {
        // The original request reports connection failures.
      }
      if (active === task) timer = setTimeout(poll, 500);
    }
    try {
      task.id = (await call("/task", { action: "begin" })).id;
      if (task.stopping) {
        // No work has been dispatched. An unused reservation also expires.
        void call("/task", { action: "stop", id: task.id }).catch(() => {});
        return { cancelled: true };
      }
      timer = setTimeout(poll, 350);
      if (task.queue.length) void drain(task);
      return await call(
        path,
        { ...data, job: task.id },
        task.controller.signal,
      );
    } catch (error) {
      if (!task.controller.signal.aborted) throw error;
      if (task.pending || task.unconfirmed)
        return {
          cancelled: true,
          text: [
            ...(task.steps || []),
            task.unconfirmed
              ? "Сервер не подтвердил остановку. Связь с задачей прервана. Проверьте результат."
              : "Остановка запрошена. Уже переданная операция может завершиться.",
          ].join("\n"),
        };
      return { cancelled: true, steps: task.steps };
    } finally {
      clearTimeout(timer);
      active = null;
      show("");
    }
  }
  // Capture continues while a previous chunk is being decoded. Cap queued
  // audio at four seconds and never splice a dropped chunk into a phrase.
  async function drain(task) {
    if (task.decoding || !task.id) return;
    task.decoding = true;
    try {
      while (active === task && !task.stopping && task.queue.length) {
        const packet = task.queue.shift();
        if (task.skip && !packet.first) continue;
        task.skip = false;
        try {
          const result = await call(
            "/listen-stop",
            packet.pcm,
            task.controller.signal,
            { job: task.id, first: packet.first, final: packet.final },
          );
          if (active !== task || task.stopping) return;
          if (packet.final && result.stop) return await stop();
          if (result.candidate) show("Проверяю команду остановки…");
        } catch {
          task.skip = true;
          if (active === task && !task.stopping)
            show("Для остановки нажмите Esc");
        }
      }
    } finally {
      task.decoding = false;
    }
  }
  function listen(data, rms, noise) {
    const task = active;
    if (!task || task.stopping) return;
    if (rms > Math.max(360, noise * 2.5)) {
      task.heard = true;
      task.quiet = 0;
    } else task.quiet++;
    task.blocks.push(data);
    if (!task.heard) {
      if (task.blocks.length > 6) task.blocks.shift();
      return;
    }
    const final = task.quiet >= 9 || task.sent + task.blocks.length >= 120;
    if (!final && task.blocks.length < 8) return;
    const pcm = new Blob(task.blocks);
    task.queue.push({ pcm, first: task.sent === 0, final });
    if (task.queue.reduce((n, packet) => n + packet.pcm.size, 0) > 128000) {
      task.queue.shift();
      while (task.queue.length && !task.queue[0].first) task.queue.shift();
      task.skip = true;
    }
    task.sent = final ? 0 : task.sent + task.blocks.length;
    task.blocks = [];
    task.heard = !final;
    return drain(task);
  }
  return { run, stop, listen, active: () => !!active, show };
}
