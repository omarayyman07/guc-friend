// Parses one "event: X\ndata: {...}" SSE frame. Shared by App.jsx's
// text-mode streaming and the voice controller.

export function parseSseChunk(chunk) {
  const eventMatch = /^event: (.+)$/m.exec(chunk);
  const dataMatch = /^data: (.+)$/m.exec(chunk);

  if (!eventMatch || !dataMatch) {
    return null;
  }

  try {
    return {
      event: eventMatch[1].trim(),
      data: JSON.parse(dataMatch[1]),
    };
  } catch {
    return null;
  }
}
