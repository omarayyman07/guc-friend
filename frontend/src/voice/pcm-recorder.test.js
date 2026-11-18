import { describe, it, expect, vi } from "vitest";
import { createPcmRecorder, encodeWav, downsample } from "./pcm-recorder";

// A fake AudioContext whose ScriptProcessor we can feed by hand.
function makeFakeAudio(sampleRate = 16000) {
  const nodes = [];
  let processor = null;
  const ctx = {
    sampleRate,
    state: "running",
    close: vi.fn(() => {
      ctx.state = "closed";
      return Promise.resolve();
    }),
    resume: vi.fn(() => Promise.resolve()),
    destination: {},
    createMediaStreamSource: vi.fn(() => {
      const node = { connect: vi.fn(), disconnect: vi.fn() };
      nodes.push(node);
      return node;
    }),
    createScriptProcessor: vi.fn(() => {
      processor = { connect: vi.fn(), disconnect: vi.fn(), onaudioprocess: null };
      nodes.push(processor);
      return processor;
    }),
  };
  function AudioContextImpl() {
    return ctx;
  }
  function feed(value, seconds) {
    const total = Math.round(seconds * sampleRate);
    for (let done = 0; done < total; done += 4096) {
      const n = Math.min(4096, total - done);
      const data = new Float32Array(n).fill(value);
      processor.onaudioprocess({ inputBuffer: { getChannelData: () => data } });
    }
  }
  return { AudioContextImpl, ctx, nodes, feed };
}

async function decodeWav(blob) {
  const buf = await blob.arrayBuffer();
  const view = new DataView(buf);
  const text = (o, n) => String.fromCharCode(...new Uint8Array(buf, o, n));
  const samples = new Int16Array(buf, 44);
  return {
    riff: text(0, 4),
    wave: text(8, 4),
    format: view.getUint16(20, true),
    channels: view.getUint16(22, true),
    rate: view.getUint32(24, true),
    bits: view.getUint16(34, true),
    samples,
  };
}

describe("pcm-recorder", () => {
  it("includes audio captured just before start() (pre-roll)", async () => {
    const audio = makeFakeAudio();
    const rec = createPcmRecorder({}, { AudioContextImpl: audio.AudioContextImpl, preRollMs: 600 });

    audio.feed(0.5, 1.0); // background before the user starts talking
    rec.start();
    audio.feed(-0.5, 0.5);
    const wav = await decodeWav(await rec.stop());

    // ~0.6 s of the pre-start audio, then the speech.
    const preRollSamples = Array.from(wav.samples).filter((v) => v > 0).length;
    expect(preRollSamples).toBeGreaterThan(9500); // 0.6 s at 16 kHz = 9600
    expect(preRollSamples).toBeLessThan(9700);
    expect(wav.samples[0]).toBeGreaterThan(0);
    expect(wav.samples[wav.samples.length - 1]).toBeLessThan(0);
    const seconds = wav.samples.length / 16000;
    expect(seconds).toBeGreaterThan(1.0);
    expect(seconds).toBeLessThan(1.3);
  });

  it("writes a 16 kHz mono 16-bit PCM WAV", async () => {
    const wav = await decodeWav(encodeWav(new Float32Array([0, 0.5, -0.5]), 16000));
    expect(wav.riff).toBe("RIFF");
    expect(wav.wave).toBe("WAVE");
    expect(wav.format).toBe(1);
    expect(wav.channels).toBe(1);
    expect(wav.rate).toBe(16000);
    expect(wav.bits).toBe(16);
    expect(Array.from(wav.samples)).toEqual([0, 16383, -16384]);
  });

  it("downsamples 48 kHz to 16 kHz", () => {
    expect(downsample(new Float32Array(48000), 48000, 16000).length).toBe(16000);
  });

  it("resamples the mic rate to 16 kHz", async () => {
    const audio = makeFakeAudio(48000);
    const rec = createPcmRecorder({}, { AudioContextImpl: audio.AudioContextImpl, preRollMs: 0 });
    rec.start();
    audio.feed(0.2, 1.0);
    const wav = await decodeWav(await rec.stop());
    expect(wav.rate).toBe(16000);
    expect(Math.abs(wav.samples.length - 16000)).toBeLessThan(400);
  });

  it("caps a turn at maxSeconds", async () => {
    const audio = makeFakeAudio();
    const rec = createPcmRecorder({}, { AudioContextImpl: audio.AudioContextImpl, preRollMs: 0, maxSeconds: 2 });
    rec.start();
    audio.feed(0.1, 5);
    const wav = await decodeWav(await rec.stop());
    expect(wav.samples.length / 16000).toBeLessThanOrEqual(2.3);
  });

  it("can record several turns in a row", async () => {
    const audio = makeFakeAudio();
    const rec = createPcmRecorder({}, { AudioContextImpl: audio.AudioContextImpl, preRollMs: 0 });
    rec.start();
    audio.feed(0.3, 0.5);
    const first = await decodeWav(await rec.stop());
    rec.start();
    audio.feed(-0.3, 0.5);
    const second = await decodeWav(await rec.stop());
    expect(first.samples[0]).toBeGreaterThan(0);
    expect(second.samples[second.samples.length - 1]).toBeLessThan(0);
  });

  it("cancel() discards the turn, dispose() releases the audio graph", async () => {
    const audio = makeFakeAudio();
    const rec = createPcmRecorder({}, { AudioContextImpl: audio.AudioContextImpl });
    rec.start();
    audio.feed(0.3, 0.3);
    rec.cancel();
    rec.dispose();
    audio.nodes.forEach((node) => expect(node.disconnect).toHaveBeenCalled());
    expect(audio.ctx.close).toHaveBeenCalled();
  });
});
