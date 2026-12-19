// 16 kHz mono, 512 samples per packet. Keep the onset even while TTS is busy.
export function interruptDetector(noise = 0) {
  const blocks = [],
    votes = [];
  const floor = Math.min(1500, Math.max(440, noise * 2.8));
  return function push(block, rms) {
    blocks.push(block);
    if (blocks.length > 12) blocks.shift();
    let crossings = 0,
      peak = 0;
    for (let i = 1; i < block.length; i++) {
      if (block[i] < 0 !== block[i - 1] < 0) crossings++;
      peak = Math.max(peak, Math.abs(block[i]));
    }
    // Ignore isolated clicks, DC and high frequency hiss.
    votes.push(
      rms >= floor && crossings >= 3 && crossings < 180 && peak < rms * 12,
    );
    if (votes.length > 6) votes.shift();
    return votes.filter(Boolean).length >= 4 ? blocks.slice() : null;
  };
}

// Prepare a short first phrase while the remainder stays cancellable.
export function speechParts(text) {
  const parts = [];
  let rest = text
    .replace(/```[\s\S]*?(?:```|$)/g, " Код приведён в чате. ")
    .trim()
    .slice(0, 1500);
  while (rest) {
    const max = parts.length ? 380 : 165;
    let end = rest.length;
    if (end > max) {
      const head = rest.slice(0, max);
      const phrase = Math.max(
        head.lastIndexOf(". "),
        head.lastIndexOf("? "),
        head.lastIndexOf("! "),
        head.lastIndexOf("\n"),
      );
      end = phrase >= max / 3 ? phrase + 1 : head.lastIndexOf(" ");
      if (end < 1) end = max;
    }
    parts.push(rest.slice(0, end));
    rest = rest.slice(end).trimStart();
  }
  return parts;
}

// Short commands end sooner. Keep more room for pauses in longer dictation.
export function endOfPhrase(blocks, quiet) {
  return blocks >= 900 || quiet >= (blocks - quiet < 100 ? 19 : 33);
}

// One speculative Vosk pass per utterance. Only finish() can return text.
// Even a soft continuation below the normal speech threshold invalidates it.
export function earlyRecognition(decode) {
  const controller = new AbortController();
  let quiet = 0,
    pending,
    attempted = false;
  function cancel() {
    controller.abort();
    pending = null;
  }
  return {
    cancel,
    feed(blocks, rms, noise) {
      if (controller.signal.aborted) return;
      const threshold = Math.min(150, Math.max(35, noise * 1.8));
      if (rms > threshold) {
        quiet = 0;
        if (pending) {
          pending.controller.abort();
          pending = null;
        }
        return;
      }
      // Eight 32 ms blocks leave 352–800 ms before normal end-of-phrase.
      if (++quiet !== 8 || attempted || blocks.length < 14) return;
      attempted = true;
      const trial = new AbortController();
      controller.signal.addEventListener("abort", () => trial.abort(), {
        once: true,
      });
      pending = {
        controller: trial,
        result: decode(new Blob(blocks), trial.signal).catch(() => null),
      };
    },
    async finish(pcm) {
      const result = pending && (await pending.result);
      if (controller.signal.aborted) return null;
      if (result?.text) return result;
      return decode(pcm, controller.signal);
    },
    signal: controller.signal,
  };
}
