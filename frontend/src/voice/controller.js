// The interactive-voice-mode state machine. Turn-based:
//
//   LISTENING -> USER_SPEAKING -> TRANSCRIBING -> THINKING -> AI_SPEAKING -> LISTENING
//
// with barge-in: user speech during THINKING / AI_SPEAKING aborts the
// answer + playback and starts a new turn. It does NOT run any AI of
// its own -- `runTurn` goes straight through the existing /ask/stream
// endpoint. Every network op is injected so the whole machine is
// testable with no browser audio and no server.

import { requestMicStream } from "../voice.js";
import { createPcmRecorder } from "./pcm-recorder.js";
import { createVad as realCreateVad } from "./vad.js";
import { createPlaybackQueue as realCreatePlaybackQueue } from "./playback-queue.js";
import { splitSpeechChunks, finalChunk } from "./chunker.js";

export const VoiceState = {
  IDLE: "IDLE",
  LISTENING: "LISTENING",
  USER_SPEAKING: "USER_SPEAKING",
  TRANSCRIBING: "TRANSCRIBING",
  THINKING: "THINKING",
  AI_SPEAKING: "AI_SPEAKING",
  INTERRUPTED: "INTERRUPTED",
  ERROR: "ERROR",
};

const MIN_AUDIO_BYTES = 800;
const BARGE_IN_GUARD_MS = 400;

export function createVoiceController({
  config = {},
  // injected leaf operations
  getUserMedia = requestMicStream,
  transcribe,
  synthesize,
  runTurn,
  // Optional browser speech output ({ play(text, {onEnded}) -> {stop} }).
  // When given, answer chunks are spoken directly from their text: no
  // synthesize() round-trip, no TTS quota (2026-11-18 voice overhaul).
  speechPlayer = null,
  // injected factories (overridable in tests). The recorder is created
  // ONCE per session and reused every turn: it keeps a rolling pre-roll
  // so the first word of a turn isn't cut off (see pcm-recorder.js).
  createRecorderForStream = (micStream, opts) => createPcmRecorder(micStream, opts),
  createVad = realCreateVad,
  createPlaybackQueue = realCreatePlaybackQueue,
  now = () => Date.now(),
} = {}) {
  const cfg = {
    silenceMs: config.silence_ms ?? 900,
    minSpeechMs: config.min_speech_ms ?? 250,
    maxTurnSeconds: config.max_turn_seconds ?? 45,
    maxSessionTurns: config.max_session_turns ?? 60,
  };

  const listeners = {};
  function on(event, cb) {
    (listeners[event] ||= []).push(cb);
    return () => {
      listeners[event] = (listeners[event] || []).filter((fn) => fn !== cb);
    };
  }
  function emit(event, payload) {
    (listeners[event] || []).forEach((fn) => {
      try {
        fn(payload);
      } catch {
        /* a listener throwing must not break the machine */
      }
    });
  }

  let state = VoiceState.IDLE;
  let stream = null;
  let vad = null;
  let queue = null;
  let recorder = null;
  let maxTurnTimer = null;
  let streamAbort = null;
  // Set by stop(). A turn is a chain of awaits (record -> transcribe ->
  // ask -> synthesize); without this, work already in flight when the
  // user ends the session carries on afterwards -- re-entering THINKING,
  // firing a fresh /ask/stream and speaking the answer into a closed UI.
  let stopped = false;

  let answerBuffer = "";
  let queuedChunks = 0;
  let streamDone = false;
  let bargeInAllowedAt = 0;

  let turns = 0;
  let interruptions = 0;
  const sttSamples = [];
  const ttfaSamples = [];
  const turnSamples = [];
  let sessionStart = 0;
  let turnSpeechEndAt = 0;
  let sttDoneAt = 0;

  function setState(next) {
    // Once stopped, IDLE is the only legal destination.
    if (stopped && next !== VoiceState.IDLE) return;
    if (state === next) return;
    state = next;
    emit("state", next);
  }

  function clearMaxTurnTimer() {
    if (maxTurnTimer) {
      clearTimeout(maxTurnTimer);
      maxTurnTimer = null;
    }
  }

  function resetAnswerBuffers() {
    answerBuffer = "";
    queuedChunks = 0;
    streamDone = false;
  }

  // -- user speech events from the VAD -------------------------------

  function onUserSpeechStart() {
    if (state === VoiceState.LISTENING) {
      beginRecordingTurn();
      return;
    }

    if (state === VoiceState.AI_SPEAKING && now() < bargeInAllowedAt) {
      return; // guard window -- likely the AI's own audio / echo tail
    }

    if (state === VoiceState.AI_SPEAKING || state === VoiceState.THINKING) {
      interrupt();
      beginRecordingTurn();
    }
  }

  function onUserSpeechEnd() {
    if (state === VoiceState.USER_SPEAKING) {
      finishTurn();
    }
  }

  function beginRecordingTurn() {
    setState(VoiceState.USER_SPEAKING);
    recorder?.start();
    clearMaxTurnTimer();
    maxTurnTimer = setTimeout(() => {
      if (state === VoiceState.USER_SPEAKING) finishTurn();
    }, cfg.maxTurnSeconds * 1000);
  }

  async function finishTurn() {
    if (stopped) return;

    clearMaxTurnTimer();
    setState(VoiceState.TRANSCRIBING);
    turnSpeechEndAt = now();

    let blob;
    try {
      blob = await recorder.stop();
    } catch {
      if (stopped) return;
      return backToListening();
    }
    if (stopped) return;

    if (!blob || blob.size < MIN_AUDIO_BYTES) {
      return backToListening();
    }

    let result;
    try {
      result = await transcribe(blob);
    } catch {
      if (stopped) return;
      emit("error", { where: "stt", message: "Transcription failed. Try again." });
      return backToListening();
    }
    if (stopped) return;

    sttDoneAt = now();
    sttSamples.push(sttDoneAt - turnSpeechEndAt);

    const text = (result?.normalized || result?.transcript || "").trim();
    if (!text) {
      return backToListening();
    }

    think(text);
  }

  // -- thinking / answering -----------------------------------------

  async function think(text) {
    if (stopped) return;

    turns += 1;
    emit("userTranscript", text);

    if (turns > cfg.maxSessionTurns) {
      emit("error", { where: "session", message: "Voice session limit reached. Ending voice mode." });
      return stop();
    }

    setState(VoiceState.THINKING);
    resetAnswerBuffers();

    streamAbort = new AbortController();
    const mySignal = streamAbort.signal;
    let firstAudioTimed = false;

    try {
      await runTurn(text, {
        signal: mySignal,
        onToken: (_delta, full) => {
          if (mySignal.aborted) return;
          answerBuffer = full;
          const { chunks } = splitSpeechChunks(answerBuffer);
          for (const chunk of chunks.slice(queuedChunks)) {
            enqueueSpeech(chunk);
            queuedChunks += 1;
          }
        },
        onDone: (data) => {
          if (mySignal.aborted) return;
          answerBuffer = data?.answer ?? answerBuffer;
          const { remainder } = splitSpeechChunks(answerBuffer);
          for (const chunk of finalChunk(remainder)) {
            enqueueSpeech(chunk);
            queuedChunks += 1;
          }
          streamDone = true;
          emit("answer", data);
          maybeFinishSpeaking();
        },
      });
    } catch (error) {
      if (mySignal.aborted || stopped) return; // barge-in or session ended
      emit("error", { where: "ask", message: "Couldn't get an answer. Try asking again." });
      return backToListening();
    }

    if (stopped) return;

    streamDone = true;
    maybeFinishSpeaking();

    function enqueueSpeech(chunk) {
      if (stopped) return;
      if (!firstAudioTimed && state !== VoiceState.AI_SPEAKING) {
        setState(VoiceState.AI_SPEAKING);
        vad?.setEchoGate(true);
      }
      queue.enqueue(
        (async () => {
          // Browser speech plays the text itself; otherwise fetch audio.
          const blob = speechPlayer ? chunk : await synthesize(chunk);
          if (!firstAudioTimed) {
            firstAudioTimed = true;
            ttfaSamples.push(now() - turnSpeechEndAt);
            bargeInAllowedAt = now() + BARGE_IN_GUARD_MS;
          }
          return blob;
        })()
      );
    }
  }

  function maybeFinishSpeaking() {
    if (!streamDone) return;
    if (queue && (queue.isPlaying || queue.size > 0)) return;

    // Nothing was spoken (e.g. every TTS chunk failed) -> still record
    // the turn as complete.
    turnSamples.push(now() - turnSpeechEndAt);
    vad?.setEchoGate(false);
    backToListening();
  }

  function backToListening() {
    resetAnswerBuffers();
    if (state !== VoiceState.IDLE) setState(VoiceState.LISTENING);
  }

  function interrupt() {
    interruptions += 1;
    setState(VoiceState.INTERRUPTED);
    streamAbort?.abort();
    queue?.clear();
    queue?.reset();
    vad?.setEchoGate(false);
    resetAnswerBuffers();
  }

  // -- lifecycle ----------------------------------------------------

  function makeRecorder() {
    return createRecorderForStream(stream, { maxSeconds: cfg.maxTurnSeconds });
  }

  async function start() {
    if (state !== VoiceState.IDLE) return;

    stopped = false;
    sessionStart = now();

    try {
      stream = await getUserMedia();
    } catch (error) {
      const reason = error?.name === "NotAllowedError" || error?.message === "denied" ? "denied" : "nomic";
      emit("error", {
        where: "mic",
        fatal: true,
        message:
          reason === "denied"
            ? "Microphone access was blocked. Allow it in your browser settings to use voice."
            : "No microphone was found.",
      });
      return;
    }

    recorder = makeRecorder();

    queue = createPlaybackQueue({
      onIdle: () => maybeFinishSpeaking(),
      ...(speechPlayer ? { play: speechPlayer.play } : {}),
    });

    vad = createVad(stream, {
      onSpeechStart: onUserSpeechStart,
      onSpeechEnd: onUserSpeechEnd,
      onEnergy: (level) => emit("energy", level),
      minSpeechMs: cfg.minSpeechMs,
      silenceMs: cfg.silenceMs,
    });

    setState(VoiceState.LISTENING);
  }

  function stop() {
    // Flag first: everything below can yield, and any in-flight turn must
    // see this immediately.
    stopped = true;

    const wasRunning = state !== VoiceState.IDLE;

    // Each teardown step is isolated -- one throwing must never skip the
    // rest, or the microphone would stay live after "End voice".
    const steps = [
      () => clearMaxTurnTimer(),
      () => streamAbort?.abort(),
      () => queue?.clear(),
      () => vad?.stop(),
      () => recorder?.cancel(),
      () => recorder?.dispose?.(),
      () => stream?.getTracks?.().forEach((t) => t.stop()),
    ];
    for (const step of steps) {
      try {
        step();
      } catch {
        /* keep tearing down */
      }
    }

    if (state !== VoiceState.IDLE) {
      state = VoiceState.IDLE;
      emit("state", VoiceState.IDLE);
    }

    if (wasRunning) {
      emit("end", {
        turns,
        interruptions,
        session_ms: now() - sessionStart,
        stt_ms_p50: median(sttSamples),
        ttfa_ms_p50: median(ttfaSamples),
        turn_ms_p50: median(turnSamples),
      });
    }

    stream = null;
    vad = null;
    queue = null;
    recorder = null;
  }

  return {
    on,
    start,
    stop,
    interrupt,
    get state() {
      return state;
    },
    get metrics() {
      return { turns, interruptions, sttSamples, ttfaSamples, turnSamples };
    },
  };
}

function median(values) {
  const nums = values.filter((v) => typeof v === "number" && !Number.isNaN(v)).sort((a, b) => a - b);
  if (nums.length === 0) return null;
  const mid = Math.floor(nums.length / 2);
  return nums.length % 2 ? nums[mid] : Math.round((nums[mid - 1] + nums[mid]) / 2);
}
