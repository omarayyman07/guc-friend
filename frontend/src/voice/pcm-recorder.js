// Voice-mode recorder with PRE-ROLL (2026-11-18 voice overhaul).
//
// The old recorder only started once the VAD had heard ~250 ms of
// speech, so the first word of every turn was cut off before it reached
// Whisper. This one listens continuously while voice mode is open,
// keeping the last `preRollMs` of audio in memory (nothing leaves the
// browser until a turn ends). start() keeps that pre-roll, stop() returns
// the whole utterance as a 16 kHz mono 16-bit WAV -- Whisper's native
// format, ~32 KB per second.
//
// One recorder is reused for every turn of a session; dispose() releases
// the audio graph when voice mode ends.

const TARGET_RATE = 16000;

export function createPcmRecorder(
  stream,
  {
    preRollMs = 600,
    maxSeconds = 45,
    targetRate = TARGET_RATE,
    AudioContextImpl = typeof window !== "undefined" ? window.AudioContext || window.webkitAudioContext : null,
  } = {}
) {
  const ctx = new AudioContextImpl();
  const rate = ctx.sampleRate;
  const source = ctx.createMediaStreamSource(stream);
  // ScriptProcessorNode: deprecated but universally supported and plenty
  // for one mono mic stream; it must be connected to run. Its output
  // buffer is never written, so nothing is played back.
  const processor = ctx.createScriptProcessor(4096, 1, 1);
  source.connect(processor);
  processor.connect(ctx.destination);
  ctx.resume?.().catch?.(() => {});

  const preRollLimit = Math.round((preRollMs / 1000) * rate);
  const maxSamples = Math.round(maxSeconds * rate);

  let preRoll = []; // Float32Array chunks, newest last
  let preRollSize = 0;
  let turn = []; // chunks of the current turn
  let turnSize = 0;
  let recording = false;
  let disposed = false;

  processor.onaudioprocess = (event) => {
    if (disposed) return;
    const chunk = new Float32Array(event.inputBuffer.getChannelData(0)); // copy: the buffer is reused

    if (recording) {
      if (turnSize < maxSamples) {
        turn.push(chunk);
        turnSize += chunk.length;
      }
      return;
    }

    if (preRollLimit <= 0) return;
    preRoll.push(chunk);
    preRollSize += chunk.length;
    while (preRoll.length > 1 && preRollSize - preRoll[0].length >= preRollLimit) {
      preRollSize -= preRoll.shift().length;
    }
  };

  function start() {
    // Keep exactly the last `preRollMs` before speech was detected.
    const kept = concat(preRoll, preRollSize);
    const tail = kept.length > preRollLimit ? kept.subarray(kept.length - preRollLimit) : kept;
    turn = tail.length ? [tail] : [];
    turnSize = tail.length;
    preRoll = [];
    preRollSize = 0;
    recording = true;
  }

  function stop() {
    recording = false;
    const samples = concat(turn, turnSize).subarray(0, maxSamples);
    turn = [];
    turnSize = 0;
    return Promise.resolve(encodeWav(downsample(samples, rate, targetRate), targetRate));
  }

  function cancel() {
    recording = false;
    turn = [];
    turnSize = 0;
  }

  function dispose() {
    disposed = true;
    cancel();
    for (const node of [processor, source]) {
      try {
        node.disconnect();
      } catch {
        /* already disconnected */
      }
    }
    processor.onaudioprocess = null;
    try {
      ctx.close?.();
    } catch {
      /* already closed */
    }
  }

  return { start, stop, cancel, dispose };
}

function concat(chunks, size) {
  const out = new Float32Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    out.set(chunk, offset);
    offset += chunk.length;
  }
  return out;
}

// Linear-interpolation resampler; good enough for speech going to Whisper.
export function downsample(samples, fromRate, toRate) {
  if (fromRate === toRate) return samples;
  const length = Math.round((samples.length * toRate) / fromRate);
  const out = new Float32Array(length);
  const ratio = fromRate / toRate;
  for (let i = 0; i < length; i += 1) {
    const pos = i * ratio;
    const left = Math.floor(pos);
    const right = Math.min(left + 1, samples.length - 1);
    const frac = pos - left;
    out[i] = samples[left] * (1 - frac) + samples[right] * frac;
  }
  return out;
}

export function encodeWav(samples, sampleRate) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const write = (offset, text) => {
    for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i));
  };

  write(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  write(8, "WAVE");
  write(12, "fmt ");
  view.setUint32(16, 16, true); // fmt chunk size
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  write(36, "data");
  view.setUint32(40, samples.length * 2, true);

  let offset = 44;
  for (let i = 0; i < samples.length; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    offset += 2;
  }

  return new Blob([buffer], { type: "audio/wav" });
}
