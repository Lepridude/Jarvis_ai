// The AudioContext resamples the microphone to 16 kHz. Send 32 ms blocks.
class Recorder extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Int16Array(512);
    this.offset = 0;
  }
  process(inputs) {
    for (const sample of inputs[0][0] || []) {
      this.block[this.offset++] = Math.round(
        Math.max(-1, Math.min(1, sample)) * 32767,
      );
      if (this.offset === this.block.length) {
        this.port.postMessage(this.block);
        this.offset = 0;
      }
    }
    return true;
  }
}
registerProcessor("pcm", Recorder);
