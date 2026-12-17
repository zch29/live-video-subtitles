class PcmResampler {
  constructor(inputRate, outputRate) {
    this.inputRate = inputRate;
    this.outputRate = outputRate;
    this.remaining = inputRate;
    this.sum = 0;
  }

  push(input) {
    const output = [];
    for (const sample of input) {
      let width = this.outputRate;
      while (width > 0) {
        const count = Math.min(this.remaining, width);
        this.sum += sample * count;
        this.remaining -= count;
        width -= count;
        if (this.remaining === 0) {
          output.push(this.sum / this.inputRate);
          this.remaining = this.inputRate;
          this.sum = 0;
        }
      }
    }
    return Float32Array.from(output);
  }
}


class CaptionAudioTap extends AudioWorkletProcessor {
  constructor() {
    super();
    this.resampler = new PcmResampler(sampleRate, 16000);
    this.batch = new Float32Array(1024);
    this.offset = 0;
  }

  process(inputs) {
    const mono = inputs[0]?.[0];
    if (!mono) return true;
    for (const value of this.resampler.push(mono)) {
      this.batch[this.offset++] = value;
      if (this.offset === this.batch.length) {
        this.port.postMessage(this.batch, [this.batch.buffer]);
        this.batch = new Float32Array(1024);
        this.offset = 0;
      }
    }
    return true;
  }
}

registerProcessor('caption-audio-tap', CaptionAudioTap);
