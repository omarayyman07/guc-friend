import { describe, it, expect, vi } from "vitest";
import { createBrowserSpeaker } from "./speaker";
import { createPlaybackQueue } from "./playback-queue";

function voice(name, lang, localService = true) {
  return { name, lang, localService, default: false };
}

function makeSynth(voices) {
  const spoken = [];
  return {
    spoken,
    getVoices: () => voices,
    speak: vi.fn((utterance) => spoken.push(utterance)),
    cancel: vi.fn(),
    addEventListener: vi.fn(),
  };
}

function Utterance(text) {
  this.text = text;
  this.onend = null;
  this.onerror = null;
}

const VOICES = [
  voice("Microsoft David - English (United States)", "en-US"),
  voice("Microsoft Aria Online (Natural) - English (United States)", "en-US", false),
  voice("Microsoft Hoda - Arabic (Egypt)", "ar-EG"),
];

describe("browser speaker", () => {
  it("picks an Arabic voice for Arabic text", () => {
    const speaker = createBrowserSpeaker({ synth: makeSynth(VOICES), Utterance });
    expect(speaker.pickVoice("مرحبا، كيف حالك؟").lang).toBe("ar-EG");
  });

  it("prefers a natural-sounding English voice", () => {
    const speaker = createBrowserSpeaker({ synth: makeSynth(VOICES), Utterance });
    expect(speaker.pickVoice("Hello there").name).toContain("Natural");
  });

  it("falls back to the browser default (still speaks) when no voice matches", () => {
    const synth = makeSynth([voice("Microsoft David", "en-US")]);
    const speaker = createBrowserSpeaker({ synth, Utterance });
    expect(speaker.pickVoice("مرحبا")).toBeNull();
    speaker.play("مرحبا", {});
    expect(synth.speak).toHaveBeenCalledTimes(1);
    expect(synth.spoken[0].lang).toBe("ar");
  });

  it("play() reports the end on onend and on onerror", () => {
    const synth = makeSynth(VOICES);
    const speaker = createBrowserSpeaker({ synth, Utterance });
    const ended = vi.fn();
    speaker.play("One.", { onEnded: ended });
    synth.spoken[0].onend();
    speaker.play("Two.", { onEnded: ended });
    synth.spoken[1].onerror({ error: "interrupted" });
    expect(ended).toHaveBeenCalledTimes(2);
  });

  it("stop() cancels speech", () => {
    const synth = makeSynth(VOICES);
    const speaker = createBrowserSpeaker({ synth, Utterance });
    speaker.play("Hello.", {}).stop();
    expect(synth.cancel).toHaveBeenCalled();
  });

  it("is unsupported without speechSynthesis or without any voice", () => {
    expect(createBrowserSpeaker({ synth: null, Utterance }).isSupported()).toBe(false);
    expect(createBrowserSpeaker({ synth: makeSynth([]), Utterance }).isSupported()).toBe(false);
    expect(createBrowserSpeaker({ synth: makeSynth(VOICES), Utterance }).isSupported()).toBe(true);
  });
});

describe("playback queue with an injected player", () => {
  it("plays queued text items in order through the injected play()", async () => {
    const played = [];
    const play = vi.fn((item, { onEnded }) => {
      played.push(item);
      setTimeout(onEnded, 0);
      return { stop: vi.fn() };
    });
    const onIdle = vi.fn();
    const queue = createPlaybackQueue({ onIdle, play });
    queue.enqueue(Promise.resolve("First."));
    queue.enqueue(Promise.resolve("Second."));
    await vi.waitFor(() => expect(onIdle).toHaveBeenCalled());
    expect(played).toEqual(["First.", "Second."]);
  });

  it("clear() stops the item being spoken (barge-in)", async () => {
    const stop = vi.fn();
    const queue = createPlaybackQueue({ play: () => ({ stop }) });
    queue.enqueue(Promise.resolve("A long sentence."));
    await new Promise((r) => setTimeout(r, 0));
    queue.clear();
    expect(stop).toHaveBeenCalled();
  });
});

describe("speech text + player", async () => {
  const { cleanForSpeech, createSpeechPlayer } = await import("./speaker");

  it("strips markdown before speaking", () => {
    expect(cleanForSpeech("**Attendance:** miss at most `25%`. See [CMS](https://cms.guc.edu.eg).")).toBe(
      "Attendance: miss at most 25%. See CMS."
    );
    expect(cleanForSpeech("- Quiz 1\n- Quiz 2")).toBe("Quiz 1 Quiz 2");
    expect(cleanForSpeech("| Week | Topic |\n|---|---|\n| 1 | Limits |")).not.toContain("|");
  });

  it("uses the browser voice when supported, never the server", () => {
    const speaker = { isSupported: () => true, play: vi.fn(() => ({ stop: vi.fn() })) };
    const synthesize = vi.fn();
    createSpeechPlayer({ speaker, synthesize, playBlob: vi.fn() }).play("**Hi** there.", {});
    expect(speaker.play).toHaveBeenCalledWith("Hi there.", expect.any(Object));
    expect(synthesize).not.toHaveBeenCalled();
  });

  it("falls back to server audio when the browser has no voice", async () => {
    const speaker = { isSupported: () => false, play: vi.fn() };
    const blob = new Blob(["a"]);
    const synthesize = vi.fn(() => Promise.resolve(blob));
    const playBlob = vi.fn((_b, { onEnded }) => {
      setTimeout(onEnded, 0);
      return { stop: vi.fn() };
    });
    const onEnded = vi.fn();
    createSpeechPlayer({ speaker, synthesize, playBlob }).play("Hello.", { onEnded });
    await vi.waitFor(() => expect(onEnded).toHaveBeenCalled());
    expect(synthesize).toHaveBeenCalledWith("Hello.");
    expect(playBlob).toHaveBeenCalledWith(blob, expect.any(Object));
  });

  it("a failed server fallback still ends the item (the queue moves on)", async () => {
    const onEnded = vi.fn();
    createSpeechPlayer({
      speaker: { isSupported: () => false },
      synthesize: () => Promise.reject(new Error("503")),
      playBlob: vi.fn(),
    }).play("Hello.", { onEnded });
    await vi.waitFor(() => expect(onEnded).toHaveBeenCalled());
  });
});
