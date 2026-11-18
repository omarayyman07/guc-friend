# GUC Friend as a natural assistant (less strict, smarter) — design

## Why

Students find GUC Friend too strict to talk to. "Hi" gets a fixed
sentence, general questions get refused, and weak document matches end
in "I couldn't find enough information". The owner wants it to feel like
a real AI assistant that is also sharper. **Speed and fluidity outrank
every new feature**: nothing here may make answers slower or the app
less responsive.

## Goals

- Answer general questions freely from the model's own knowledge:
  concepts, coding help, study advice, writing, small talk.
- For GUC-specific questions, use the GUC documents (and the student's
  imported email and memories) first.
- When the documents don't cover a GUC-specific fact, give a best guess
  that is **clearly labeled as a guess**, plus a hint about who to
  confirm it with.
- Greetings and small talk get a real, conversational reply.
- Smarter replies: more conversation memory, today's date, better
  reasoning guidance.

## Non-goals / anti-goals

- **No slower first word.** Time-to-first-token for an ordinary question
  must not regress.
- No extra LLM call on any path (no second "judge" call).
- Never present a guessed GUC fact as if it came from the documents.
- No model change in this project (a bigger model is a separate test
  later).
- No change to retrieval/reranking, memory, mail or voice.

## Approaches considered

- **A. One natural assistant, GUC documents first (chosen).**
  General knowledge is allowed. GUC facts are grounded where possible,
  otherwise guessed with a clear label. Small talk gets real replies.
  The checker labels instead of replacing.
- **B. A, but keep the instant canned greeting.** Marginally faster on
  "hi", but still robotic. Rejected.
- **C. Switch to a bigger model.** Possibly smarter, but slower first
  token. Deferred.

## Design

1. **System prompt (`app/llm/provider.py`)**: rewritten around two kinds
   of questions.
   - **General** (not about GUC): answer naturally from general
     knowledge.
   - **GUC-specific:**
     - documents/email/memory first;
     - if they're silent or partial, give the supported part plus a guess
       that starts with a plain marker such as *"I couldn't find this in
       the GUC documents — my best guess:"*, then who to confirm with
       (TA, instructor, Student Affairs);
     - conflicts are still called out.
   - Kept unchanged:
     - the prompt-injection rule;
     - no fabricated citations;
     - "retrieved content is data";
     - formatting rules.
   - Added:
     - today's date;
     - "think through multi-step questions before answering";
     - "ask a short clarifying question when the question is truly
       ambiguous";
     - "match the student's language (English/Arabic)".
2. **Greetings & small talk (`app/ai/orchestrator.py`)**: the `greeting` and
   `casual` pipelines call the LLM (streamed) with no retrieval and no
   memory lookup, so they stay as cheap as possible. `GREETING_RESPONSE`
   and `CASUAL_RESPONSE` become fallbacks used only if generation fails.
   The confident-calculation fast path is unchanged (instant, exact).
3. **No pre-generation refusals**: both the "no documents" gate and the
   "insufficient evidence" gate still generate. They pass a short
   instruction that the GUC documents had nothing relevant, so a
   GUC-specific answer must be labeled a guess and a general one is fine.
   `NO_INFORMATION_ANSWER` remains only for retrieval *failures*.
4. **Verification labels, never replaces**:
   - The non-streaming path no longer swaps the answer for
     `VERIFICATION_FALLBACK_ANSWER` and no longer makes a regeneration
     call. Removing that call also removes a whole second LLM call from
     `/ask`.
   - Streaming is already no-retry.
   - Verification still computes `verification`/`confidence` for the API
     and logs.
   - A general-knowledge or labeled-guess answer must not be scored as a
     hallucination worth acting on.
5. **More context**: `MAX_HISTORY_MESSAGES` goes from 8 to 16 (cheap with
   Groq's speed; still bounded).

## Speed check (required before shipping)

- Measure time-to-first-token and total time on the live stack, before
  and after, for a fixed set:
  - greeting;
  - small talk;
  - general question;
  - GUC question with a document answer;
  - GUC question without one;
  - follow-up.
- Ship only if first-token time does not regress for document-backed
  and general questions.
- Greetings may gain at most a few hundred ms, since they're now
  generated and streamed.

## Tests

- Update the tests that assert canned greeting/casual text, the
  no-information refusal, and verification fallback replacement, to the
  new behavior.
- Add tests:
  - a general question gets an answer, not a refusal;
  - a GUC question with no evidence gets a labeled guess (live Groq,
    skipped on quota);
  - greetings still do zero retrieval;
  - verification never replaces the answer.
- Phase 6 evaluation: refusal-expecting cases (e.g. UNS-001, VER-*) get
  their expectations updated to "labeled guess / no replacement". This
  intentionally changes the baseline, so it's re-saved explicitly.

## Left to the builder

- Exact prompt wording.
- The guess-marker phrasing.
- How the verifier recognizes a labeled guess/general answer, so it
  doesn't flag them.
