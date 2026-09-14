import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { createVad } from "./vad";

// A controllable fake Web Audio graph: `setLevel(amplitude)` makes every
// subsequent getByteTimeDomainData() call return a signal whose RMS is
// (approximately) `amplitude` (0..1), so tests can simulate quiet room
// noise vs. real speech without any real audio hardware.
function installFakeAudioGraph() {
  let level = 0;

  class FakeAnalyser {
    constructor() {
      this.fftSize = 1024;
    }
    getByteTimeDomainData(buf) {
      // Alternate +level/-level around the 128 midpoint -> RMS ~= level.
      for (let i = 0; i < buf.length; i += 1) {
        const v = i % 2 === 0 ? level : -level;
        buf[i] = 128 + Math.round(v * 128);
      }
    }
  }

  class FakeAudioContext {
    constructor() {
      this.state = "running";
    }
    createMediaStreamSource() {
      return { connect() {}, disconnect() {} };
    }
    createAnalyser() {
      return new FakeAnalyser();
    }
    close() {
      this.state = "closed";
      return Promise.resolve();
    }
  }

  window.AudioContext = FakeAudioContext;
  window.webkitAudioContext = FakeAudioContext;

  return {
    setLevel: (v) => {
      level = v;
    },
  };
}

function makeFakeStream() {
  return { getTracks: () => [{ stop: vi.fn() }] };
}

describe("createVad", () => {
  let fake;

  beforeEach(() => {
    fake = installFakeAudioGraph();
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("does not fire speech events during the calibration window even if energy is above the base threshold", () => {
    fake.setLevel(0.05); // above the default 0.02 safety floor
    const onSpeechStart = vi.fn();

    const vad = createVad(makeFakeStream(), {
      onSpeechStart,
      calibrationMs: 500,
      minSpeechMs: 50,
    });

    vi.advanceTimersByTime(400); // still calibrating
    expect(onSpeechStart).not.toHaveBeenCalled();

    vad.stop();
  });

  it("raises the effective floor above measured ambient noise, so that same ambient level never triggers speech after calibration", () => {
    fake.setLevel(0.06); // a noisy room's ambient floor
    const onSpeechStart = vi.fn();

    const vad = createVad(makeFakeStream(), {
      onSpeechStart,
      calibrationMs: 500,
      minSpeechMs: 50,
      silenceMs: 100,
    });

    vi.advanceTimersByTime(550); // calibration completes
    expect(vad.noiseFloor).toBeGreaterThan(0.06);

    // Ambient noise continues at the same level post-calibration.
    vi.advanceTimersByTime(1000);
    expect(onSpeechStart).not.toHaveBeenCalled();

    vad.stop();
  });

  it("still detects real speech clearly louder than the calibrated ambient floor", () => {
    fake.setLevel(0.03); // quiet ambient noise
    const onSpeechStart = vi.fn();
    const onSpeechEnd = vi.fn();

    const vad = createVad(makeFakeStream(), {
      onSpeechStart,
      onSpeechEnd,
      calibrationMs: 500,
      minSpeechMs: 100,
      silenceMs: 200,
    });

    vi.advanceTimersByTime(550); // calibration completes against quiet noise

    fake.setLevel(0.5); // real speech, far louder than ambient
    vi.advanceTimersByTime(150);
    expect(onSpeechStart).toHaveBeenCalledTimes(1);

    fake.setLevel(0.03); // back to ambient
    vi.advanceTimersByTime(250);
    expect(onSpeechEnd).toHaveBeenCalledTimes(1);

    vad.stop();
  });

  it("never calibrates a floor below the absolute safety threshold, even in total silence", () => {
    fake.setLevel(0);

    const vad = createVad(makeFakeStream(), {
      threshold: 0.02,
      calibrationMs: 500,
    });

    vi.advanceTimersByTime(550);
    expect(vad.noiseFloor).toBeGreaterThanOrEqual(0.02);

    vad.stop();
  });

  it("echo gate multiplies the calibrated floor, not just the raw safety threshold", () => {
    fake.setLevel(0.08); // noisy room
    const onSpeechStart = vi.fn();

    const vad = createVad(makeFakeStream(), {
      onSpeechStart,
      calibrationMs: 500,
      minSpeechMs: 50,
      echoGateMultiplier: 3.5,
    });

    vi.advanceTimersByTime(550);
    const calibratedFloor = vad.noiseFloor;
    expect(calibratedFloor).toBeGreaterThan(0.08);

    vad.setEchoGate(true);

    // Energy comfortably above the calibrated (non-gated) floor, but
    // below floor * echoGateMultiplier -- must not trigger while gated.
    fake.setLevel(calibratedFloor * 1.5);
    vi.advanceTimersByTime(200);
    expect(onSpeechStart).not.toHaveBeenCalled();

    vad.stop();
  });
});
