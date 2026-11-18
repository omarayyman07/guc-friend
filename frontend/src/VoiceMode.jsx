import { useEffect, useRef, useState } from "react";
import { createVoiceController, VoiceState } from "./voice/controller";
import { streamAsk } from "./voice/ask-stream";
import { createBrowserSpeaker, createSpeechPlayer } from "./voice/speaker";
import { playAudioBlob } from "./voice";
import { BrandMark } from "./Icon";
import VoiceOrb from "./VoiceOrb";

const STATE_LABEL = {
  [VoiceState.IDLE]: "Starting…",
  [VoiceState.LISTENING]: "Listening…",
  [VoiceState.USER_SPEAKING]: "Listening…",
  [VoiceState.TRANSCRIBING]: "Got it…",
  [VoiceState.THINKING]: "Thinking…",
  [VoiceState.AI_SPEAKING]: "Speaking…",
  [VoiceState.INTERRUPTED]: "Listening…",
  [VoiceState.ERROR]: "Something went wrong",
};

// Recent conversation text sent with each recording (in a header, never
// the URL) so the transcriber favours words just used -- course codes,
// names, terms from the last reply. Capped; most recent text kept.
const STT_CONTEXT_CHARS = 600;

export function sttContextFrom(history) {
  const recent = (history || []).filter((m) => m && m.content).slice(-2);
  const text = recent.map((m) => m.content).join(" ").replace(/\s+/g, " ").trim();
  return text.length > STT_CONTEXT_CHARS ? text.slice(text.length - STT_CONTEXT_CHARS) : text;
}

const STATE_ICON = {
  [VoiceState.THINKING]: "🧠",
  [VoiceState.AI_SPEAKING]: "🔊",
};

/**
 * The hands-free conversation overlay. It orchestrates the existing
 * /voice/stt + /ask/stream + /voice/tts endpoints via VoiceController;
 * every turn goes through the same GUC Friend pipeline as text mode and
 * lands in the same `messages` / same chat id (via the callbacks).
 */
export default function VoiceMode({
  apiUrl,
  authHeader,
  voiceConfig,
  activeChatId,
  getHistory,
  onUserTurn,
  onAssistantToken,
  onAssistantDone,
  onAssistantError,
  onChatCreated,
  onClose,
  createController = createVoiceController, // injectable for tests
  speaker: speakerProp = null, // injectable for tests; defaults to the browser voice
}) {
  const [uiState, setUiState] = useState(VoiceState.IDLE);
  const [transcript, setTranscript] = useState("");
  const [error, setError] = useState("");
  const [energy, setEnergy] = useState(0);
  const controllerRef = useRef(null);
  const chatIdRef = useRef(activeChatId);

  useEffect(() => {
    chatIdRef.current = activeChatId;
  }, [activeChatId]);

  useEffect(() => {
    // Server TTS -- only the fallback now: the browser's own voice speaks
    // when the device has one (instant, no daily quota).
    const synthesize = async (text) => {
      const response = await fetch(`${apiUrl}/voice/tts`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeader },
        body: JSON.stringify({ text }),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.blob();
    };
    const speaker = speakerProp || createBrowserSpeaker();

    const controller = createController({
      config: voiceConfig,
      speechPlayer: createSpeechPlayer({ speaker, synthesize, playBlob: playAudioBlob }),
      transcribe: async (blob) => {
        const context = sttContextFrom(getHistory());
        const response = await fetch(`${apiUrl}/voice/stt`, {
          method: "POST",
          headers: {
            "Content-Type": blob.type || "audio/wav",
            ...(context ? { "X-STT-Context": encodeURIComponent(context) } : {}),
            ...authHeader,
          },
          body: blob,
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        return response.json();
      },
      synthesize,
      runTurn: (text, { signal, onToken, onDone }) => {
        const streamId = `voice-${Date.now()}-${Math.random().toString(36).slice(2)}`;
        return streamAsk({
          apiUrl,
          authHeader,
          chatId: chatIdRef.current,
          question: text,
          history: getHistory(),
          mode: "voice", // short, spoken-style answer
          signal,
          onStart: (chatId) => {
            if (!chatIdRef.current) {
              chatIdRef.current = chatId;
              onChatCreated?.(chatId, text);
            }
          },
          onToken: (delta, full) => {
            onToken(delta, full);
            onAssistantToken?.(streamId, full);
          },
          onDone: (data) => {
            onDone(data);
            onAssistantDone?.(streamId, data);
          },
        }).catch((err) => {
          if (signal.aborted) return;
          onAssistantError?.(streamId, "Couldn't get an answer. Try asking again.");
          throw err;
        });
      },
    });

    controllerRef.current = controller;

    controller.on("state", setUiState);
    // Raw mic RMS is a small number (the VAD's threshold defaults to
    // ~0.012) -- normalize it to a 0..1 "how loud right now" value the
    // orb can use for a subtle, real reaction to volume.
    controller.on("energy", (level) => setEnergy(Math.min(1, level / 0.15)));
    controller.on("userTranscript", (text) => {
      setTranscript(text);
      onUserTurn?.(text);
    });
    controller.on("error", (e) => {
      setError(e.message);
      if (e.fatal) {
        // Can't recover -- leave voice mode.
        setTimeout(() => onClose?.(), 2500);
      }
    });
    controller.on("end", (metrics) => {
      fetch(`${apiUrl}/voice/telemetry`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeader },
        body: JSON.stringify(metrics),
        keepalive: true,
      }).catch(() => {});
      onClose?.();
    });

    controller.start();

    function onVisibility() {
      if (document.hidden) controller.stop();
    }
    document.addEventListener("visibilitychange", onVisibility);

    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      controller.stop();
      speaker.cancel?.();
      controllerRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const label = STATE_LABEL[uiState] || "…";
  const icon = STATE_ICON[uiState] || null;

  return (
    <div className="voice-mode-overlay" role="dialog" aria-label="Voice conversation">
      <div className="voice-mode-panel">
        <div className="brand voice-mode-brand">
          <div className="brand-icon">
            <BrandMark />
          </div>
          <div>
            <h1>GUC Friend</h1>
            <p>Voice conversation</p>
          </div>
        </div>

        <div className="voice-orb-stage">
          <VoiceOrb state={uiState} energy={energy} />
        </div>

        <div className={`voice-state voice-state-${uiState.toLowerCase()}`} aria-live="polite">
          <span className="voice-state-dot" />
          <span className="voice-state-label">
            {icon ? `${icon} ` : ""}
            {label}
          </span>
        </div>

        {transcript && (
          <p className="voice-transcript">
            <span className="voice-transcript-mic">🎤</span> “{transcript}”
          </p>
        )}

        {error && (
          <p className="voice-error" role="alert">
            {error}
          </p>
        )}

        <p className="voice-hint">
          Just speak. GUC Friend answers out loud and listens again — say something to interrupt it.
        </p>

        <button
          type="button"
          className="voice-end-button"
          onClick={() => controllerRef.current?.stop()}
        >
          End voice
        </button>
      </div>
    </div>
  );
}
