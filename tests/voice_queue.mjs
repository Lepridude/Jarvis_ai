import assert from "node:assert/strict";
import test from "node:test";
import { createTasks } from "../jarvis/static/tasks.js";

const elements = { "#taskBar": {}, "#taskStatus": {}, "#stopTask": {} };
globalThis.document = { querySelector: (id) => elements[id] };
globalThis.window = { addEventListener() {} };
const tick = () => new Promise(setImmediate);

function setup() {
  const packets = [];
  const requests = [];
  const stopped = [];
  const jobs = createTasks(
    async (path, data, signal, packet) => {
      if (path === "/listen-stop") {
        return new Promise((resolve) => packets.push({ ...packet, resolve }));
      }
      if (path === "/task") {
        if (data.action === "begin") return { id: requests.length + 1 };
        if (data.action === "stop") {
          stopped.push(data.id);
          return { stopped: true, pending: true };
        }
        return {};
      }
      return new Promise((resolve, reject) => {
        requests.push(resolve);
        signal.addEventListener("abort", () => reject(Error("abort")));
      });
    },
    () => {},
  );
  function phrase() {
    jobs.listen(new Int16Array(512), 800, 20);
    for (let i = 0; i < 9; i++) jobs.listen(new Int16Array(512), 0, 20);
  }
  return { jobs, phrase, packets, requests, stopped };
}

test("queue a second utterance while the first is decoding", async () => {
  const { jobs, phrase, packets, stopped } = setup();
  const task = jobs.run("/ask", {});
  await tick();
  phrase();
  phrase();
  assert.equal(packets.length, 1);
  for (let i = 0; i < 4; i++) {
    assert.equal(packets[i].first, i % 2 === 0);
    assert.equal(packets[i].final, i % 2 === 1);
    assert.equal(packets[i].job, 1);
    assert.deepEqual(stopped, []);
    packets[i].resolve(i === 3 ? { stop: true } : { candidate: true });
    await tick();
  }
  const result = await task;
  assert.deepEqual(stopped, [1]);
  assert.match(result.text, /Остановка запрошена/);
});

test("late stop command cannot interrupt the next job", async () => {
  const { jobs, phrase, packets, requests, stopped } = setup();
  const first = jobs.run("/ask", {});
  await tick();
  phrase();
  packets[0].resolve({ candidate: true });
  await tick();
  requests[0]({ text: "done" });
  await first;
  const second = jobs.run("/ask", {});
  await tick();
  packets[1].resolve({ stop: true });
  await tick();
  assert.deepEqual(stopped, []);
  requests[1]({ text: "second" });
  assert.deepEqual(await second, { text: "second" });
});
