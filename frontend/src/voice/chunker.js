// Segments a growing answer buffer into speakable sentence chunks so
// the first sentence can be sent to TTS before the whole answer is
// generated. Deterministic, no dependency.
//
// Never splits inside a number, "%", a course code ("MATH 301"), a
// common abbreviation, or a URL. Markdown is left for the backend's
// clean_for_speech() (each chunk is cleaned server-side by /voice/tts);
// we only strip the couple of things that would otherwise break
// sentence detection (fenced code, bare bullets).

const ABBREVIATIONS = new Set([
  "e.g", "i.e", "etc", "vs", "no", "dr", "prof", "mr", "mrs", "ms",
  "sc", "b.sc", "m.sc", "ph.d", "a.m", "p.m",
]);

const CODE_FENCE_RE = /```[\s\S]*?```/g;
const BULLET_RE = /^\s{0,4}[-*+]\s+/gm;
const SENTENCE_END_RE = /([.!?…])(["')\]]?)(\s+|\n)/g;

function looksLikeAbbreviation(textBeforePunct) {
  const lastWord = textBeforePunct.split(/\s+/).pop().toLowerCase().replace(/[^a-z.]/g, "");
  return ABBREVIATIONS.has(lastWord.replace(/\.$/, ""));
}

// A "." is not a sentence end if it sits between digits (3.5), right
// after a digit with a digit coming (v1.2), or inside a URL.
function isRealSentenceBreak(buffer, endIndex) {
  const before = buffer[endIndex - 1] || "";
  const after = buffer[endIndex + 1] || "";

  if (/\d/.test(before) && /\d/.test(after)) return false; // 3.5, 1.2
  if (buffer.slice(Math.max(0, endIndex - 8), endIndex).includes("://")) return false; // URL tail

  return true;
}

/**
 * @param {string} buffer  the full answer text accumulated so far
 * @returns {{ chunks: string[], remainder: string }}
 *   `chunks` are complete sentences ready to speak (in order);
 *   `remainder` is the trailing partial sentence to keep buffering.
 */
export function splitSpeechChunks(buffer) {
  const cleaned = buffer.replace(CODE_FENCE_RE, " ").replace(BULLET_RE, "");

  const chunks = [];
  let start = 0;
  SENTENCE_END_RE.lastIndex = 0;

  let match;
  while ((match = SENTENCE_END_RE.exec(cleaned)) !== null) {
    const punctIndex = match.index;
    const segmentBefore = cleaned.slice(start, punctIndex);

    if (looksLikeAbbreviation(segmentBefore) || !isRealSentenceBreak(cleaned, punctIndex)) {
      continue;
    }

    const end = punctIndex + match[1].length + (match[2] ? match[2].length : 0);
    const sentence = cleaned.slice(start, end).trim();

    if (sentence) chunks.push(sentence);
    start = SENTENCE_END_RE.lastIndex;
  }

  return { chunks, remainder: cleaned.slice(start) };
}

/**
 * When the stream is done, flush whatever is left as one final chunk
 * (there is no trailing whitespace/newline after the last sentence).
 */
export function finalChunk(remainder) {
  const text = (remainder || "").trim();
  return text ? [text] : [];
}
