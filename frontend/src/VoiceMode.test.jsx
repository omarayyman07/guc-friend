import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, cleanup, waitFor, act } from "@testing-library/react";
import VoiceMode from "./VoiceMode";
import { VoiceState } from "./voice/controller";

// A fake controller that captures the leaf ops VoiceMode builds and lets
// the test emit lifecycle events. The real controller behaviour is
// covered by controller.test.js.
function fakeControllerFactory() {
  const captured = {};
  const listeners = {};

  const factory = (opts) => {
    Object.assign(captured, opts);
    return {
      on: (event, cb) => {
        (listeners[event] ||= []).push(cb);
      },
      start: vi.fn(),
      stop: vi.fn(() => emit("end", { turns: 2, interruptions: 1, session_ms: 5000 })),
    };
  };

  function emit(event, payload) {
    (listeners[event] || []).forEach((cb) => cb(payload));
  }

  return { factory, captured, emit };
}

let fetchCalls;

beforeEach(() => {
  fetchCalls = [];
  global.fetch = vi.fn(async (url, options = {}) => {
    fetchCalls.push({ url, options });
    if (String(url).endsWith("/voice/stt")) {
      return { ok: true, json: async () => ({ normalized: "What is MATH 301 attendance?" }) };
    }
    if (String(url).endsWith("/voice/tts")) {
      return { ok: true, blob: async () => new Blob(["audio"], { type: "audio/wav" }) };
    }
    if (String(url).endsWith("/voice/telemetry")) {
      return { ok: true, json: async () => ({ status: "recorded" }) };
    }
    if (String(url).endsWith("/ask/stream")) {
      const encoder = new TextEncoder();
      const frames = [
        `event: start\ndata: ${JSON.stringify({ chat_id: "c1" })}\n\n`,
        `event: token\ndata: ${JSON.stringify({ delta: "Attendance matters. " })}\n\n`,
        `event: done\ndata: ${JSON.stringify({ chat_id: "c1", message_id: 9, answer: "Attendance matters.", sources: [] })}\n\n`,
      ];
      let i = 0;
      return {
        ok: true,
        body: {
          getReader: () => ({
            read: async () =>
              i < frames.length
                ? { done: false, value: encoder.encode(frames[i++]) }
                : { done: true, value: undefined },
          }),
        },
      };
    }
    throw new Error(`unhandled ${url}`);
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function renderVoiceMode(extra = {}) {
  const fc = fakeControllerFactory();
  const props = {
    apiUrl: "http://x",
    authHeader: { Authorization: "Bearer t" },
    voiceConfig: { silence_ms: 100, min_speech_ms: 50 },
    activeChatId: null,
    getHistory: () => [],
    onUserTurn: vi.fn(),
    onAssistantToken: vi.fn(),
    onAssistantDone: vi.fn(),
    onAssistantError: vi.fn(),
    onChatCreated: vi.fn(),
    onClose: vi.fn(),
    createController: fc.factory,
    ...extra,
  };
  render(<VoiceMode {...props} />);
  return { ...props, fc };
}

describe("VoiceMode", () => {
  it("starts the controller on mount and shows the state label", async () => {
    const { fc } = renderVoiceMode();

    fc.emit("state", VoiceState.LISTENING);
    expect(await screen.findByText("Listening…")).toBeInTheDocument();

    fc.emit("state", VoiceState.THINKING);
    expect(await screen.findByText("🧠 Thinking…")).toBeInTheDocument();
  });

  it("shows the recognized transcript and forwards it to the chat (no Send press)", async () => {
    const { fc, onUserTurn } = renderVoiceMode();

    fc.emit("userTranscript", "What is MATH 301 attendance?");

    expect(await screen.findByText(/What is MATH 301 attendance\?/)).toBeInTheDocument();
    expect(onUserTurn).toHaveBeenCalledWith("What is MATH 301 attendance?");
  });

  it("runTurn goes through /ask/stream and streams tokens into the chat automatically", async () => {
    const { fc, onAssistantToken, onAssistantDone, onChatCreated } = renderVoiceMode();

    const onToken = vi.fn();
    const onDone = vi.fn();
    await fc.captured.runTurn("What is MATH 301 attendance?", {
      signal: new AbortController().signal,
      onToken,
      onDone,
    });

    expect(fetchCalls.some((c) => String(c.url).endsWith("/ask/stream"))).toBe(true);
    expect(onToken).toHaveBeenCalled(); // controller side
    expect(onAssistantToken).toHaveBeenCalled(); // chat side -- auto, no press
    expect(onAssistantDone).toHaveBeenCalled();
    expect(onChatCreated).toHaveBeenCalledWith("c1", "What is MATH 301 attendance?");
  });

  it("transcribe posts the raw audio blob to /voice/stt", async () => {
    const { fc } = renderVoiceMode();

    const result = await fc.captured.transcribe(new Blob(["x"], { type: "audio/webm" }));

    const call = fetchCalls.find((c) => String(c.url).endsWith("/voice/stt"));
    expect(call.options.method).toBe("POST");
    expect(call.options.body).toBeInstanceOf(Blob);
    expect(result.normalized).toContain("MATH 301");
  });

  it("synthesize posts text to /voice/tts and returns a blob (auto TTS, no Listen press)", async () => {
    const { fc } = renderVoiceMode();

    const blob = await fc.captured.synthesize("Attendance matters.");

    const call = fetchCalls.find((c) => String(c.url).endsWith("/voice/tts"));
    expect(JSON.parse(call.options.body)).toEqual({ text: "Attendance matters." });
    expect(blob).toBeInstanceOf(Blob);
  });

  it("End voice stops the controller, posts telemetry, and closes", async () => {
    const { fc, onClose } = renderVoiceMode();

    fc.emit("state", VoiceState.LISTENING);
    screen.getByRole("button", { name: "End voice" }).click();

    await waitFor(() => {
      expect(fetchCalls.some((c) => String(c.url).endsWith("/voice/telemetry"))).toBe(true);
      expect(onClose).toHaveBeenCalled();
    });
  });

  it("a fatal mic error auto-closes voice mode", async () => {
    vi.useFakeTimers();
    try {
      const { fc, onClose } = renderVoiceMode();

      act(() => {
        fc.emit("error", { where: "mic", fatal: true, message: "Microphone access was blocked." });
      });

      expect(screen.getByRole("alert")).toHaveTextContent(/microphone access was blocked/i);

      act(() => {
        vi.advanceTimersByTime(3000);
      });

      expect(onClose).toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("asks for a short spoken reply (mode: voice)", async () => {
    const { fc } = renderVoiceMode();
    await fc.captured.runTurn("hi", { signal: new AbortController().signal, onToken: vi.fn(), onDone: vi.fn() });
    const call = fetchCalls.find((c) => String(c.url).endsWith("/ask/stream"));
    expect(JSON.parse(call.options.body).mode).toBe("voice");
  });

  it("sends recent conversation as transcription context in a header, not the URL", async () => {
    const { fc } = renderVoiceMode({
      getHistory: () => [
        { role: "user", content: "Tell me about CSEN 401" },
        { role: "assistant", content: "CSEN 401 is taught by Dr. Hany." },
      ],
    });
    await fc.captured.transcribe(new Blob(["x"], { type: "audio/wav" }));
    const call = fetchCalls.find((c) => String(c.url).endsWith("/voice/stt"));
    expect(String(call.url)).not.toContain("CSEN");
    expect(decodeURIComponent(call.options.headers["X-STT-Context"])).toContain("Dr. Hany");
    expect(call.options.headers["Content-Type"]).toBe("audio/wav");
  });

  it("speaks with the browser voice when available (no server TTS call)", async () => {
    const speaker = { isSupported: () => true, play: vi.fn(() => ({ stop: vi.fn() })), cancel: vi.fn() };
    const { fc } = renderVoiceMode({ speaker });
    fc.captured.speechPlayer.play("Attendance matters.", { onEnded: vi.fn() });
    expect(speaker.play).toHaveBeenCalledWith("Attendance matters.", expect.any(Object));
    expect(fetchCalls.some((c) => String(c.url).endsWith("/voice/tts"))).toBe(false);
  });

  it("falls back to server TTS when the browser has no voice", async () => {
    const speaker = { isSupported: () => false, play: vi.fn(), cancel: vi.fn() };
    const { fc } = renderVoiceMode({ speaker });
    fc.captured.speechPlayer.play("Attendance matters.", { onEnded: vi.fn() });
    await waitFor(() => expect(fetchCalls.some((c) => String(c.url).endsWith("/voice/tts"))).toBe(true));
    expect(speaker.play).not.toHaveBeenCalled();
  });
});

