// Sequential audio playback. Each item is a Promise<Blob> (a TTS chunk
// being synthesized). Plays strictly in enqueue order; a chunk that
// fails to synthesize or play is skipped, not fatal. clear() stops the
// current chunk and drops everything pending (barge-in / End Voice).

import { playAudioBlob } from "../voice.js";

// `play(item, { onEnded }) -> { stop }` plays one item: by default an
// audio Blob via playAudioBlob; voice mode injects the browser speaker,
// whose items are the sentences' text.
export function createPlaybackQueue({ onIdle, play = playAudioBlob } = {}) {
  const pending = [];
  let current = null; // { stop } from playAudioBlob
  let playing = false;
  let cleared = false;
  // Resolver for the chunk currently being awaited. Pausing an <audio>
  // and blanking its src does not reliably fire "ended", so clear() has
  // to release the pump itself -- otherwise the loop waits forever and
  // `playing` never returns to false.
  let releaseCurrent = null;

  async function pump() {
    if (playing) return;
    playing = true;

    while (pending.length > 0) {
      if (cleared) break;

      // Each pending entry is already `.catch`-guarded in enqueue(), so
      // a failed synthesis resolves to null here -> the chunk is skipped.
      const blob = await pending.shift();

      if (cleared || !blob) continue;

      await new Promise((resolve) => {
        let done = false;
        const finish = () => {
          if (done) return;
          done = true;
          releaseCurrent = null;
          resolve();
        };
        releaseCurrent = finish;
        try {
          current = play(blob, { onEnded: finish });
        } catch {
          finish();
        }
      });

      current = null;
    }

    playing = false;

    if (!cleared && onIdle) onIdle();
  }

  return {
    enqueue(blobPromise) {
      if (cleared) return;
      pending.push(Promise.resolve(blobPromise).catch(() => null));
      pump();
    },
    clear() {
      cleared = true;
      pending.length = 0;
      try {
        current?.stop();
      } catch {
        /* already torn down */
      }
      current = null;
      releaseCurrent?.();
    },
    reset() {
      cleared = false;
      pending.length = 0;
      playing = false;
      current = null;
      releaseCurrent = null;
    },
    get size() {
      return pending.length + (current ? 1 : 0);
    },
    get isPlaying() {
      return playing;
    },
  };
}
