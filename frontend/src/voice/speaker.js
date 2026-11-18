// Browser speech output (2026-11-18 voice overhaul).
//
// Voice mode used Groq's TTS for every sentence; on the free plan that is
// 100 requests a day and ~1,200 characters a minute, shared by everyone,
// so voice mode ran out after a few conversations. The browser's own
// speechSynthesis starts almost instantly, needs no server round-trip and
// has no quota. Quality depends on the device's voices: Edge / Windows 11
// "Natural" voices are very good; phones are fine.
//
// play(text, { onEnded }) -> { stop } matches what the playback queue
// expects from playAudioBlob, so the queue, chunking and barge-in all
// work unchanged.

const ARABIC_RE = /[؀-ۿ]/;
const NATURAL_RE = /natural|neural|online|premium|enhanced/i;

export function createBrowserSpeaker({
  synth = typeof window !== "undefined" ? window.speechSynthesis : null,
  Utterance = typeof window !== "undefined" ? window.SpeechSynthesisUtterance : null,
} = {}) {
  // Chrome loads voices asynchronously; getVoices() is re-read every time.
  if (synth?.addEventListener) {
    try {
      synth.addEventListener("voiceschanged", () => {});
    } catch {
      /* older browsers */
    }
  }

  function voices() {
    try {
      return synth?.getVoices?.() || [];
    } catch {
      return [];
    }
  }

  function isSupported() {
    return Boolean(synth && Utterance && voices().length > 0);
  }

  function pickVoice(text) {
    const wanted = ARABIC_RE.test(text || "") ? "ar" : "en";
    const matching = voices().filter((v) => (v.lang || "").toLowerCase().startsWith(wanted));
    if (matching.length === 0) return null;
    return (
      matching.find((v) => NATURAL_RE.test(v.name || "")) ||
      matching.find((v) => v.localService) ||
      matching[0]
    );
  }

  function play(text, { onEnded } = {}) {
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      onEnded?.();
    };

    const utterance = new Utterance(text);
    const chosen = pickVoice(text);
    if (chosen) {
      utterance.voice = chosen;
      utterance.lang = chosen.lang;
    } else {
      utterance.lang = ARABIC_RE.test(text || "") ? "ar" : "en";
    }
    utterance.rate = 1.05;
    utterance.onend = finish;
    utterance.onerror = finish;

    try {
      synth.speak(utterance);
    } catch {
      finish();
    }

    return {
      stop() {
        try {
          synth.cancel();
        } catch {
          /* nothing playing */
        }
        finish();
      },
    };
  }

  function cancel() {
    try {
      synth?.cancel();
    } catch {
      /* nothing playing */
    }
  }

  return { isSupported, pickVoice, play, cancel };
}

// Markdown is for the screen: "**25%**" or "| Week | Topic |" read aloud
// is noise. Strip formatting before speaking (the chat keeps the text).
export function cleanForSpeech(text) {
  return (text || "")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/https?:\/\/\S+/g, " ")
    .replace(/^\s*\|?\s*:?-{2,}.*$/gm, " ")
    .replace(/\|/g, ", ")
    .replace(/^\s{0,3}#{1,6}\s*/gm, "")
    .replace(/^\s*(?:[-*+]|\d+[.)])\s+/gm, "")
    .replace(/(\*\*|__|\*|_|~~)(.+?)\1/g, "$2")
    .replace(/\s+/g, " ")
    .trim();
}

// What voice mode plugs into its playback queue. Uses the browser voice
// when the device has one; otherwise falls back to the server's TTS
// (fetch audio for the sentence, then play it). Same {stop} contract.
export function createSpeechPlayer({ speaker, synthesize, playBlob }) {
  return {
    play(text, { onEnded } = {}) {
      const spoken = cleanForSpeech(text);
      if (!spoken) {
        setTimeout(() => onEnded?.(), 0);
        return { stop() {} };
      }

      if (speaker?.isSupported()) {
        return speaker.play(spoken, { onEnded });
      }

      let stopped = false;
      let current = null;
      let ended = false;
      const finish = () => {
        if (ended) return;
        ended = true;
        onEnded?.();
      };

      Promise.resolve()
        .then(() => synthesize(spoken))
        .then((blob) => {
          if (stopped) return finish();
          current = playBlob(blob, { onEnded: finish });
        })
        .catch(finish);

      return {
        stop() {
          stopped = true;
          try {
            current?.stop();
          } catch {
            /* already stopped */
          }
          finish();
        },
      };
    },
  };
}
