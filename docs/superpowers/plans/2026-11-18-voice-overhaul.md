# Voice Overhaul Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Accurate voice transcription and a fluid spoken conversation: pre-roll recording, context-aware and noise-filtered Whisper, browser speech output, and short spoken-style answers.

**Architecture:**
- **Frontend:** a persistent PCM recorder with a 600 ms pre-roll replaces per-turn `MediaRecorder` in voice mode. The playback queue gains a pluggable `play` function, so browser `speechSynthesis` plays text chunks through the same queue.
- **Backend:**
  - `/voice/stt` reads an `X-STT-Context` header into the Whisper prompt and filters noise artefacts;
  - `/ask/stream` accepts `mode: "voice"`, which adds spoken-reply guidance.

**Tech Stack:** React/Vitest, Web Audio `ScriptProcessorNode`, `speechSynthesis`, FastAPI, Groq Whisper.

**Spec:** `docs/superpowers/specs/2026-11-18-voice-overhaul-design.md`

## Global Constraints

- Pre-roll: 600 ms. WAV: 16 kHz, mono, 16-bit PCM, `audio/wav`.
- `X-STT-Context`: URI-encoded, at most 600 chars after decoding. Never put context in the URL.
- Whisper prompt: at most 800 chars.
- Noise filter: drop a segment if `no_speech_prob > 0.6` **and** `avg_logprob < -1.0`. Drop the whole transcript if, after the segment filter, it is empty, punctuation-only, or a known artefact of at most 4 words.
- `mode` is `"text"` (default) or `"voice"`. Voice guidance is only added when `mode == "voice"`.
- No transcript text in logs.
- Text mode is unchanged. The push-to-talk recorder (`createRecorder`) is unchanged.

## Review Focus

- **Real short answers like "yes", "no", "okay", "شكرا" (Arabic for "thanks") must not be dropped as noise.** Only listed artefacts are dropped: "thank you", "thanks for watching", "subscribe", "you", "bye", ".". "Yes"/"no" are kept. (Task 1 test.)
- **No voices installed, or `speechSynthesis` missing:** fall back to `/voice/tts`, and voice mode still works. (Task 4 test.)
- **Arabic answer text:** an `ar*` voice is chosen when available; otherwise the default voice is used, never silence. (Task 3 test.)
- **Barge-in while the browser is speaking:** `speechSynthesis.cancel()` is called. (Task 3 test via `queue.clear`.)
- **End Voice:** the PCM recorder's audio nodes are disconnected and the context closed, so no mic leak. (Task 2 test.)

---

### Task 1: STT quality — context prompt + noise filter (backend)

**Files:**
- Create: `backend/app/voice/stt_quality.py`.
- Modify:
  - `app/voice/models.py`: `STTResult.segments: list[dict] = []`;
  - `app/voice/providers/{base,mock,groq_stt}.py`: `transcribe(..., prompt: str | None = None)`;
  - `app/voice/service.py`: `transcribe(..., context: str | None = None)`;
  - `app/main.py` `/voice/stt`.
- Test: `backend/tests/test_voice_stt_quality.py`; extend `tests/test_voice_api.py`.

**Interfaces:**
- Produces:
  - `build_whisper_prompt(context: str | None) -> str`, which always starts with the GUC vocabulary, appends course codes and context, and is at most 800 chars;
  - `clean_transcript(text: str, segments: list[dict]) -> str`.

- [ ] **Tests:**
  - `test_prompt_without_context_is_vocabulary`;
  - `test_prompt_includes_context_and_course_codes` (context "We discussed CSEN 401 and Dr. Hany" → "CSEN 401" and "Hany" in the prompt);
  - `test_prompt_is_bounded` (context of 5000 chars → prompt ≤ 800);
  - `test_artefact_transcripts_are_dropped` (" .", "Thank you.", "Thanks for watching!" → "");
  - `test_real_short_answers_are_kept` ("Yes.", "No", "okay", "شكرا");
  - `test_low_confidence_noise_segments_are_dropped` (segments `[{"text":" hmm","no_speech_prob":0.9,"avg_logprob":-1.5},{"text":" What is MATH 301?","no_speech_prob":0.01,"avg_logprob":-0.2}]` → "What is MATH 301?");
  - `test_stt_route_passes_decoded_context_header` (mock STT records the prompt; header `X-STT-Context: CSEN%20401` → prompt contains "CSEN 401").

  Run them and confirm they fail.
- [ ] **Implement:**
  - Groq: read `response.segments` into dicts (`text`, `no_speech_prob`, `avg_logprob`) and use `prompt or build_whisper_prompt(None)`.
  - Service: `prompt = build_whisper_prompt(context)`, then `transcript = clean_transcript(result.transcript, result.segments)`.
  - Route: decode the header with `urllib.parse.unquote` and cut it to 600 chars.
- [ ] **Run:** `python -m pytest tests/test_voice_stt_quality.py tests/test_voice_api.py tests/test_voice_providers.py tests/test_voice_pipeline.py -q` → pass.

### Task 2: Persistent PCM recorder with pre-roll (frontend)

**Files:**
- Create: `frontend/src/voice/pcm-recorder.js`, `pcm-recorder.test.js`.
- Modify: `frontend/src/voice/controller.js`. The default `createRecorderForStream` becomes `createPcmRecorder`. The recorder is created once in `start()` and is no longer recreated after each turn. `stop()` calls `recorder.dispose?.()`.

**Interfaces:**
- Produces: `createPcmRecorder(stream, { preRollMs = 600, maxSeconds = 45, targetRate = 16000, AudioContextImpl })` → `{ start(), stop(): Promise<Blob>, cancel(), dispose() }`.
- Exported helpers:
  - `encodeWav(samples: Float32Array, sampleRate: number) -> Blob`;
  - `downsample(samples: Float32Array, fromRate, toRate) -> Float32Array`.

- [ ] **Tests:**
  - `test pre-roll audio captured before start() is included`: a fake AudioContext feeds 0.5 s of ones, then start(), 0.5 s of twos, then stop(). The decoded samples begin with ones.
  - `test WAV header`: RIFF, `fmt`, PCM, 1 channel, 16000 Hz, 16-bit.
  - `test downsample 48k→16k length`.
  - `test turn capped at maxSeconds`.
  - `test dispose disconnects nodes and closes the context`.
  - **Controller:** `reuses one recorder across turns` (the factory is called once for two turns), and `stop() disposes the recorder`.
- [ ] Implement with a `ScriptProcessorNode` (4096, 1 in, 1 out) connected to `ctx.destination`; the output is left silent.
- [ ] **Run:** `npx vitest run --pool=forks src/voice` → pass.

### Task 3: Browser speaker + pluggable playback (frontend)

**Files:**
- Create: `frontend/src/voice/speaker.js`, `speaker.test.js`.
- Modify: `frontend/src/voice/playback-queue.js` (`createPlaybackQueue({ onIdle, play = playAudioBlob })`).

**Interfaces:**
- Produces: `createBrowserSpeaker({ synth = window.speechSynthesis, Utterance = window.SpeechSynthesisUtterance })` → `{ isSupported(): boolean, play(text, { onEnded }) -> { stop }, pickVoice(text) -> SpeechSynthesisVoice | null }`.
- `isSupported()` is false when `synth` or `Utterance` is missing, or when `getVoices()` is empty after voices load.
- `pickVoice` rules:
  - Arabic script → a voice whose `lang` starts with `ar`;
  - otherwise one starting with `en`;
  - prefer names containing "Natural", "Neural" or "Online", then `localService`, then any voice in that language, then `null` (the browser default).
- `stop()` calls `synth.cancel()`.

- [ ] **Tests:**
  - picks an Arabic voice for Arabic text;
  - prefers a "Natural" English voice;
  - returns `null` (still speaks) when no voice matches;
  - `play` resolves `onEnded` on the utterance's `onend` and on `onerror`;
  - `stop` cancels;
  - `isSupported` is false without `speechSynthesis`;
  - **queue:** `play` is injected and receives the queued item (a string) in order.
- [ ] **Run:** vitest → pass.

### Task 4: Wire voice mode: browser speech, context header, voice reply mode

**Files:**
- Modify:
  - `frontend/src/VoiceMode.jsx`;
  - `frontend/src/voice/controller.js` (`speechPlayer` option);
  - `frontend/src/voice/ask-stream.js` (`mode` field);
  - `frontend/src/App.jsx` (the Listen button uses the browser speaker when it's supported).
- Test: `VoiceMode.test.jsx`, `App.test.jsx`.

**Interfaces:**
- Consumes: Task 2 `createPcmRecorder`, Task 3 `createBrowserSpeaker`.
- Controller option `speechPlayer?: { play }`: when given, the queue is created with `play: speechPlayer.play` and items are the text chunks themselves (the synthesize step is skipped).
- `streamAsk({ ..., mode })` sends `mode` in the JSON body.

- [ ] **Tests:**
  - VoiceMode posts `/ask/stream` with `mode: "voice"`;
  - STT fetch carries an `X-STT-Context` header containing the previous assistant text;
  - with the speaker supported, `/voice/tts` is never called;
  - with it unsupported, `/voice/tts` is used;
  - the App Listen button speaks through the browser speaker when supported.
- [ ] **Run:** full `npx vitest run --pool=forks` → pass; `npm run build` passes.

### Task 5: Voice reply mode (backend)

**Files:**
- Modify:
  - `backend/app/main.py`: `QuestionRequest.mode: Literal["text", "voice"] = "text"`, passed to `process_message_stream(..., reply_mode=request.mode)`;
  - `backend/app/ai/orchestrator.py`: `VOICE_REPLY_GUIDANCE`. With `reply_mode == "voice"` it's joined into the small-talk instructions and the knowledge `pipeline_guidance`.
- Test: `backend/tests/test_orchestrator_natural.py`.

- [ ] **Tests (stand-in LLM):**
  - `test_voice_mode_adds_spoken_reply_guidance`;
  - `test_text_mode_has_no_voice_guidance`;
  - invalid `mode` → 422.
- [ ] **Run:** the deterministic backend suite → pass.

### Task 6: Verify, document, ship

- [ ] **Live STT:** take Groq TTS audio of known sentences (16 kHz WAV) and send it to the local `/voice/stt` with and without context. Compare the transcripts, and confirm a noise-only clip returns empty.
- [ ] **Browser pane:** open the local app and confirm `speechSynthesis.getVoices()` lists voices and the Listen button speaks with no `/voice/tts` request.
- [ ] Update `docs/VOICE.md` and append to CLAUDE.md; commit; deploy (ask the owner first); push.
- [ ] **Owner:** do a real microphone test on the live site.
