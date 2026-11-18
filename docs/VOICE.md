# GUC Friend — Voice

Voice is an **interface** over the existing GUC Friend brain, not a
separate assistant. There are two ways to use it, both going through
the same three endpoints:

- **Push-to-talk** — tap the mic, speak, review the transcript, press
  send; tap "🔊 Listen" to hear any answer read back. Manual, explicit.
- **Voice mode** ("🎙 Voice" in the header) — a hands-free, turn-based
  conversation: you speak, GUC Friend answers out loud automatically,
  and starts listening again. You can interrupt it by speaking while it
  talks.

Both are orchestrated entirely by the **frontend**; the backend has no
voice-specific conversation logic:

```
you speak
   │  MediaRecorder (browser)
   ▼
POST /voice/stt ── Whisper ──▶ transcript (+ conservative normalization)
   │
   ▼  the frontend sends the transcript through the UNCHANGED route
POST /ask  /  /ask/stream
   │  intent → conversation resolution → memory → retrieval → planning → verification
   ▼
answer text  (this is authoritative and always shown)
   │
   ▼  push-to-talk: on "🔊 Listen"  |  voice mode: automatically, per sentence
POST /voice/tts ── Orpheus ──▶ audio  ──▶ playback
```

A typed question and a spoken question are byte-identical by the time
the pipeline sees them. `/voice/stt` never calls the orchestrator;
`/voice/tts` never regenerates or edits an answer.

## Providers — verified live with real audio

| | Provider | Model | Notes |
|---|---|---|---|
| STT | Groq Whisper | `whisper-large-v3` | English + Arabic + code-switching, auto language detection. Billed per audio-second (separate from the LLM token limit). The request is seeded with GUC course-code vocabulary so `MATH 301` isn't misheard. |
| TTS | Groq (Canopy Labs Orpheus) | `canopylabs/orpheus-v1-english` (voices: `autumn diana hannah austin daniel troy`) / `canopylabs/orpheus-arabic-saudi` (voices: `fahad sultan noura lulwa aisha abdullah`) | Routed per answer by dominant script. The older Groq PlayAI TTS models were decommissioned mid-project; Orpheus is the current replacement (config-driven, so a future catalogue change is a `.env` edit, not code). **Requires a one-time terms acceptance by the org admin** in the Groq console before it returns audio — confirmed accepted and working on this project's account. |

Both reuse the app's single Groq client — no second API client, no new
dependency. Set `STT_PROVIDER=mock` / `TTS_PROVIDER=mock` to run the
whole stack with no key (the test suite does this).

**Live round-trip confirmed** (real Groq, real audio, no mocking): text
→ Orpheus TTS → audio → Whisper STT → text reproduced the original
*exactly*, including the course code and percentage
(`"You may miss no more than 25% of tutorials in MATH 301."`). A full
spoken-question → real orchestrator answer → spoken-answer round trip
was also run live end to end.

## Interactive voice mode (`frontend/src/voice/`, `VoiceMode.jsx`)

**Architecture: turn-based over plain HTTP, no WebSocket, no WebRTC.**
Every turn is: browser-side voice-activity detection (VAD) ends the
turn on silence → `POST /voice/stt` → `POST /ask/stream` (streamed,
unchanged) → the frontend segments the streamed answer into sentences
as they complete and fires `POST /voice/tts` per sentence into a
playback queue → **the first sentence is spoken before the rest of the
answer has finished generating.** This is sentence-chunked early TTS,
not bidirectional realtime streaming — stated plainly, not oversold.

- `voice/vad.js` — Web Audio `AnalyserNode` energy sampling (no
  dependency). Speech-start after `VOICE_MIN_SPEECH_MS` continuously
  above threshold; speech-end (end of turn) after `VOICE_SILENCE_MS`
  continuously below it. An echo gate raises the threshold while GUC
  Friend is speaking, so its own voice leaking through the mic (despite
  `echoCancellation`) doesn't self-trigger.
- `voice/chunker.js` — deterministic sentence segmentation for TTS;
  never splits inside a decimal, a `%`, a course code, a common
  abbreviation, or a URL.
- `voice/playback-queue.js` — plays synthesized chunks strictly in
  order; a chunk whose synthesis fails is skipped, not fatal.
- `voice/controller.js` — the explicit state machine: `IDLE →
  LISTENING → USER_SPEAKING → TRANSCRIBING → THINKING → AI_SPEAKING →
  LISTENING`, with **barge-in**: user speech during `THINKING`/
  `AI_SPEAKING` (past a ~400ms guard window) aborts the in-flight
  `/ask/stream` call and clears the playback queue, then starts a new
  turn immediately — GUC Friend does not keep talking.
- `VoiceMode.jsx` — the overlay UI + wiring: user turns and streamed
  assistant turns land in the **same** `messages` state and chat id as
  text mode (via `onUserTurn`/`onAssistantToken`/`onAssistantDone`
  callbacks App.jsx already defines for typed chat), so switching
  between voice and text mode never loses the conversation.
- Ending voice mode (button, mic-permission loss, or the tab going
  hidden) stops the recorder, the VAD's `AudioContext`, the playback
  queue, and every `MediaStreamTrack` — no background recording after
  you leave.

### Turn-detection / session tuning (`GET /voice/config`)

```
VOICE_SILENCE_MS=900         # silence after speech that ends a turn
VOICE_MIN_SPEECH_MS=250      # speech shorter than this is ignored (noise)
VOICE_MAX_TURN_SECONDS=45    # hard cap on one spoken turn
VOICE_MAX_SESSION_TURNS=60   # hard cap on turns in one voice session
```

There is no server-side voice loop — these only bound the browser-side
controller's behavior.

## Configuration (`.env`)

```
VOICE_ENABLED=true
STT_ENABLED=true   STT_PROVIDER=groq   STT_MODEL=whisper-large-v3   STT_LANGUAGE=auto
STT_MAX_AUDIO_BYTES=10485760   STT_MAX_AUDIO_SECONDS=120
TTS_ENABLED=true   TTS_PROVIDER=groq
TTS_MODEL=canopylabs/orpheus-v1-english   TTS_MODEL_ARABIC=canopylabs/orpheus-arabic-saudi
TTS_VOICE=autumn   TTS_VOICE_ARABIC=fahad
TTS_FORMAT=wav   TTS_MAX_CHARS=4000   TTS_CACHE_ENABLED=false
RATE_LIMIT_VOICE_PER_MINUTE=60
VOICE_SILENCE_MS=900   VOICE_MIN_SPEECH_MS=250
VOICE_MAX_TURN_SECONDS=45   VOICE_MAX_SESSION_TURNS=60
```

`TTS_CACHE_ENABLED` is off by default: a memory-personalized answer can
contain the user's own facts, so a process-wide cache would be a
cross-user privacy risk. When enabled the cache is keyed per user.
`RATE_LIMIT_VOICE_PER_MINUTE` was raised from 15 to 60 for interactive
mode: sentence-chunked TTS makes several `/voice/tts` calls per turn.

## Languages

English, Arabic, and mixed input all work for STT (Whisper detects the
language). For TTS, Orpheus has no single mixed-language model — a
mostly-Arabic answer is spoken by the Arabic model, otherwise the
English one, so a minority-language fragment inside an answer will be
mispronounced. This is a provider limitation, not worked around with
translation.

## Transcript normalization

`app/voice/normalization.py` does exactly one thing: rewrite an
**unambiguous** spoken course code to its written form
(`"math three oh one"` → `"MATH 301"`). It never rewrites arbitrary
numbers, never touches non-course speech, never changes Arabic. The raw
transcript is returned alongside the normalized one; push-to-talk shows
it in the composer for review before sending, and voice mode shows it
in the transcript line as it's spoken.

## Security & privacy

- Every voice endpoint (`/voice/stt`, `/voice/tts`, `/voice/telemetry`,
  `/voice/config`) requires authentication and is rate-limited. Audio
  is treated as untrusted input: hard byte cap, content-type allow-list,
  and a client-side auto-stop timer.
- Uploaded audio is held in memory for the request and **discarded** —
  never written to disk, never stored in any database, never logged
  (only the byte count and derived duration).
- `/voice/telemetry` (interactive-mode session summary) carries **only
  numbers** — turn count, interruption count, latency percentiles,
  session duration — never audio, never transcript text.
- Provider/network errors are logged server-side only; the client gets
  a generic safe message and an HTTP status.
- Groq processes the audio/text per the Groq API terms.

## Failure behavior

- STT failure → the user sees "transcription failed"; nothing is sent
  (push-to-talk), or voice mode shows the error and keeps listening.
- **TTS failure never affects the answer.** It's a separate endpoint
  and the text is already displayed; a failed chunk is skipped in voice
  mode, or push-to-talk shows "couldn't play audio."
- A fatal error (microphone denied/unavailable) ends voice mode
  automatically with a clear message rather than leaving it stuck.
- Voice is fully optional: `GET /voice/config` reports capability
  flags, and every voice control is hidden when voice is disabled or
  the browser can't record.

## Observability

`GET /admin/metrics` (and `manage.py metrics`) include a `voice` block:
STT/TTS request counts, error counts, p50/p95 latency per op, total
audio seconds transcribed, plus (from `/voice/telemetry`) interactive-
session count, average turns per session, total interruptions, and
median time-to-first-audio. Per-request rows carry `voice_op` and
`audio_seconds`.

## Local development without a key

```
# backend/.env
STT_PROVIDER=mock
TTS_PROVIDER=mock
```

The mock STT returns a canned transcript; the mock TTS returns a valid
(silent) WAV. The entire UI flow, including interactive voice mode,
works offline.

## Measured latency (real Groq, live server, single-sample)

| Stage | Time |
|---|---|
| STT (spoken question → transcript) | ~1.7s |
| AI answer (`/ask`, full non-streamed answer) | ~1.6s |
| TTS (one sentence → audio) | ~6.1s |
| Push-to-talk TTS round trip (synthesize → transcribe back) | TTS 6.8s, STT 3.1s |

These are single live samples, not a benchmark suite — reported as
measured, not a guaranteed SLA. **TTS synthesis is the dominant cost**,
which is exactly why interactive voice mode speaks the first *sentence*
as soon as it's ready rather than waiting for the whole answer: real
time-to-first-audio in the streaming flow is closer to
STT + (time for the first sentence's tokens) + TTS-of-one-sentence,
not STT + full-answer + TTS. It was not re-measured with a live browser
recording this pass (see Known limitations).

## Future extension points (not built)

- True token-level streaming TTS (a provider that can start speaking
  before a full sentence exists) — today's sentence-chunking is the
  practical middle ground with the current provider.
- A dedicated audio-decode dependency for exact server-side duration
  enforcement — v1 uses the byte cap + the client auto-stop timer, and
  reads the real duration back from Whisper for analytics.
- Server-side session telemetry keyed by a shared session id across
  `/voice/stt`/`/voice/tts` calls (today, per-session numbers come only
  from the one `/voice/telemetry` summary sent at session end).

## Mobile

The backend contract is transport-plain: `/voice/stt` takes a raw audio
body with a `Content-Type` header, `/voice/tts` takes JSON and returns
audio bytes, `/voice/telemetry` takes a small numeric JSON body. A
native iOS/Android client can reuse the exact same endpoints and auth —
no browser-specific assumptions on the server side. The turn-detection/
barge-in *controller* itself (`frontend/src/voice/controller.js`) is
browser-specific (Web Audio, MediaRecorder) and would need a native
equivalent, but the backend needs no changes to support one.

## 2026-11-18 overhaul: accurate transcription, fluid conversation

Design: `docs/superpowers/specs/2026-11-18-voice-overhaul-design.md`.

- **Pre-roll recording** (`frontend/src/voice/pcm-recorder.js`).
  - Voice mode used to start its `MediaRecorder` only after the VAD had
    heard about 250 ms of speech, so the first words of every turn were
    lost. One recorder now runs for the whole session.
  - It keeps the last 600 ms in memory and sends each turn as a 16 kHz mono
    WAV.
  - Measured on real speech: the old path turned "When is the quiz…?" into
    "That's a quiz…".
- **Conversation-aware transcription** (`backend/app/voice/stt_quality.py`).
  - The last two chat messages go in an `X-STT-Context` header, never the
    URL.
  - Whisper's prompt becomes the GUC vocabulary, plus the course codes
    found, plus the recent text, at most 800 chars. With it, "Dr. Haney"
    became "Dr. Hany".
- **Noise filter.**
  - Segments with `no_speech_prob > 0.6` and `avg_logprob < -1` are
    dropped.
  - A transcript that's only a known Whisper artefact ("Thank you.",
    "Thanks for watching", "." …) of 4 words or fewer becomes empty, so
    voice mode keeps listening.
  - Real short replies ("yes", "no", "okay") are kept.
- **Browser voice** (`frontend/src/voice/speaker.js`).
  - Groq TTS on the free plan is 100 requests a day and 1,200 characters a
    minute, so voice mode ran dry. Voice mode and the 🔊 Listen button now
    speak with `speechSynthesis`.
  - It picks an Arabic voice for Arabic text and prefers "Natural" voices.
  - Markdown is stripped before speaking.
  - Server TTS remains only as the fallback when the device has no voices.
- **Spoken-style answers.** Voice mode sends `mode: "voice"` to
  `/ask/stream`, and `VOICE_REPLY_GUIDANCE` asks for one to three short
  spoken sentences with no markdown. The chat still shows the text.
- **Not verifiable by Claude:** a real microphone conversation. The owner
  has to test it.
