// A minimal /ask/stream consumer for voice mode. It goes through the
// exact same endpoint as text mode -- same pipeline, same chat id, same
// memory, same Phase 9 resolver. App.jsx's own askQuestion() is left
// untouched; this is a separate, smaller consumer that reports tokens
// as they arrive so the controller can chunk them into speech.

import { parseSseChunk } from "../sse.js";

/**
 * @param {object} args
 * @param {string} args.apiUrl
 * @param {object} args.authHeader          e.g. { Authorization: "Bearer ..." }
 * @param {string|null} args.chatId
 * @param {string} args.question
 * @param {Array<{role,content}>} args.history
 * @param {AbortSignal} args.signal
 * @param {(delta: string, fullSoFar: string) => void} args.onToken
 * @param {(final: {chat_id,message_id,answer,sources,verification}) => void} args.onDone
 * @param {(chatId: string) => void} [args.onStart]
 * @param {"text"|"voice"} [args.mode]    "voice" asks the backend for a short, spoken-style reply
 */
export async function streamAsk({
  apiUrl,
  authHeader,
  chatId,
  question,
  history,
  signal,
  onToken,
  onDone,
  onStart,
  mode,
}) {
  const response = await fetch(`${apiUrl}/ask/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeader },
    body: JSON.stringify({ chat_id: chatId, question, history, ...(mode ? { mode } : {}) }),
    signal,
  });

  if (!response.ok || !response.body) {
    throw new Error(`HTTP ${response.status}`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let full = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop();

    for (const raw of frames) {
      const parsed = parseSseChunk(raw);
      if (!parsed) continue;

      if (parsed.event === "start") {
        onStart?.(parsed.data.chat_id);
      } else if (parsed.event === "token") {
        full += parsed.data.delta;
        onToken?.(parsed.data.delta, full);
      } else if (parsed.event === "done") {
        onDone?.(parsed.data);
      }
    }
  }
}
