# Voice mode overhaul: accurate transcription, fluid conversation — design

## Why

The owner reports that voice mode transcribes poorly ("works barely,
very inaccurate") and that the back-and-forth isn't fluid. **Speed and
fluidity are the top priority** for GUC Friend overall.

## What we found (measured 2026-11-18)

Accuracy:
1. **Clipped sentence starts.** `controller.js` starts the
   `MediaRecorder` only when the VAD fires `onSpeechStart`, which takes
   ≥250 ms of continuous speech, later still once the noise-calibrated
   floor is raised. The first word or syllable never reaches Whisper.
2. **No conversation context.** Whisper gets the same fixed vocabulary
   hint on every turn (`_VOCAB_PROMPT`). Names, course codes and terms
   just used in the conversation aren't hinted.
3. **Noise becomes text.** Whisper hallucinates on noise or near-silence:
   a 2 s tone came back as `" ."`, and "Thank you." is a known artefact.
   Those are sent to the assistant as questions.
4. **Language flips** on short clips (auto-detect), between Arabic and
   English.

Fluidity:
5. **Groq TTS quota.** Orpheus on this account allows **100 requests a
   day and 1,200 characters a minute** (from the `x-ratelimit-*`
   headers). Voice mode sends one request per sentence, so a few
   conversations exhaust the day. Latency itself is about 1.5 s per
   sentence.
6. **Answers are written for the screen** (markdown, lists, tables,
   long), which is slow and robotic to listen to and costs more tokens.

Whisper is fine to keep: 2,000 requests a day, about 0.9 s per turn,
and it handles Arabic and English.

## Goals

- Transcripts that contain the whole utterance and favour the words of
  the current conversation.
- No noise-only "questions".
- A spoken reply that starts almost immediately, with no daily quota.
- Short, natural spoken answers in voice mode; the chat still shows the
  text.

## Non-goals / anti-goals

- No slower turn: end-of-speech → first spoken word must not get
  slower.
- No new paid service, no WebSocket or streaming STT, no
  server-side voice loop.
- Text mode and its prompt are unchanged; push-to-talk recording is
  unchanged.
- Never send conversation text in a URL (it would end up in access
  logs).

## Approaches considered (speech output)

- **A. Browser speech synthesis (`window.speechSynthesis`) — chosen by
  the owner.** Instant, free, unlimited, no server round-trip. Quality
  depends on the device's installed voices (very good "Natural" voices
  on Edge and Windows 11; Arabic depends on installed voices).
- **B. Keep Groq Orpheus.** One consistent voice, but 100 sentences a day
  on the free plan.
- **C. Hybrid.** Groq first, browser when the quota runs out. The voice
  can change mid-conversation, and it's more complex.

## Design

### Speaking (frontend)

- New `frontend/src/voice/speaker.js`:
  - `createBrowserSpeaker()` wraps `speechSynthesis`.
  - Picks a voice per utterance by the text's script: Arabic text gets an
    `ar*` voice, otherwise English. It prefers local "Natural"/"Neural"
    voices, then any voice for that language.
  - Exposes `isSupported()`, `speak(text) -> Promise`, `cancel()`.
- **Voice mode** uses it through the existing playback-queue contract.
  The queue already plays chunks strictly in order and supports
  `clear()` for barge-in; `clear()` calls `speechSynthesis.cancel()`.
  The existing sentence chunker is unchanged, so the first sentence
  starts while the rest streams.
- **The "🔊 Listen" button** on answers uses the same browser speaker.
  Owner's choice of voice applied consistently, and the same quota
  problem would hit it otherwise.
- **Fallback:** if `speechSynthesis` is missing or has no voices, use the
  existing `/voice/tts` (Groq) path. The voice-mode button stays
  available.
- **Echo gate:** the existing echo gate (raised VAD threshold while the
  assistant speaks) and the 400 ms barge-in guard stay. Speech-synthesis
  output may bypass the browser's echo cancellation, so it's verified on
  real hardware.

### Recording with pre-roll (frontend)

- New `frontend/src/voice/pcm-recorder.js`:
  - Captures mono PCM from the voice-mode mic stream through the
    AudioContext the VAD already opens (`ScriptProcessorNode`, available
    everywhere and fine at this scale).
  - Keeps a rolling **pre-roll** of the last **600 ms** while listening.
  - On speech start it keeps that pre-roll and appends; on speech end it
    returns a **16 kHz mono 16-bit WAV** (Whisper's native rate, about
    32 KB/s, capped by `max_turn_seconds`).
- `controller.js` uses it instead of starting a `MediaRecorder` at
  speech onset. The rest of the state machine (turns, barge-in, teardown,
  telemetry) is unchanged.

### Transcription (backend, `/voice/stt`)

- **Context hint.** The frontend sends recent context in an
  `X-STT-Context` header: the last assistant reply plus the last user
  turn, URI-encoded, capped at 600 chars. `GroqWhisperSTT` builds the
  Whisper `prompt` as the GUC vocabulary plus the course codes and
  context text, kept within Whisper's prompt budget (about 224 tokens,
  ~800 chars). The prompt's language also nudges language detection
  toward the conversation's language.
- **Noise filter.** From `verbose_json` segments, drop a segment when
  `no_speech_prob > 0.6` and `avg_logprob < -1.0`. Then, if the whole
  transcript is empty, punctuation-only, or a known Whisper artefact
  ("thank you", "thanks for watching", "you", "bye", "subscribe"…) and
  ≤ 4 words, return an empty transcript. The controller already returns
  to listening on an empty transcript.
- The raw transcript is still not logged; logging stays counts-only.

### Spoken-style answers (backend)

- `/ask/stream` accepts an optional `mode: "voice"` (default `"text"`).
  The orchestrator then adds `VOICE_REPLY_GUIDANCE`:
  - reply in one to three short spoken sentences unless asked for more;
  - no markdown, lists, tables or links;
  - say numbers and course codes naturally;
  - offer to give more detail.
- No other pipeline change: same retrieval, memory, email and grounding
  rules.

## Speed check (before shipping)

- STT round-trip on synthesized speech: before vs after, same clip.
- Time from "speech ended" to "first spoken word", measured by the
  controller's existing telemetry (`ttfa`). Browser speech should start
  within ~100 ms of the first sentence arriving.
- Answer length and first-token time in voice mode vs text mode.

## Tests

- **Frontend:**
  - speaker: voice selection by script, cancel, fallback when
    unsupported;
  - pcm-recorder: pre-roll kept, WAV header and sample rate correct,
    turn cap;
  - controller: speech-start audio is included (pre-roll), barge-in
    cancels speech;
  - VoiceMode: sends `mode: "voice"` and the context header;
  - Listen button uses the browser speaker.
- **Backend:**
  - prompt building with context (bounded, course codes kept);
  - noise filter (artefact phrases dropped, real short answers like "yes"
    kept);
  - header decoding and size cap;
  - `mode: "voice"` adds the guidance (stand-in LLM, no Groq).
- **Live:** STT on synthesized speech; browser speech in the browser
  pane. The **owner's own microphone test is still required**: Claude
  can't speak into a real mic.

## Left to the builder

- The exact artefact phrase list.
- Voice-ranking heuristics.
- The exact prompt wording.
- Whether pre-roll is 500 or 700 ms if testing shows a difference.
