import assert from "node:assert/strict";
import test from "node:test";
import { earlyRecognition } from "../jarvis/static/interrupt.js";

const block = new Int16Array(512);

function utterance(decode) {
  const decoder = earlyRecognition(decode);
  const blocks = Array(14).fill(block);
  const feed = (rms, n = 1) => {
    for (let i = 0; i < n; i++) {
      blocks.push(block);
      decoder.feed(blocks, rms, 20);
    }
  };
  return { decoder, feed, pcm: () => new Blob(blocks) };
}

test("Vosk gets a single early request while the room stays quiet", async () => {
  const calls = [];
  const { decoder, feed, pcm } = utterance(async (sample) => {
    calls.push(sample.size);
    return { text: "который час" };
  });
  feed(900);
  feed(10, 7);
  assert.deepEqual(calls, []);
  feed(10);
  const size = pcm().size;
  assert.deepEqual(calls, [size]);
  feed(10, 11);
  assert.equal((await decoder.finish(pcm())).text, "который час");
  assert.deepEqual(calls, [size]);
});

test("even a quiet last word discards the first transcript", async () => {
  const calls = [];
  const { decoder, feed, pcm } = utterance(async (sample, signal) => {
    calls.push({ signal, size: sample.size });
    return { text: calls.length === 1 ? "стоп" : "стоп музыка" };
  });
  feed(0, 9);
  await Promise.resolve();
  feed(110);
  assert.equal(calls[0].signal.aborted, true);
  feed(0, 20);
  assert.equal(calls.length, 1);
  assert.equal((await decoder.finish(pcm())).text, "стоп музыка");
  assert.equal(calls[1].size, pcm().size);
});

test("cancellation during an early pass ignores even a late successful reply", async () => {
  let complete;
  const { decoder, feed, pcm } = utterance(
    () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  );
  feed(0, 8);
  const result = decoder.finish(pcm());
  decoder.cancel();
  complete({ text: "сценарий утро" });
  assert.equal(await result, null);
});

test("empty or failed trials fall back to the full utterance", async () => {
  for (const fail of [true, false]) {
    let calls = 0;
    const { decoder, feed, pcm } = utterance(async (sample) => {
      if (++calls === 1) {
        if (fail) throw Error("offline");
        return { text: "" };
      }
      return { text: String(sample.size) };
    });
    feed(8, 24);
    assert.equal((await decoder.finish(pcm())).text, String(pcm().size));
    assert.equal(calls, 2);
  }
});
