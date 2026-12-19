import assert from "node:assert/strict";
import { createTasks } from "../jarvis/static/tasks.js";

const panel = { hidden: true };
const elements = { "#taskBar": panel, "#taskStatus": {}, "#stopTask": {} };
globalThis.document = { querySelector: (id) => elements[id] };
const events = {};
globalThis.window = { addEventListener: (type, cb) => (events[type] = cb) };

let count = 0,
  requests = 0,
  stops = 0;
const calls = [];
const jobs = createTasks(
  async (path, data, signal) => {
    if (path === "/listen-stop") return { stop: true };
    if (path === "/task") {
      if (data.action === "begin") return { id: ++count };
      if (data.action === "stop") {
        stops++;
        return { stopped: true, steps: ["1. OK"] };
      }
      return {};
    }
    requests++;
    assert.equal(data.job, count);
    return new Promise((resolve, reject) => {
      calls.push(resolve);
      signal.addEventListener("abort", () => reject(new Error("aborted")));
    });
  },
  () => {},
);

const before = jobs.run("/ask", {});
await jobs.stop();
assert.equal((await before).cancelled, true);
assert.equal(requests, 0);

const pending = jobs.run("/ask", {});
await new Promise(setImmediate);
events.keydown({ key: "Escape", preventDefault() {} });
assert.deepEqual(await pending, { cancelled: true, steps: ["1. OK"] });
assert.equal(panel.hidden, true);

const listening = jobs.run("/ask", {});
await new Promise(setImmediate);
await jobs.listen(new Int16Array(512), 800, 20);
for (let i = 0; i < 9; i++) await jobs.listen(new Int16Array(512), 0, 20);
assert.equal((await listening).cancelled, true);
assert.equal(stops, 3);

// Leaving before reservation completes must not start the action.
const reserving = jobs.run("/apps", {});
events.pagehide();
assert.equal((await reserving).cancelled, true);
assert.equal(requests, 2);
assert.equal(stops, 4);

const leaving = jobs.run("/ask", {});
await new Promise(setImmediate);
events.pagehide();
events.pagehide();
assert.deepEqual(await leaving, { cancelled: true, steps: ["1. OK"] });
events.pagehide();
assert.equal(stops, 5);

const last = jobs.run("/ask", {});
await new Promise(setImmediate);
calls.at(-1)({ text: "ok" });
assert.deepEqual(await last, { text: "ok" });
assert.equal(jobs.active(), false);

// Dropping a cancellation request must not let a status poll resume the task.
for (const losses of [1, 2]) {
  const attempts = [];
  const retrying = createTasks(
    async (path, data, signal) => {
      if (path === "/task") {
        if (data.action === "begin") return { id: "reserved" };
        attempts.push(data);
        if (attempts.length <= losses) throw Error("lost stop request");
        return { stopped: true, steps: ["1. OK"] };
      }
      return new Promise((_, reject) => {
        signal.addEventListener("abort", () => reject(Error("aborted")));
      });
    },
    () => {},
  );
  const task = retrying.run("/pilot", {});
  await new Promise(setImmediate);
  await retrying.stop();
  const result = await task;
  assert.equal(result.cancelled, true);
  assert.deepEqual(attempts, Array(2).fill({ action: "stop", id: "reserved" }));
  if (losses === 2) assert.match(result.text, /не подтвердил остановку/);
  else assert.deepEqual(result.steps, ["1. OK"]);
}
