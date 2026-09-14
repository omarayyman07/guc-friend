// Push-to-talk audio capture + playback helpers. Deliberately small:
// the browser records, uploads to /voice/stt, and plays back /voice/tts
// audio. No wake word, no continuous listening, no WebRTC.

export function isRecordingSupported() {
  return (
    typeof window !== "undefined" &&
    typeof window.MediaRecorder !== "undefined" &&
    !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)
  );
}

// Picks a mime type the browser can actually record. Chrome/Edge give
// webm/opus; Safari gives mp4. Groq Whisper accepts both.
function pickMimeType() {
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/mp4",
    "audio/ogg;codecs=opus",
  ];

  for (const type of candidates) {
    if (window.MediaRecorder.isTypeSupported && window.MediaRecorder.isTypeSupported(type)) {
      return type;
    }
  }

  return "";
}

export async function requestMicStream(constraints) {
  try {
    return await navigator.mediaDevices.getUserMedia(
      constraints || {
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      }
    );
  } catch (error) {
    // NotAllowedError (denied) / NotFoundError (no mic) / other.
    const reason = error && error.name === "NotAllowedError" ? "denied" : "nomic";
    const wrapped = new Error(reason);
    wrapped.cause = error;
    throw wrapped;
  }
}

// Returns { start, stop, cancel }. `stop()` resolves with a Blob.
// `onTick(seconds)` fires ~every second while recording. The recorder
// auto-stops at `maxSeconds` (the client-side duration guard). Opens
// (and, on stop/cancel, closes) its own mic stream -- push-to-talk mode.
export async function createRecorder({ maxSeconds = 120, onTick, onAutoStop } = {}) {
  if (!isRecordingSupported()) {
    throw new Error("unsupported");
  }

  const stream = await requestMicStream();
  return createRecorderForStream(stream, { maxSeconds, onTick, onAutoStop, ownsStream: true });
}

// A recorder over an EXISTING stream (voice mode owns the stream and
// keeps it open across turns). `ownsStream: false` means stop()/cancel()
// do not stop the stream's tracks.
export function createRecorderForStream(
  stream,
  { maxSeconds = 120, onTick, onAutoStop, ownsStream = false } = {}
) {
  const mimeType = pickMimeType();
  const recorder = new window.MediaRecorder(stream, mimeType ? { mimeType } : undefined);
  const chunks = [];
  let tickTimer = null;
  let stopTimer = null;
  let seconds = 0;

  recorder.ondataavailable = (event) => {
    if (event.data && event.data.size > 0) {
      chunks.push(event.data);
    }
  };

  function cleanup() {
    if (tickTimer) clearInterval(tickTimer);
    if (stopTimer) clearTimeout(stopTimer);
    if (ownsStream) stream.getTracks().forEach((track) => track.stop());
  }

  function start() {
    chunks.length = 0;
    recorder.start();
    seconds = 0;

    tickTimer = setInterval(() => {
      seconds += 1;
      if (onTick) onTick(seconds);
    }, 1000);

    stopTimer = setTimeout(() => {
      if (recorder.state === "recording") {
        if (onAutoStop) onAutoStop();
        recorder.stop();
      }
    }, maxSeconds * 1000);
  }

  function stop() {
    return new Promise((resolve) => {
      recorder.onstop = () => {
        cleanup();
        resolve(new Blob(chunks, { type: mimeType || "audio/webm" }));
      };

      if (recorder.state !== "inactive") {
        recorder.stop();
      } else {
        cleanup();
        resolve(new Blob(chunks, { type: mimeType || "audio/webm" }));
      }
    });
  }

  function cancel() {
    try {
      if (recorder.state !== "inactive") {
        recorder.onstop = null;
        recorder.stop();
      }
    } finally {
      cleanup();
    }
  }

  return { start, stop, cancel };
}

// Plays an audio Blob. Returns { stop } and calls onEnded when finished.
export function playAudioBlob(blob, { onEnded } = {}) {
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);

  function stop() {
    audio.pause();
    audio.src = "";
    URL.revokeObjectURL(url);
  }

  audio.onended = () => {
    URL.revokeObjectURL(url);
    if (onEnded) onEnded();
  };

  audio.onerror = () => {
    URL.revokeObjectURL(url);
    if (onEnded) onEnded();
  };

  const playback = audio.play();

  if (playback && typeof playback.catch === "function") {
    playback.catch(() => {
      if (onEnded) onEnded();
    });
  }

  return { stop };
}
