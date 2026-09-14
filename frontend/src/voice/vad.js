// Browser voice-activity detection: Web Audio AnalyserNode over the mic
// stream, RMS energy sampled on a timer. No dependency.
//
// A fixed global energy threshold doesn't work across real rooms -- a
// quiet bedroom and a noisy hallway have wildly different ambient
// levels, and one static number either misses quiet speech or fires on
// background noise (fans, traffic, room echo). So the first
// `calibrationMs` after starting are spent *listening only* (no speech
// detection at all) to measure this session's actual ambient noise;
// the real detection threshold is then set comfortably above that
// measured floor -- `threshold` is just the absolute safety minimum,
// never the whole story. Calibration runs once per session (not per
// turn), since a fixed ~0.5s tax on every single turn would make the
// hands-free back-and-forth feel sluggish for no benefit -- the room's
// noise floor doesn't normally change mid-conversation.
//
// Emits onSpeechStart after `minSpeechMs` of continuous above-threshold
// energy, and onSpeechEnd after `silenceMs` of continuous below-threshold
// energy following speech. `setEchoGate(true)` raises the effective
// threshold while the assistant is speaking so its own audio (leaking
// through the mic despite echoCancellation) doesn't count as the user.

export function createVad(
  stream,
  {
    onSpeechStart,
    onSpeechEnd,
    onEnergy,
    threshold = 0.02,
    calibrationMs = 500,
    noiseMargin = 2.5,
    echoGateMultiplier = 3.5,
    minSpeechMs = 250,
    silenceMs = 900,
    sampleMs = 50,
  } = {}
) {
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  const ctx = new AudioCtx();
  const source = ctx.createMediaStreamSource(stream);
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 1024;
  source.connect(analyser);

  const buf = new Uint8Array(analyser.fftSize);

  let echoGate = false;
  let speaking = false;
  let aboveSince = null;
  let belowSince = null;
  let stopped = false;

  // Calibration state: while `calibrating`, samples accumulate and no
  // speech event can fire. `floor` starts at the absolute safety
  // minimum and is raised once calibration completes.
  let calibrating = true;
  let floor = threshold;
  const calibrationSamples = [];
  const calibrationEndsAt = Date.now() + calibrationMs;

  function rms() {
    analyser.getByteTimeDomainData(buf);
    let sum = 0;
    for (let i = 0; i < buf.length; i += 1) {
      const v = (buf[i] - 128) / 128;
      sum += v * v;
    }
    return Math.sqrt(sum / buf.length);
  }

  function finishCalibration() {
    calibrating = false;

    if (calibrationSamples.length === 0) return;

    const peak = Math.max(...calibrationSamples);
    const avg = calibrationSamples.reduce((sum, v) => sum + v, 0) / calibrationSamples.length;

    // Comfortably above whatever ambient noise was actually measured,
    // but never below the absolute safety floor.
    floor = Math.max(threshold, peak * noiseMargin, avg * noiseMargin * 1.5);
  }

  const timer = setInterval(() => {
    if (stopped) return;

    const energy = rms();
    if (onEnergy) onEnergy(energy);

    if (calibrating) {
      calibrationSamples.push(energy);
      if (Date.now() >= calibrationEndsAt) finishCalibration();
      return;
    }

    const effectiveThreshold = echoGate ? floor * echoGateMultiplier : floor;
    const now = Date.now();

    if (energy >= effectiveThreshold) {
      belowSince = null;
      if (aboveSince === null) aboveSince = now;

      if (!speaking && now - aboveSince >= minSpeechMs) {
        speaking = true;
        onSpeechStart?.();
      }
    } else {
      aboveSince = null;
      if (speaking) {
        if (belowSince === null) belowSince = now;
        if (now - belowSince >= silenceMs) {
          speaking = false;
          belowSince = null;
          onSpeechEnd?.();
        }
      }
    }
  }, sampleMs);

  return {
    setEchoGate(on) {
      echoGate = on;
      // Reset detection state so the gate change can't strand a
      // half-counted speech/silence run.
      aboveSince = null;
      belowSince = null;
    },
    get isSpeaking() {
      return speaking;
    },
    get noiseFloor() {
      return floor;
    },
    stop() {
      stopped = true;
      clearInterval(timer);
      try {
        source.disconnect();
      } catch {
        /* already disconnected */
      }
      if (ctx.state !== "closed") ctx.close().catch(() => {});
    },
  };
}
