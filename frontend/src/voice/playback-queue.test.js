import { describe, it, expect, vi, beforeEach } from "vitest";

// Control playAudioBlob so we can assert order + failure handling.
const played = [];
let endCurrent = null;

vi.mock("../voice.js", () => ({
  playAudioBlob: (blob, { onEnded }) => {
    played.push(blob);
    endCurrent = onEnded;
    return { stop: () => onEnded && onEnded() };
  },
}));

import { createPlaybackQueue } from "./playback-queue";

beforeEach(() => {
  played.length = 0;
  endCurrent = null;
});

function flush() {
  return new Promise((r) => setTimeout(r, 0));
}

describe("createPlaybackQueue", () => {
  it("plays chunks strictly in order", async () => {
    const q = createPlaybackQueue();

    q.enqueue(Promise.resolve("a"));
    q.enqueue(Promise.resolve("b"));
    q.enqueue(Promise.resolve("c"));

    await flush();
    endCurrent(); // finish "a"
    await flush();
    endCurrent(); // finish "b"
    await flush();
    endCurrent(); // finish "c"
    await flush();

    expect(played).toEqual(["a", "b", "c"]);
  });

  it("skips a chunk whose synthesis rejects, then continues", async () => {
    const q = createPlaybackQueue();

    q.enqueue(Promise.resolve("a"));
    q.enqueue(Promise.reject(new Error("tts failed")));
    q.enqueue(Promise.resolve("c"));

    await flush();
    endCurrent();
    await flush();
    endCurrent();
    await flush();

    expect(played).toEqual(["a", "c"]);
  });

  it("clear() stops the current chunk and drops the rest, and calls onIdle only when it finished naturally", async () => {
    const onIdle = vi.fn();
    const q = createPlaybackQueue({ onIdle });

    q.enqueue(Promise.resolve("a"));
    q.enqueue(Promise.resolve("b"));

    await flush();
    q.clear();
    await flush();

    expect(played).toEqual(["a"]); // b never played
    expect(onIdle).not.toHaveBeenCalled();
  });

  it("calls onIdle after the last chunk plays out", async () => {
    const onIdle = vi.fn();
    const q = createPlaybackQueue({ onIdle });

    q.enqueue(Promise.resolve("only"));
    await flush();
    endCurrent();
    await flush();

    expect(onIdle).toHaveBeenCalledTimes(1);
  });
});
