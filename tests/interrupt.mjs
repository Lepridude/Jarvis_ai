import assert from "node:assert/strict";
import { interruptDetector } from "../jarvis/static/interrupt.js";
const quiet = new Int16Array(512);
const speech = Int16Array.from(quiet, (_, i) =>
  Math.round(1600 * Math.sin(i / 10)),
);
const detector = interruptDetector(80);
for (let i = 0; i < 400; i++) assert.equal(detector(quiet, 0), null);
assert.equal(detector(speech, 1100), null);
for (let i = 0; i < 10; i++) assert.equal(detector(quiet, 0), null);
for (let i = 0; i < 3; i++) assert.equal(detector(speech, 1100), null);
const packets = detector(speech, 1100);
assert.equal(packets.length, 12);
assert.equal(packets[8], speech);
const noisy = interruptDetector(360);
for (let i = 0; i < 30; i++) assert.equal(noisy(speech, 750), null);
import { speechParts } from "../jarvis/static/interrupt.js";
const parts = speechParts(
  "Проверка работы речевого интерфейса и вопрос ассистенту. ".repeat(12),
);
assert(parts.length > 2 && parts[0].length <= 165);
assert.equal(parts.join(" ").trim().split("Проверка").length, 13);
import { endOfPhrase } from "../jarvis/static/interrupt.js";
assert.equal(endOfPhrase(79, 18), false);
assert.equal(endOfPhrase(80, 19), true);
assert.equal(endOfPhrase(240, 32), false);
assert.equal(endOfPhrase(241, 33), true);
assert.equal(endOfPhrase(900, 0), true);
