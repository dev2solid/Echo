// Accumulate 40 ms of mono audio before crossing the worklet boundary.
class Microphone extends AudioWorkletProcessor {
  buffer = new Int16Array(640)
  offset = 0
  process(inputs) {
    for (const value of inputs[0][0] || []) {
      this.buffer[this.offset++] = Math.max(-32768, Math.min(32767, value * 32768))
      if (this.offset === this.buffer.length) {
        this.port.postMessage(this.buffer)
        this.offset = 0
      }
    }
    return true
  }
}
registerProcessor('microphone', Microphone)
