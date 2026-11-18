import { describe, it, expect, vi, beforeEach } from "vitest";
import { createVoiceController, VoiceState } from "./controller";

// --- Fakes for every injected dependency (no browser audio, no net) ---

function makeFakeStream() {
  const tracks = [{ stop: vi.fn() }];
  return { getTracks: () => tracks, _tracks: tracks };
}

function makeFakeRecorder() {
  let blob = new Blob([new Uint8Array(4000)], { type: "audio/webm" });
  return {
    start: vi.fn(),
    stop: vi.fn(() => Promise.resolve(blob)),
    cancel: vi.fn(),
    dispose: vi.fn(),
    _setBlob: (b) => {
      blob = b;
    },
  };
}

function makeFakeVad() {
  const handlers = {};
  return {
    _handlers: handlers,
    setEchoGate: vi.fn(),
    stop: vi.fn(),
    get isSpeaking() {
      return false;
    },
    // test triggers
    speechStart: () => handlers.onSpeechStart && handlers.onSpeechStart(),
    speechEnd: () => handlers.onSpeechEnd && handlers.onSpeechEnd(),
  };
}

function makeFakeQueue() {
  const enqueued = [];
  let idleCb = null;
  return {
    enqueue: vi.fn((p) => enqueued.push(p)),
    clear: vi.fn(),
    reset: vi.fn(),
    _enqueued: enqueued,
    _fireIdle: () => idleCb && idleCb(),
    _setIdle: (cb) => {
      idleCb = cb;
    },
    get isPlaying() {
      return false;
    },
    get size() {
      return 0;
    },
  };
}

function build(overrides = {}) {
  const stream = makeFakeStream();
  const recorder = makeFakeRecorder();
  const vad = makeFakeVad();
  const queue = makeFakeQueue();

  const transcribe = overrides.transcribe || vi.fn(() => Promise.resolve({ normalized: "What is MATH 301 attendance?" }));
  const synthesize = overrides.synthesize || vi.fn(() => Promise.resolve(new Blob(["audio"])));

  let lastRunTurn = null;
  const runTurn =
    overrides.runTurn ||
    vi.fn((text, opts) => {
      lastRunTurn = { text, opts };
      return new Promise(() => {}); // stays pending until the test drives opts
    });

  let clock = 0;
  const controller = createVoiceController({
    config: { silence_ms: 100, min_speech_ms: 50, max_turn_seconds: 5, max_session_turns: overrides.maxTurns ?? 60 },
    getUserMedia: () => (overrides.micFails ? Promise.reject(Object.assign(new Error("x"), { name: "NotAllowedError" })) : Promise.resolve(stream)),
    transcribe,
    synthesize,
    runTurn,
    createRecorderForStream: overrides.recorderFactory || (() => recorder),
    speechPlayer: overrides.speechPlayer || null,
    createVad: (_stream, opts) => {
      Object.assign(vad._handlers, opts);
      return vad;
    },
    createPlaybackQueue: (opts) => {
      queue._setIdle(opts.onIdle);
      queue._opts = opts;
      return queue;
    },
    now: () => clock,
  });

  const states = [];
  controller.on("state", (s) => states.push(s));
  const errors = [];
  controller.on("error", (e) => errors.push(e));
  const transcripts = [];
  controller.on("userTranscript", (t) => transcripts.push(t));

  return {
    controller,
    stream,
    recorder,
    vad,
    queue,
    transcribe,
    synthesize,
    runTurn,
    states,
    errors,
    transcripts,
    getRunTurn: () => lastRunTurn,
    tick: (ms) => {
      clock += ms;
    },
  };
}

const flush = () => new Promise((r) => setTimeout(r, 0));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("VoiceController", () => {
  it("start() opens the mic and goes to LISTENING", async () => {
    const t = build();
    await t.controller.start();
    expect(t.controller.state).toBe(VoiceState.LISTENING);
  });

  it("a full turn runs automatically: speak -> transcribe -> ask -> speak, no manual step", async () => {
    const t = build();
    await t.controller.start();

    t.vad.speechStart();
    expect(t.controller.state).toBe(VoiceState.USER_SPEAKING);
    expect(t.recorder.start).toHaveBeenCalled();

    t.vad.speechEnd();
    await flush();

    // transcribe ran, then runTurn was called with the transcript -- no Send press
    expect(t.transcribe).toHaveBeenCalled();
    expect(t.getRunTurn().text).toBe("What is MATH 301 attendance?");
    expect(t.controller.state).toBe(VoiceState.THINKING);
    expect(t.transcripts).toEqual(["What is MATH 301 attendance?"]);

    // stream a first complete sentence -> auto TTS + AI_SPEAKING, no Listen press
    t.getRunTurn().opts.onToken("", "Attendance is important. ");
    await flush();
    expect(t.synthesize).toHaveBeenCalledWith("Attendance is important.");
    expect(t.controller.state).toBe(VoiceState.AI_SPEAKING);

    // finish the answer, drain the queue -> back to LISTENING
    t.getRunTurn().opts.onDone({ answer: "Attendance is important. Miss five at most." });
    await flush();
    t.queue._fireIdle();
    expect(t.controller.state).toBe(VoiceState.LISTENING);
  });

  it("speaks the first sentence before the stream is done", async () => {
    const t = build();
    await t.controller.start();
    t.vad.speechStart();
    t.vad.speechEnd();
    await flush();

    t.getRunTurn().opts.onToken("", "Sentence one is here. ");
    await flush();

    // synthesized already, even though onDone hasn't fired
    expect(t.synthesize).toHaveBeenCalledTimes(1);
    expect(t.synthesize).toHaveBeenCalledWith("Sentence one is here.");
  });

  it("barge-in: user speech during AI_SPEAKING aborts the answer and starts a new turn", async () => {
    const t = build();
    await t.controller.start();
    t.vad.speechStart();
    t.vad.speechEnd();
    await flush();

    const abortSpy = vi.spyOn(t.getRunTurn().opts.signal, "aborted", "get");
    t.getRunTurn().opts.onToken("", "The regulation says students are allowed to. ");
    await flush();
    expect(t.controller.state).toBe(VoiceState.AI_SPEAKING);

    t.tick(1000); // past the barge-in guard window
    t.vad.speechStart(); // user interrupts

    expect(t.queue.clear).toHaveBeenCalled();
    expect(t.controller.state).toBe(VoiceState.USER_SPEAKING);
    expect(t.controller.metrics.interruptions).toBe(1);
    abortSpy.mockRestore();
  });

  it("does not barge-in during the guard window right after audio starts", async () => {
    const t = build();
    await t.controller.start();
    t.vad.speechStart();
    t.vad.speechEnd();
    await flush();
    t.getRunTurn().opts.onToken("", "One. ");
    await flush();

    // clock is still 0, guard window is 400ms -> ignored
    t.vad.speechStart();
    expect(t.controller.state).toBe(VoiceState.AI_SPEAKING);
    expect(t.controller.metrics.interruptions).toBe(0);
  });

  it("empty transcript returns to LISTENING without calling the pipeline", async () => {
    const t = build({ transcribe: vi.fn(() => Promise.resolve({ normalized: "   " })) });
    await t.controller.start();
    t.vad.speechStart();
    t.vad.speechEnd();
    await flush();

    expect(t.runTurn).not.toHaveBeenCalled();
    expect(t.controller.state).toBe(VoiceState.LISTENING);
  });

  it("a too-short recording is ignored", async () => {
    const t = build();
    await t.controller.start();
    t.recorder._setBlob(new Blob([new Uint8Array(50)]));
    t.vad.speechStart();
    t.vad.speechEnd();
    await flush();

    expect(t.transcribe).not.toHaveBeenCalled();
    expect(t.controller.state).toBe(VoiceState.LISTENING);
  });

  it("STT failure surfaces an error and recovers to LISTENING", async () => {
    const t = build({ transcribe: vi.fn(() => Promise.reject(new Error("boom"))) });
    await t.controller.start();
    t.vad.speechStart();
    t.vad.speechEnd();
    await flush();

    expect(t.errors.some((e) => e.where === "stt")).toBe(true);
    expect(t.controller.state).toBe(VoiceState.LISTENING);
  });

  it("ask-stream failure surfaces an error and recovers to LISTENING", async () => {
    const t = build({ runTurn: vi.fn(() => Promise.reject(new Error("no answer"))) });
    await t.controller.start();
    t.vad.speechStart();
    t.vad.speechEnd();
    await flush();

    expect(t.errors.some((e) => e.where === "ask")).toBe(true);
    expect(t.controller.state).toBe(VoiceState.LISTENING);
  });

  it("enforces the session turn cap", async () => {
    const t = build({ maxTurns: 1 });
    await t.controller.start();

    // turn 1
    t.vad.speechStart();
    t.vad.speechEnd();
    await flush();
    t.getRunTurn().opts.onDone({ answer: "ok." });
    await flush();
    t.queue._fireIdle();

    // turn 2 -> over the cap -> session ends
    t.vad.speechStart();
    t.vad.speechEnd();
    await flush();

    expect(t.errors.some((e) => e.where === "session")).toBe(true);
    expect(t.controller.state).toBe(VoiceState.IDLE);
  });

  it("stop() releases the mic, tears down the VAD, and emits end with metrics", async () => {
    const t = build();
    const ended = [];
    t.controller.on("end", (m) => ended.push(m));

    await t.controller.start();
    t.controller.stop();

    expect(t.stream._tracks[0].stop).toHaveBeenCalled();
    expect(t.vad.stop).toHaveBeenCalled();
    expect(t.controller.state).toBe(VoiceState.IDLE);
    expect(ended).toHaveLength(1);
    expect(ended[0]).toHaveProperty("turns");
    expect(ended[0]).toHaveProperty("interruptions");
  });

  it("stop() during a turn already in flight does not start a new turn or leave IDLE", async () => {
    // "End voice" pressed while the transcript is still being fetched.
    let releaseTranscribe;
    const transcribe = vi.fn(
      () => new Promise((resolve) => {
        releaseTranscribe = () => resolve({ normalized: "what is the attendance policy?" });
      })
    );
    const t = build({ transcribe });

    await t.controller.start();
    t.vad.speechStart();
    t.tick(60);
    t.vad.speechEnd();
    await flush();

    t.controller.stop();
    expect(t.controller.state).toBe(VoiceState.IDLE);

    // The STT request lands after the session ended.
    releaseTranscribe();
    await flush();
    await flush();

    expect(t.controller.state).toBe(VoiceState.IDLE);
    expect(t.runTurn).not.toHaveBeenCalled();
    expect(t.transcripts).toHaveLength(0);
    expect(t.states).not.toContain(VoiceState.THINKING);
  });

  it("stop() still releases the microphone when a teardown step throws", async () => {
    const t = build();
    await t.controller.start();
    t.vad.stop.mockImplementation(() => {
      throw new Error("audio context already closed");
    });

    t.controller.stop();

    expect(t.stream._tracks[0].stop).toHaveBeenCalled();
    expect(t.controller.state).toBe(VoiceState.IDLE);
  });

  it("mic denial emits a fatal error and never reaches LISTENING", async () => {
    const t = build({ micFails: true });
    await t.controller.start();

    expect(t.errors.some((e) => e.where === "mic" && e.fatal)).toBe(true);
    expect(t.controller.state).toBe(VoiceState.IDLE);
  });

  it("uses ONE recorder for the whole session (keeps the pre-roll between turns)", async () => {
    const recorderFactory = vi.fn(() => makeFakeRecorder());
    const t = build({ recorderFactory });
    await t.controller.start();
    for (let i = 0; i < 2; i += 1) {
      t.vad.speechStart();
      t.vad.speechEnd();
      await flush();
      t.getRunTurn().opts.onDone({ answer: "" });
      await flush();
      t.queue._fireIdle();
    }
    expect(t.runTurn).toHaveBeenCalledTimes(2);
    expect(recorderFactory).toHaveBeenCalledTimes(1);
  });

  it("End Voice disposes the recorder's audio graph", async () => {
    const t = build();
    await t.controller.start();
    t.controller.stop();
    expect(t.recorder.dispose).toHaveBeenCalled();
  });

  it("with a browser speechPlayer, answer text is spoken directly (no synthesize call)", async () => {
    const speechPlayer = { play: vi.fn() };
    const t = build({ speechPlayer });
    await t.controller.start();
    t.vad.speechStart();
    t.vad.speechEnd();
    await flush();

    t.getRunTurn().opts.onToken("", "Attendance is important. ");
    await flush();

    expect(t.synthesize).not.toHaveBeenCalled();
    expect(t.queue._opts.play).toBe(speechPlayer.play);
    expect(await t.queue._enqueued[0]).toBe("Attendance is important.");
    expect(t.controller.state).toBe(VoiceState.AI_SPEAKING);
  });
});

