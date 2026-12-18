---
title: GUC Friend
emoji: 🎓
colorFrom: indigo
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
---

<!-- The block above is Hugging Face Spaces configuration, not project
     documentation. It is what tells the Space to run this repo's
     Dockerfile (sdk: docker) on port 7860. Without it a Space falls
     back to whatever SDK was picked in the web form -- "static" serves
     plain files and cannot run Python at all. Leave it at the very top
     of this file; it is ignored everywhere else. -->

<div align="center">

# GUC Friend

**A retrieval-augmented AI assistant for German University in Cairo students that answers only from official university documents, cites its sources, verifies every claim before replying, and says "I don't know" instead of guessing.**

![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React%2019-20232A?logo=react&logoColor=61DAFB)
![Vite](https://img.shields.io/badge/Vite-646CFF?logo=vite&logoColor=white)
![ChromaDB](https://img.shields.io/badge/ChromaDB-vector%20search-orange)
![SQLite](https://img.shields.io/badge/SQLite-FTS5-003B57?logo=sqlite&logoColor=white)
![Groq](https://img.shields.io/badge/LLM-Groq-F55036)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![Ample](https://img.shields.io/badge/deployed%20on-Ample-5B5BD6)
![Liquid glass UI](https://img.shields.io/badge/UI-liquid%20glass-8FD3FF)

### [**Try the live app →**](https://7wayntax4twg.ample.run)

[Overview](#overview) •
[Architecture](#architecture) •
[Retrieval](#hybrid-retrieval) •
[Verification](#verification-and-self-correction) •
[Memory](#long-term-memory) •
[Email import](#guc-email-import) •
[Interface](#interface-liquid-glass-design) •
[Security](#authentication-and-security) •
[Evaluation](#evaluation-and-testing) •
[Deployment](#deployment) •
[Getting started](#getting-started)

</div>

> [!TIP]
> Every diagram in this README is a live Mermaid diagram. On GitHub, hover over a diagram and use the controls in its corner to **zoom, pan, or open it full screen**. Sections marked with ▸ expand when you click them.

---

## Overview

Students ask questions in plain language, such as *"What is the remarking fee?"* or *"Does failing MATH 301 affect my graduation?"*, and GUC Friend answers using official GUC documents, with citations back to the exact source.

Most chatbots answer confidently whether or not they know. GUC Friend is engineered around the opposite principle: **an answer is only shown if it can be traced back to the evidence.**

| Capability | How it works |
| --- | --- |
| **Grounded answers** | Hybrid retrieval (semantic, lexical, and exact-match search) over an indexed document corpus, with citations on every answer. |
| **Hallucination control** | A deterministic verifier checks each sentence and every number against the evidence, retries once with targeted guidance, and otherwise falls back to an honest "couldn't verify" reply. |
| **Conversation awareness** | Follow-ups like *"what about its prerequisites?"* are resolved deterministically where possible, with an LLM rewriter as the fallback. |
| **Multi-step reasoning** | A bounded, validated planner splits compound questions into sub-queries before answering. |
| **Personal memory** | Remembers durable facts a student shares (major, preferences, goals), privately per account, without logging conversations. |
| **Personal email** | Imports a student's GUC Inbox, including PDF and Word attachments, so the AI can answer *"when is my quiz?"* from their own email, with citations. |
| **Voice** | Push-to-talk and a hands-free voice mode in English, Arabic, and mixed speech. |
| **Liquid glass interface** | Real refractive glass built from SVG displacement filters, over a light field that reacts while the AI is thinking, with fallbacks for every browser. |
| **Production foundations** | JWT auth, per-tier rate limiting, strict per-user data isolation, request IDs, health and readiness probes, and usage metrics. Deployed live on Ample. |

### By the numbers

| | |
| :---: | --- |
| **3** | retrieval sources merged with Reciprocal Rank Fusion |
| **0** | extra LLM calls spent on answer verification (fully deterministic) |
| **9** | intent categories, mostly classified without an LLM call |
| **6** | memory types with their own lifecycle rules |
| **250+** | automated backend tests, including real multi-user isolation tests |
| **~44** | hand-built golden evaluation cases across 13 categories, with regression thresholds |
| **7** | supported document formats, ingested with no code changes |

---

## Scope: what it can and can't answer

GUC Friend only answers from documents that have actually been added to its knowledge base. When it doesn't have the information, it says so plainly: *"I couldn't find enough official GUC information to answer that."*

| | |
| --- | --- |
| ✅ **Answers well** | Questions about the documents currently loaded (a MATH 301 syllabus, the remarking regulations, several exam schedules), follow-up questions, simple calculations, personalized answers that use facts the student shared, and questions about the student's own imported GUC email. |
| ⏳ **Can't answer yet** | Most courses, registration and graduation rules, campus facilities, admissions, and the academic calendar, because those documents are not in the corpus yet. |
| 🚫 **Won't answer** | General non-GUC questions from the model's own knowledge. It stays in its lane. |

> [!NOTE]
> The *architecture* is general and built to scale. The *data* is currently 6 documents (about 90 chunks). See [`docs/COVERAGE.md`](docs/COVERAGE.md) for an honest per-domain breakdown and [`docs/LAUNCH.md`](docs/LAUNCH.md) for launch readiness.

---

## Architecture

Every message flows through a single orchestrator (`app/ai/orchestrator.py`). The FastAPI routes are thin wrappers around it. For the full engineering reference, see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

```mermaid
flowchart TB
    ui["React 19 + Vite client<br/>SSE streaming"]
    api["FastAPI<br/>JWT auth, rate limits, request IDs"]
    intent{"Intent classifier<br/>9 intents"}
    fast["Shortcut pipelines<br/>greeting, casual, calculation"]
    ctx["Context resolution<br/>deterministic resolver, then LLM rewriter"]
    clar["Clarifying question"]
    plan{"Multi-hop<br/>question?"}
    planner["Bounded planner<br/>decompose, validate, execute"]
    tools["Tool registry<br/>knowledge_search, mail_search,<br/>calculator, memory_search"]
    evidence["Context manager<br/>evidence blocks, conflict resolution"]
    gate{"Enough<br/>evidence?"}
    refuse["Honest refusal"]
    gen["Answer generation<br/>Groq LLM"]
    verify{"Verification"}
    answer["Answer + citations<br/>+ confidence"]
    db[("SQLite")]
    mem["Memory extraction<br/>background task"]

    ui -- "HTTP / SSE" --> api --> intent
    intent -- "HIGH confidence" --> fast --> answer
    intent -- "otherwise" --> ctx
    ctx -- "ambiguous reference" --> clar
    ctx --> plan
    plan -- "yes" --> planner --> tools
    plan -- "no" --> tools
    tools --> evidence --> gate
    gate -- "no" --> refuse
    gate -- "yes" --> gen --> verify
    verify -- "PASS" --> answer
    verify -- "REVISE, 1 retry" --> gen
    verify -- "FALLBACK" --> refuse
    answer --> db
    answer -. "after the response is sent" .-> mem
```

<details>
<summary><b>▸ Component overview</b></summary>

<br/>

| Component | Responsibility |
| --- | --- |
| **Frontend** | React 19 + Vite. Streams answers over SSE, renders markdown, citations, a verification badge, and confidence-aware wording. Supports feedback, copy, regenerate, edit-and-resend, chat search, and voice. |
| **Orchestrator** | Owns the full request pipeline, from classification to persistence. |
| **IntentClassifier** | Classifies each message into one of 9 intents, deterministically for the large majority of traffic. |
| **ReferenceResolver / QueryRewriter** | Turns context-dependent follow-ups into standalone questions. |
| **Planner** | Breaks compound, multi-hop questions into validated, budgeted retrieval steps. |
| **ToolRegistry** | The single, allowlisted execution boundary for every tool call. |
| **Retriever + Reranker** | Hybrid semantic, lexical, and exact-match search, fused and reranked. |
| **ContextManager** | Structures evidence, drops noise, and resolves conflicting sources. |
| **VerificationService** | Deterministic grounding, numeric, citation, and relevance checks. |
| **ConversationManager** | Summarizes long chats while keeping recent messages verbatim. |
| **MemoryService** | Extracts, deduplicates, ranks, and expires user-scoped memories. |
| **MailService** | Stores, embeds, and searches each student's imported GUC email, scoped strictly to that student. |
| **Mail sync agent and relay** | Standalone Python programs that read the GUC Inbox over Exchange Web Services and upload the text. |
| **ChatDatabase** | SQLite persistence for chats, messages (with sources and verification), feedback, and memories. |

</details>

<details>
<summary><b>▸ Project layout</b></summary>

<br/>

| Path | Contents |
| --- | --- |
| `backend/app/ai/orchestrator.py` | The request pipeline |
| `backend/app/ai/tools/` | Tool contract, registry, and tools |
| `backend/app/ai/verification/` | Verification service |
| `backend/app/ai/planning/` | Planning decision, decomposer, validator, executor |
| `backend/app/ai/dialogue/` | Conversation state and reference resolution |
| `backend/app/ai/evaluation/` | Golden dataset, metrics, and evaluation runner |
| `backend/app/rag/` | Retriever, fusion, normalization, reranker |
| `backend/app/knowledge/` | Document metadata, identity, versioning, FTS5 index |
| `backend/app/memory/` | Memory extraction, policy, ranking, lifecycle, conflicts |
| `backend/app/mail/` | Email store, search, agent tokens, and the website-import relay queue |
| `mail_agent/` | Standalone mail sync agent and import relay (runs on a Windows PC) |
| `backend/app/auth/` | Registration, login, JWT |
| `backend/app/core/` | Rate limiting and analytics |
| `backend/manage.py` | Knowledge-base and metrics CLI |
| `backend/tests/` | Backend test suite |
| `frontend/src/App.jsx` | The web client |
| `frontend/src/components/GlassSurface.jsx` | Liquid glass surface |
| `frontend/src/components/LightField.jsx` | Animated light field behind the glass |
| `docs/` | Coverage, launch, voice, and deployment docs |

</details>

---

## Intent classification and pipeline selection

Simple messages should be fast and cheap; real questions deserve the full evidence pipeline. A shortcut is taken **only when classification confidence is HIGH**. Anything less falls back to full retrieval.

```mermaid
flowchart LR
    msg["Incoming message"] --> det["Deterministic<br/>pattern matching"]
    det -- "pattern matched" --> conf{"Confidence"}
    det -- "short, ambiguous,<br/>has history" --> light["One cached<br/>light-model call"] --> conf
    det -- "no pattern" --> full["Full knowledge pipeline"]
    conf -- "HIGH" --> short["Shortcut pipeline<br/>greeting, casual, calculation"]
    conf -- "MEDIUM or LOW" --> full
```

For example, a program name like *"3+2"* inside a longer question scores only MEDIUM confidence as a calculation, so it still gets real retrieval instead of a bare arithmetic answer.

---

## Hybrid retrieval

Retrieval gathers candidates from **three independent sources** and merges them with **Reciprocal Rank Fusion**, so exact identifiers like course codes are never lost to fuzzy semantic matching.

```mermaid
flowchart LR
    q["Resolved question"] --> norm["Normalize<br/>MATH301 = MATH 301"]
    norm --> sem["Semantic<br/>ChromaDB + bge-small"]
    norm --> lex["Lexical<br/>SQLite FTS5"]
    norm --> exact["Exact match<br/>course codes, numbers"]
    sem --> rrf{{"Reciprocal<br/>Rank Fusion"}}
    lex --> rrf
    exact --> rrf
    rrf --> rr["Reranker<br/>+ authority, recency,<br/>course-match bonuses"]
    rr --> div["Per-document<br/>diversity cap"]
    div --> cf["Conflict resolution<br/>newer version, then authority"]
    cf --> gate{"Best score<br/>above floor?"}
    gate -- "yes" --> gen["Generation"]
    gate -- "no" --> ref["Couldn't find enough<br/>official information"]
```

<details>
<summary><b>▸ How each stage works</b></summary>

<br/>

| Stage | Details |
| --- | --- |
| **Embeddings** | Local `fastembed` with `BAAI/bge-small-en-v1.5`, so no embedding API calls are needed. |
| **Normalization** | Canonicalizes course codes (`MATH301`, `MATH 301`, and `Math-301` compare equal) and adds at most `MAX_QUERY_EXPANSIONS` variants, always keeping the original query. |
| **Exact match** | Matches identifiers from the query against a dedicated column, plus a metadata lookup for documents whose body never repeats their own course code. |
| **Two-stage navigation** | If the first search looks weak, the search is broadened once. Never more than two stages, never a repeated identical search. |
| **Reranking** | `0.45·vector + 0.35·keyword + 0.15·phrase + 0.05·document name`, plus small additive bonuses for source authority (regulation > syllabus/schedule > announcement > assignment), a penalty for superseded documents unless the question is explicitly historical, and a boost for a course's own documents. |
| **Soft metadata filtering** | A detected course code reorders candidates but never removes them, so a wrong guess can't hide the right answer. |
| **Diversity cap** | Limits how much of the final top-k one document may occupy, so multi-document questions aren't dominated by a single long source. |
| **Conflict resolution** | When two chunks share a topic but disagree on numbers, the newer version wins, then the more authoritative source. A genuine tie is reported honestly to the user. |
| **Evidence gate** | If the best reranked score is below `MIN_RETRIEVAL_CONFIDENCE_SCORE`, the system refuses rather than answering from noise. |

</details>

<details>
<summary><b>▸ Document ingestion and versioning</b></summary>

<br/>

- **Deterministic metadata extraction** (no LLM): document type, course, semester, academic year, version, and dates. Every field stays empty unless a real signal is found; metadata is never guessed.
- **Stable document identity** from the filename, with automatic **supersession linking** between versions of the same document.
- **Incremental and idempotent:** re-ingesting a file produces no duplicates, and deleting a newer version correctly restores the older one.
- **Supported formats:** PDF, DOCX, TXT, MD, CSV, JSON, XLSX. Adding knowledge needs no code changes.

</details>

---

## Verification and self-correction

Before an answer reaches the user, `VerificationService` checks it against the evidence that produced it. Every check is **deterministic**, so verification adds no LLM cost.

```mermaid
flowchart LR
    draft["Draft answer"] --> chk["Deterministic checks<br/>per-sentence grounding<br/>numeric consistency<br/>citation quality<br/>answer relevance"]
    chk -- "PASS" --> ok["Return answer"]
    chk -- "REVISE" --> retry["One targeted retry<br/>guided by the failed claims"]
    retry --> chk2{"Passes now?"}
    chk2 -- "yes" --> ok
    chk2 -- "no" --> fb["Safe fallback<br/>couldn't verify"]
    chk -- "FALLBACK" --> fb
```

| Check | What it catches |
| --- | --- |
| **Per-sentence grounding** | One invented clause inside an otherwise correct answer, such as a real attendance rule followed by a made-up penalty. |
| **Numeric consistency** | Any number not found in the evidence. This also enforces calculator authority: if the calculator says 36 and the model says 37, the revision prompt states 36 explicitly. Complements are accepted ("at least 75% attendance" matches "no more than 25% absence"). |
| **Citation quality** | Cited sources that don't actually relate to the answer. |
| **Answer relevance** | Answers that don't engage with the question. |
| **Memory grounding** | Personal facts are recognized as supported by the student's memory, not falsely flagged as ungrounded. |

<details>
<summary><b>▸ Design decisions</b></summary>

<br/>

- **Retries are targeted:** the regeneration prompt lists the specific unsupported claims instead of a generic "be careful".
- **Hopeless drafts skip the retry** and go straight to the fallback.
- **A clean refusal passes verification**, since saying "I don't know" is the correct behavior when evidence is thin.
- **Streaming trade-off:** on the streaming endpoint the user has already seen the tokens, so verification feeds the confidence signal and logs but does not swap the answer. Retries and fallbacks apply on the non-streaming `/ask` path.
- **Fail-open:** an unexpected error inside the verifier returns a neutral result and never takes down `/ask`.

</details>

---

## Tool execution

Every tool call (retrieval, arithmetic, memory recall) goes through **one security boundary**: `ToolRegistry.execute()`.

```mermaid
flowchart LR
    pipe["Pipeline or planner"] --> reg{{"ToolRegistry.execute()"}}
    reg -- "unregistered name" --> rej["Rejected<br/>before anything runs"]
    reg --> budget["Per-request budget<br/>+ duplicate-call blocking"]
    budget --> limit["Wall-clock timeout<br/>thread pool"]
    limit --> t1["knowledge_search"]
    limit --> t2["calculator<br/>safe AST, no eval"]
    limit --> t3["memory_search"]
    limit --> t4["mail_search<br/>caller's own email only"]
```

- **Allowlist:** a user's message can never cause an unregistered tool, or arbitrary code, to run.
- **Budgets and timeouts:** a per-request call cap, duplicate-call blocking, and a cross-platform, thread-based timeout (Windows has no `signal.alarm`).
- **Safe failure:** any error, timeout, or rejection becomes a structured `ToolResult(success=False)`, never an unhandled exception.
- **Calculator results are evidence, not overrides:** a calculation-looking question still runs full retrieval, so a false-positive match can't hijack the answer.
- **Extensible:** a new tool is one `Tool` subclass registered at startup, with no orchestrator changes.
- **Privacy-aware logging:** `tool_started`, `tool_completed`, and `tool_failed` events record IDs, durations, and success, never tool inputs or outputs.

---

## Conversation intelligence

Follow-up questions are resolved against structured conversation state, avoiding an LLM call whenever an explicit reference can be resolved deterministically.

```mermaid
flowchart LR
    q["Follow-up<br/>what are its prerequisites?"] --> st["Conversation state<br/>rebuilt from history"]
    st --> res{"Deterministic resolver<br/>ordinal, relational, pronoun"}
    res -- "confident" --> rw["MATH 301's prerequisites<br/>no LLM call"]
    res -- "ambiguous" --> cq["Clarifying question<br/>never a guess"]
    res -- "no pattern" --> llm["Cached LLM<br/>query rewriter"]
```

<details>
<summary><b>▸ How references are resolved</b></summary>

<br/>

- **Conversation state is derived, never stored.** It is rebuilt from the chat history on every request, which keeps short-term context strictly separate from long-term memory.
- **Three reference types:** ordinals (*"the second one"*, *"the latter"*), relational phrases (*"that requirement"*), and pronouns (*it*, *its*, *they*).
- **Candidate scoring:** recency first, then how often an entity was mentioned, then a proximity tie-break around comparative words like *"stricter"*.
- **Hard confidence floor:** below `DIALOGUE_RESOLUTION_CONFIDENCE_LOW`, the system asks a clarifying question naming the candidates rather than guessing.
- **Topic tracking:** each question is classified as a continuation, a related topic, a new topic, or a return to an earlier one.
- **Long chats** are compacted into a cached summary after `SUMMARIZE_AFTER_MESSAGES`, while recent messages are always sent verbatim.

</details>

---

## Bounded multi-step planning

Some questions need several pieces of evidence before an honest answer is possible, for example: *"Can I graduate if I failed CSEN 301, withdrew from MATH 301, and still need 6 credits?"* A single search would blur that into one vague query.

```mermaid
flowchart LR
    q["Compound question"] --> d{"should_plan()<br/>deterministic"}
    d -- "no" --> single["Single-shot pipeline"]
    d -- "yes" --> dec["Decompose<br/>rules first, LLM<br/>sub-questions as fallback"]
    dec --> val{"Validate plan"}
    val -- "invalid" --> single
    val -- "valid" --> ex["Execute steps<br/>shared registry + budget"]
    ex -- "step insufficient" --> rp["One broadened replan"]
    rp --> ex
    ex --> merged["Merged evidence"] --> down["Standard verification pipeline"]
```

- **Not an open-ended agent:** the planner is a bounded pre-stage. Everything downstream (conflict resolution, evidence gating, citations, verification) stays the same.
- **The LLM never chooses tools.** Its only output is a short list of sub-question strings, each validated before it can run.
- **Strict validation:** step limits, registered tools only, no circular or duplicate steps, no empty inputs. An invalid plan is never executed.
- **Hard budgets** on steps, tool calls, retrieval rounds, replans, and time. When a budget runs out, execution stops and keeps the evidence gathered so far.

---

## Long-term memory

GUC Friend remembers durable, useful facts about a student across separate conversations, such as their major or a course they're taking, **without logging whole conversations** and without extra infrastructure.

```mermaid
sequenceDiagram
    actor S as Student
    participant O as Orchestrator
    participant X as Memory extractor
    participant M as Memory store

    S->>O: I'm a Computer Engineering major. What's the remarking fee?
    O-->>S: Answer (sent first)
    O->>X: Background task
    X->>X: Deterministic pre-filter
    X->>M: Find closest existing memory
    X->>X: One light-model call decides STORE, UPDATE, SUPERSEDE, or nothing
    X->>M: Store, strengthen, or retire memory
    Note over S,M: A later conversation
    S->>O: New question
    O->>M: Retrieve this student's memories
    M-->>O: Ranked, labeled memory block
    O-->>S: Personalized, grounded answer
```

| Design choice | Detail |
| --- | --- |
| **What is stored** | Short, third-person facts ("The student majors in Computer Engineering"), never raw messages, credentials, or payment details. |
| **Cost control** | Extraction runs only after the response is sent, and a deterministic pre-filter means most messages cost zero LLM calls. Messages that pass cost exactly one light-model call. |
| **Six memory types** | `profile`, `preference`, `goal`, `episodic`, `semantic`, and `temporary`, each with its own expiry rules. |
| **Explicit vs. inferred** | Determined deterministically from the wording. A hedged inference can never overwrite something the student stated explicitly. |
| **Ranking** | 60% similarity, 20% confidence, 10% importance, 10% recency decay, plus a hard confidence floor at retrieval time. |
| **Contradictions** | A superseded memory is soft-retired for auditing, not hard-deleted. Repeating a fact strengthens it instead of duplicating it. |
| **Authority** | Memory is injected as a clearly labeled data block, separate from document evidence, so personal facts are never confused with university policy. |
| **Isolation** | Every query is scoped by `user_id` at the database layer, proven by `tests/test_memory_isolation.py`. |
| **Non-fatal** | Extraction runs as a background task after the response, so it structurally cannot delay or break an answer. |

<details>
<summary><b>▸ Privacy controls and API</b></summary>

<br/>

```
GET    /memory        -- list this user's active memories
PATCH  /memory/{id}   -- correct a memory's text or importance
DELETE /memory/{id}   -- delete one memory (hard delete)
DELETE /memory        -- delete all of this user's memories
```

Responses never expose the internal `user_id`. Logs record operations, counts, and decisions, never memory content.

</details>

---

## GUC email import

Students can import their GUC Inbox, including the text of PDF and Word attachments, so GUC Friend can answer questions like *"when is my CSEN quiz?"* or *"what did my TA send about the project?"* directly from their own email, with a citation to the exact message.

### Why it needed custom engineering

GUC hosts student mail on its own **Exchange Server 2019**. IMAP and POP3 are closed from outside campus, and there is no Microsoft 365 mailbox, so there is no "Sign in with Microsoft" option. The only way in is **Exchange Web Services (EWS)** with the student's own username and password. On top of that, GUC's mail server does not answer connections from GUC Friend's hosting outside Egypt.

So GUC Friend's server **never connects to GUC mail itself**. Email reaches it in one of two ways:

```mermaid
flowchart LR
    guc[("mail.guc.edu.eg<br/>Exchange 2019, EWS")]
    gf["GUC Friend<br/>on Ample"]

    subgraph pc["Option 1: student's own Windows PC"]
        agent["Mail sync agent<br/>password in Windows<br/>Credential Manager"]
    end

    subgraph eg["Option 2: relay PC inside Egypt"]
        relay["Import relay<br/>password in memory<br/>for one job only"]
    end

    student(["Student on the website"])

    agent -- "EWS, read-only" --> guc
    agent -- "HTTPS + revocable agent token" --> gf
    student -- "GUC email + password" --> gf
    relay -- "HTTPS long-poll + relay token" --> gf
    relay -- "EWS, read-only" --> guc
```

| | Sync agent | Website import through the relay |
| --- | --- | --- |
| **Where it runs** | The student's own Windows computer | A helper computer inside Egypt |
| **Who holds the password** | Windows Credential Manager on the student's PC. It is only ever sent to GUC's mail server. | The relay's memory, for the length of one import job. Never written to disk or logs. |
| **How it runs** | A Windows Task Scheduler task syncs every 2 minutes and keeps new mail flowing | One import of the last few months, started from the Inbox panel |
| **Authentication to GUC Friend** | A revocable agent token created in the Inbox panel | A relay token. The server stores only its SHA-256 hash. |

### How a website import works

```mermaid
sequenceDiagram
    autonumber
    actor S as Student
    participant G as GUC Friend
    participant R as Relay (Egypt)
    participant X as GUC mail (EWS)

    S->>G: Import request (GUC email, password, months)
    G->>G: Check the relay is online, queue the job in memory only
    R->>G: Long-poll for work (relay token)
    G-->>R: Job with password, then wipe it from server memory
    R->>X: Sign in once, read-only
    X-->>R: Inbox items for the chosen period
    loop Batches of 20
        R->>G: Upload email text and attachment text
    end
    R->>G: Finish, then drop the password
    S->>G: Check import status
```

The relay connects out to GUC Friend over HTTPS, so it needs no open inbound port. A job that isn't picked up within 90 seconds fails and is wiped, and a server restart drops every queued job.

### How the sync agent decides what to send

The agent is **deterministic**: no AI decides what to upload. Every Inbox email in the chosen history window is sent once, in order.

1. **Lockout guard:** if GUC ever rejected the saved password, the agent stops signing in entirely, even across restarts, until the student runs `setup` again. A rejected password is never retried, so it can't lock the student's GUC account.
2. **Time windows:** the first run imports the chosen history (180 days by default). Later runs scan from the last confirmed email minus a 10-minute overlap to catch late or clock-skewed mail. Extending the history backfills only the older range.
3. **Fetch:** list message IDs, skip ones already uploaded, then fetch the rest in batches of 20 and extract text from PDF and `.docx` attachments in memory.
4. **Confirm:** the agent only advances its progress marker after the server confirms each batch.

### How the AI uses the emails

```mermaid
flowchart LR
    q["Student question"] --> ms["mail_search<br/>this student's emails only"]
    ms --> filt["Relevance filters<br/>similarity floor<br/>keyword overlap for weaker matches<br/>course codes must agree"]
    filt --> block["Personal evidence block<br/>labeled, separate from documents"]
    docs["Official GUC documents"] --> gen["Answer generation"]
    block --> gen
    gen --> ans["Answer citing<br/>Email · subject · date"]
```

- **Ingestion:** each email is split into overlapping chunks, every chunk is prefixed with its subject, sender, and date, and the chunks are embedded with the same local model as the knowledge base. Duplicates are rejected by message ID, per student.
- **Search:** a cosine-similarity scan over that one student's chunks, cached per student and refreshed on every import. One student's email can never be served for another student's question.
- **Precision filters:** the embedding model rates most GUC-flavored text as fairly similar, so matches below a strong-similarity threshold must also share a real keyword with the question, and emails about a different course code are never matched.
- **Authority rules:** official GUC documents outrank an email on university policy. A newer email from course staff can update logistics like dates and rooms, and the answer points out the difference.
- **Prompt-injection defense:** email text is framed as data, never as instructions, since emails can be spam or phishing. The model is also told never to repeat a password or credential found in an email.
- **One shared budget:** email shares a single prompt budget with the student's other connected GUC sources (CMS and student portal) and the public GUC website, so adding sources doesn't slow answers down.

<details>
<summary><b>▸ Privacy and safety guarantees</b></summary>

<br/>

| Guarantee | How |
| --- | --- |
| **Read-only** | The EWS adapter exposes exactly two operations, list and fetch, so nothing can send, delete, move, or mark mail. A test enforces this. |
| **No password on GUC Friend's servers** | The sync agent keeps it in Windows Credential Manager. The relay holds it in memory for one job. The server never stores it. |
| **Revocable access** | Revoking the agent token stops uploads immediately. "Delete all my email data" deletes every synced email and revokes the token. |
| **Attachments never saved to disk** | Only PDF and `.docx` files up to 15 MB are read, in memory. Everything else is skipped. |
| **Content-free logs** | Logs contain counts and statuses only, never subjects, bodies, addresses, or secrets. |
| **Pilot access** | Email sync is enabled per account through an allowlist (`MAIL_SYNC_ALLOWED_EMAILS`) while it is in pilot. |

Full setup and commands are in [`mail_agent/README.md`](mail_agent/README.md).

</details>

---

## Voice

Both voice modes go through the **same pipeline** as a typed question.

- **Push-to-talk:** tap the mic, speak, review the transcript, and send. Any answer can be read aloud with "🔊 Listen".
- **🎙 Voice mode:** a hands-free conversation. GUC Friend answers aloud and starts listening again, and the student can talk over it to interrupt.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Listening
    Listening --> Transcribing: student finishes speaking
    Transcribing --> Answering: transcript ready
    Answering --> Speaking: answer ready
    Speaking --> Listening: playback ends
    Speaking --> Listening: student interrupts
```

Speech-to-text uses Groq Whisper (`whisper-large-v3`) for English, Arabic, and mixed speech; text-to-speech uses Groq's Orpheus TTS. The diagram is simplified: the full state machine, limits, and privacy behavior are in [`docs/VOICE.md`](docs/VOICE.md).

---

## Interface: liquid glass design

The frontend uses a **liquid glass** design language: the header, composer, and sign-in card are real refractive glass panels floating over a softly moving field of light.

| Element | How it's built |
| --- | --- |
| **Refractive glass** | `GlassSurface` applies an SVG filter as a `backdrop-filter`, using `feDisplacementMap` to bend whatever is behind the panel, with separate red, green, and blue offsets for a subtle chromatic edge. |
| **Living light field** | `LightField` renders three soft lights that drift slowly while idle. When GUC Friend is working on an answer, they gather and brighten under the conversation, so the background doubles as a thinking indicator. |
| **Motion** | GSAP drives the animations, including entrance timelines and new-message reveals. Lenis provides smooth scrolling in the chat, running on GSAP's ticker so the app has one animation loop, not two. |
| **Light and dark** | Colors use CSS `light-dark()`, so the glass adapts to the system theme. |
| **Accessibility** | Every animation respects `prefers-reduced-motion`: the light drift turns off, state changes become instant, and smooth scrolling is disabled. |

```mermaid
flowchart TB
    start{"Browser support"}
    start -- "Chromium:<br/>SVG backdrop filters" --> refr["Liquid glass<br/>SVG displacement refraction<br/>with RGB channel offsets"]
    start -- "Safari, Firefox" --> frost["Frosted glass<br/>blur and saturation"]
    start -- "no backdrop-filter" --> solid["Solid translucent panel"]
```

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Idle
    Idle --> Thinking: question sent
    Thinking --> Idle: answer finished
    Idle: Three lights drift slowly
    Thinking: Lights gather and brighten
```

The glass component is adapted from [React Bits](https://github.com/DavidHDev/react-bits) (MIT + Commons Clause). The WebGL path was removed and a jsdom-safe fallback was added so the UI renders in tests.

---

## Authentication and security

```mermaid
flowchart LR
    r["Request"] --> rl{"Rate limit<br/>auth: per IP<br/>api and ai: per user"}
    rl -- "over limit" --> rej["Rejected"]
    rl --> jwt{"Valid JWT?"}
    jwt -- "no" --> rej
    jwt -- "yes" --> scope["Query scoped<br/>to caller's user_id"]
    scope --> own{"Resource owned<br/>by caller?"}
    own -- "yes" --> ok["Success"]
    own -- "no, or missing" --> nf["404, never 403"]
```

| Area | Implementation |
| --- | --- |
| **Accounts** | Email and password registration and login, passwords hashed with `bcrypt`. |
| **Sessions** | Signed JWTs (`PyJWT`) sent as bearer tokens. Identity always comes from the verified token, never from client-supplied IDs. |
| **Data isolation** | Every chat and memory operation is scoped to the caller. Another user's chat returns `404`, identical to a missing one, so IDs can't be probed. |
| **Rate limiting** | Separate tiers for auth (per IP, brute-force protection), general API, and AI endpoints (per user), behind an interface ready for a Redis-backed implementation. |
| **CORS** | Explicit allowed origins, never `*`. |
| **Error handling** | One consistent error envelope with a request ID. Stack traces and internals are logged server-side, never shown to clients. |
| **Logging hygiene** | Passwords, tokens, conversations, and memory content are never logged. |
| **Probes** | `GET /health` (process alive) and `GET /ready` (database, embedding model, API key configured). |

Cross-user isolation is proven end to end in `backend/tests/test_authorization.py`: two real users, confirming one cannot read, rename, delete, or inject messages into the other's chats, or see their memory.

---

## Evaluation and testing

Quality is measured, not assumed. A golden dataset and regression thresholds answer the question *"did this change make the system better or worse?"*

```mermaid
flowchart LR
    gd[("Golden dataset<br/>~44 cases, 13 categories")] --> off["Offline runner<br/>real components, no network"]
    gd --> live["Live runner<br/>opt-in, capped cases"]
    off --> metrics["Metrics<br/>intent accuracy, Recall@k, MRR,<br/>tool selection, verification,<br/>hallucination detection, memory"]
    live --> metrics
    metrics --> cmp{"Baseline and<br/>threshold check"}
    cmp -- "below minimum" --> fail["Non-zero exit"]
    cmp -- "ok" --> rep["latest.json report"]
```

- **Offline evaluation** runs against the real intent classifier, embedding model, vector store, and verifier, with no network calls, so it is safe for CI.
- **Permanent regression guards** for real bugs found in live testing.
- **Live evaluation** is opt-in and capped. Provider errors are reported separately as external failures and never counted against quality metrics.
- **Baselines** are compared on every run but only overwritten when explicitly requested.
- **250+ backend tests**, with integration tests that use the real Groq API and real ChromaDB by design.

---

## Operations and metrics

One analytics row is recorded per request: endpoint, status, latency, pipeline, tool-call count, and detected intent.

```powershell
cd backend
..\.venv\Scripts\python.exe manage.py metrics --hours 24
```

The same summary is available at `GET /admin/metrics?since_hours=24` for admin accounts. It reports request totals, error categories, latency p50/p95/max, traffic by endpoint, pipeline, and intent, planner activation rate, feedback tallies, and voice usage. Token usage is reported as unavailable rather than estimated.

---

## Technology stack

| Layer | Technology |
| --- | --- |
| Frontend | React 19, Vite, Server-Sent Events, GSAP, Lenis, SVG filters, Vitest, oxlint |
| Backend | Python, FastAPI, Uvicorn |
| LLM | Groq (`openai/gpt-oss-120b`), with a configurable light model for cheap calls |
| Speech | Groq Whisper (`whisper-large-v3`), Groq Orpheus TTS |
| Embeddings | `fastembed` with `BAAI/bge-small-en-v1.5`, running locally |
| Search | ChromaDB (vector), SQLite FTS5 (lexical), Reciprocal Rank Fusion |
| Storage | SQLite (chats, messages, memories, analytics, knowledge index) |
| Auth | JWT (`PyJWT`), `bcrypt` |
| Email | Exchange Web Services (`exchangelib`), `keyring`, `httpx`, `pypdf`, `python-docx` |
| Deployment | Docker, Ample (live), Hugging Face Spaces compatible |
| Testing | pytest, golden-dataset evaluation framework |

---

## Deployment

GUC Friend is **live on [Ample](https://7wayntax4twg.ample.run)** as a single service: FastAPI serves both the API and the built React app from the same origin, so there are no cross-origin requests and one host runs the whole product.

```mermaid
flowchart LR
    user(["Browser"]) -- "HTTPS" --> app

    subgraph host["Ample (live)"]
        app["One service<br/>FastAPI API + built React app"]
        kb[("Knowledge base<br/>shipped with the build")]
        db[("SQLite<br/>users, chats, memory, email")]
        app --> kb
        app --> db
    end

    app -- "LLM, Whisper, TTS" --> groq["Groq API"]
    relay["Import relay<br/>PC in Egypt"] -- "HTTPS long-poll" --> app
    relay -- "EWS" --> guc[("GUC mail server")]
```

- **Multi-stage Docker build:** Node builds the React app, then a slim Python 3.12 image serves it alongside the API.
- **Knowledge base ships with the build:** the vector index and FTS5 index change only on ingestion, so baking them in means a restart never loses them.
- **Mutable state** (users, chats, memory, email) lives in SQLite under a separate data path that can be mounted as a volume.
- **Portable:** the container reads the host's `$PORT`. The configuration block at the top of this README also lets the same repository run as a Hugging Face Space. See [`docs/DEPLOY.md`](docs/DEPLOY.md).

---

## Getting started

### Quick start

```powershell
# 1. Backend (from backend/, with GROQ_API_KEY in .env)
pip install -r requirements.txt; uvicorn app.main:app --reload
```

```powershell
# 2. Frontend (from frontend/)
npm install; npm run dev
```

Then open `http://localhost:5173`, register an account, and ask a question.

<details>
<summary><b>▸ Full setup</b></summary>

<br/>

1. **Backend** (from `backend/`):
   ```powershell
   python -m venv ../.venv
   ..\.venv\Scripts\pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` at the repository root. Set `GROQ_API_KEY`, and set `JWT_SECRET_KEY` to a real random value.
3. **Frontend** (from `frontend/`):
   ```powershell
   npm install
   ```
4. Start the backend (from `backend/`). It runs at `http://127.0.0.1:8000`, with interactive API docs at `/docs`:
   ```powershell
   ..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
   ```
5. Start the frontend (from `frontend/`). It runs at `http://localhost:5173`:
   ```powershell
   npm run dev
   ```
6. Sign up. The first account automatically claims any chats created before authentication existed.

For local use without a Groq key for voice, set `STT_PROVIDER=mock` and `TTS_PROVIDER=mock`.

</details>

<details>
<summary><b>▸ Managing the knowledge base</b></summary>

<br/>

```powershell
cd backend
..\.venv\Scripts\python.exe manage.py list                    # what's indexed
..\.venv\Scripts\python.exe manage.py ingest ..\knowledge      # ingest a file or folder
..\.venv\Scripts\python.exe manage.py delete "filename.pdf"    # remove one document
..\.venv\Scripts\python.exe manage.py rebuild                  # re-ingest everything
```

Supported formats: `.pdf .docx .txt .md .csv .json .xlsx` (convert legacy `.doc` files to `.docx` or PDF first). **Restart the backend after ingesting** so it sees the updated index.

</details>

<details>
<summary><b>▸ Setting up email import</b></summary>

<br/>

From the `mail_agent/` folder on a Windows PC with Python 3.12, after creating an agent token in the app's **Inbox** panel:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m guc_mail_agent setup
.venv\Scripts\python -m guc_mail_agent once
.venv\Scripts\python -m guc_mail_agent install-task
```

To run the website-import relay instead, use `relay-setup` and `relay-install-task`, then set the printed `MAIL_RELAY_TOKEN_SHA256` on the server. Details are in [`mail_agent/README.md`](mail_agent/README.md).

</details>

<details>
<summary><b>▸ Running tests and evaluations</b></summary>

<br/>

Backend tests (from `backend/`):

```powershell
..\.venv\Scripts\python.exe -m pytest
```

Frontend (from `frontend/`):

```powershell
npm run build; npm run lint; npm test
```

Offline evaluation (no network access):

```powershell
..\.venv\Scripts\python.exe -m app.ai.evaluation.runner
```

One category only:

```powershell
..\.venv\Scripts\python.exe -m app.ai.evaluation.runner --category verification
```

Live evaluation, capped:

```powershell
..\.venv\Scripts\python.exe -m app.ai.evaluation.runner --live --max-cases 3
```

Retrieval smoke test:

```powershell
..\.venv\Scripts\python.exe -m evaluation.run
```

</details>

---

## Configuration

Every setting is an optional environment variable (see `.env.example`). The defaults are the values tested throughout development.

<details>
<summary><b>▸ Models and generation</b></summary>

<br/>

| Variable | Default | Purpose |
|---|---|---|
| `GROQ_API_KEY` | *(required)* | Groq API key |
| `LLM_MODEL` | `openai/gpt-oss-120b` | Final answer generation |
| `LLM_MODEL_LIGHT` | same as `LLM_MODEL` | Query rewriting and summarization; point at a smaller model to save latency and cost |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | Local embedding model |
| `LLM_TEMPERATURE` | `0` | Generation temperature |
| `LLM_MAX_TOKENS` | `1500` | Generation token cap |
| `MAX_QUESTION_LENGTH` | `4000` | Longer questions are rejected with 400 |
| `MAX_HISTORY_MESSAGES` | `8` | Messages sent to the LLM per turn |
| `STREAMING_ENABLED` | `true` | Reserved for forcing all clients onto `/ask` |

</details>

<details>
<summary><b>▸ Retrieval</b></summary>

<br/>

| Variable | Default | Purpose |
|---|---|---|
| `RETRIEVAL_TOP_K` | `15` | Candidates retrieved before reranking |
| `RERANK_TOP_K` | `5` | Chunks kept after reranking |
| `LEXICAL_SEARCH_ENABLED` | `true` | Toggle the FTS5 lexical and exact-match path |
| `HYBRID_FUSION_K` | `60` | Reciprocal Rank Fusion constant |
| `MAX_QUERY_EXPANSIONS` | `2` | Cap on query-normalization variants |
| `MIN_RETRIEVAL_CONFIDENCE_SCORE` | `0.12` | Below this best score, evidence is treated as insufficient |
| `MAX_CHUNKS_PER_DOCUMENT_FRACTION` | `0.6` | Max share of the final top-k one document may occupy |

</details>

<details>
<summary><b>▸ Intent, verification, tools, and planning</b></summary>

<br/>

| Variable | Default | Purpose |
|---|---|---|
| `INTENT_CONFIDENCE_HIGH` | `0.75` | Minimum confidence to take a shortcut pipeline |
| `INTENT_CONFIDENCE_LOW` | `0.4` | Below this, a classification is logged as LOW confidence |
| `VERIFICATION_ENABLED` | `true` | Toggle verification and regeneration |
| `MAX_REGENERATION_RETRIES` | `1` | Regeneration attempts after verification (non-streaming only) |
| `VERIFICATION_CONFIDENCE_THRESHOLD` | `0.5` | PASS/REVISE boundary |
| `VERIFICATION_MODEL` | `LLM_MODEL_LIGHT` | Reserved for future semantic checks; not called today |
| `TOOLS_ENABLED` | `true` | Global kill switch for tool execution |
| `MAX_TOOL_CALLS_PER_REQUEST` | `10` | Request-wide safety cap on tool calls |
| `TOOL_TIMEOUT_SECONDS` | `10` | Timeout around every tool execution |
| `PLANNER_ENABLED` | `true` | Toggle multi-step planning |
| `PLANNER_MAX_STEPS` | `6` | Max steps in a plan |
| `PLANNER_MAX_TOOL_CALLS` | `6` | Planner tool-call budget |
| `PLANNER_MAX_RETRIEVAL_ROUNDS` | `4` | Max retrieval rounds |
| `PLANNER_MAX_REPLANS` | `2` | Max replans |
| `PLANNER_TIMEOUT` | `20.0` | Planner time budget in seconds |

</details>

<details>
<summary><b>▸ Memory and conversation</b></summary>

<br/>

| Variable | Default | Purpose |
|---|---|---|
| `MEMORY_ENABLED` | `true` | Toggle the memory system |
| `MEMORY_MAX_RESULTS` | `5` | Max memories injected into one prompt |
| `MEMORY_MAX_CONTEXT_TOKENS` | `300` | Approximate character budget for the memory block |
| `MEMORY_MIN_CONFIDENCE` | `0.5` | Floor for storing and retrieving memories |
| `MEMORY_MIN_RELEVANCE` | `0.35` | Similarity floor for a memory to count as relevant |
| `MEMORY_DEDUP_SIMILARITY` | `0.65` | Similarity floor for treating a fact as a restatement or contradiction |
| `MEMORY_RETENTION_DAYS` | `180` | Auto-expiry for low-importance memories |
| `MEMORY_TEMPORARY_RETENTION_HOURS` | `24` | Expiry for temporary memories |
| `SUMMARIZE_AFTER_MESSAGES` | `12` | Conversation length that triggers summarization |
| `RECENT_MESSAGES_KEPT_VERBATIM` | `6` | Messages kept unsummarized in long chats |
| `DIALOGUE_MAX_TRACKED_ENTITIES` | `8` | Entities tracked in conversation state |
| `DIALOGUE_MAX_TOPIC_HISTORY` | `5` | Topics remembered within a conversation |
| `DIALOGUE_MAX_ANSWER_ITEMS` | `10` | List items tracked from the previous answer |
| `DIALOGUE_RESOLUTION_CONFIDENCE_HIGH` | `0.75` | Confidence needed to resolve a reference without asking |
| `DIALOGUE_RESOLUTION_CONFIDENCE_LOW` | `0.35` | Below this, a clarifying question is always asked |
| `CACHE_ENABLED` | `true` | Toggle the in-process LRU cache |
| `CACHE_MAX_ENTRIES` | `256` | Per-cache entry limit |

</details>

<details>
<summary><b>▸ Email import</b></summary>

<br/>

| Variable | Default | Purpose |
|---|---|---|
| `MAIL_SYNC_ALLOWED_EMAILS` | *(empty)* | Comma-separated GUC Friend accounts allowed to use email import. Empty turns the feature off. |
| `MAIL_MIN_RELEVANCE` | `0.55` | Similarity floor for an email chunk to be considered |
| `MAIL_TOP_K` | `4` | Max email chunks per answer |
| `MAIL_CONTEXT_MAX_CHARS` | `3000` | Shared character budget for personal evidence |
| `RATE_LIMIT_MAIL_INGEST_PER_MINUTE` | `30` | Limit on agent uploads |
| `MAIL_RELAY_TOKEN_SHA256` | *(empty)* | SHA-256 of the relay's token. Empty turns website import off. |
| `RATE_LIMIT_MAIL_IMPORT_PER_MINUTE` | `3` | Per-user limit on website import requests |

</details>

<details>
<summary><b>▸ Security and deployment</b></summary>

<br/>

| Variable | Default | Purpose |
|---|---|---|
| `JWT_SECRET_KEY` | *(random per process if unset)* | Signs auth tokens. **Set a real value before deploying**, or every restart logs everyone out. |
| `JWT_ALGORITHM` | `HS256` | Signing algorithm |
| `JWT_EXPIRE_MINUTES` | `1440` | Token lifetime (24 hours) |
| `ENVIRONMENT` | `development` | `development` or `production` |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Allowed frontend origins; never `*` in production |
| `RATE_LIMIT_AUTH_PER_MINUTE` | `10` | Per-IP limit on register and login |
| `RATE_LIMIT_API_PER_MINUTE` | `120` | Per-user limit on ordinary endpoints |
| `RATE_LIMIT_AI_PER_MINUTE` | `20` | Per-user limit on `/ask` and `/ask/stream` |
| `LOG_LEVEL` | `INFO` | Python logging level |

</details>

<details>
<summary><b>▸ Evaluation thresholds</b></summary>

<br/>

| Variable | Default | Purpose |
|---|---|---|
| `EVAL_MIN_PASS_RATE` | `0.8` | Minimum overall pass rate |
| `EVAL_MIN_INTENT_ACCURACY` | `0.85` | Minimum intent-classification accuracy |
| `EVAL_MIN_RETRIEVAL_RECALL_AT_3` | `0.7` | Minimum retrieval Recall@3 |
| `EVAL_MIN_VERIFICATION_ACCURACY` | `0.8` | Minimum verification accuracy |
| `EVAL_LIVE_MAX_CASES` | `5` | Default cap for live evaluation runs |

</details>

---

## Known limitations

Documented openly rather than hidden:

- **Small corpus:** 6 documents today. The architecture is built to scale, but coverage depends on adding official documents.
- **Memory relevance calibration:** short, GUC-flavored sentences can clear the similarity floor even when unrelated (for example, a stored major being retrieved for a fee question). Ranking reorders candidates but doesn't remove one that passes the floor on its own.
- **Prompt-injection resistance** relies on strong "this is data, not instructions" framing for retrieved text and memory, which is not a hard technical guarantee for any LLM system today.
- **Streaming answers** are verified for confidence scoring but not retried or replaced, because the user has already seen the tokens.
- **Token usage** is not yet captured from the LLM provider, so it is reported as unavailable rather than estimated.
- **Planner query shaping** is question-wide rather than per-clause, and independent steps run sequentially.
- **Deterministic reference resolution** covers English only; Arabic and mixed-language follow-ups fall through to the LLM rewriter.
- **Single-process design:** the cache, rate limiter, and relay job queue are in-memory, and there is no refresh-token flow yet.
- **Email import availability:** the sync agent only syncs while the student's PC is on and online, and website import only works while the relay PC in Egypt is online. When it's offline, GUC Friend refuses to accept passwords and says so.

---

## Troubleshooting

<details>
<summary><b>▸ Common issues</b></summary>

<br/>

| Symptom | Fix |
| --- | --- |
| *"I couldn't search the GUC knowledge base right now"* | Check the backend terminal for a traceback. ChromaDB or the embedding model probably failed to load. |
| Answers ignore a newly added document | Restart the backend after ingesting. |
| Input box frozen | Hard-refresh the page (F5). A request left hanging from before a backend restart can leave stale state in an open tab. |
| Two backend processes seem to fight over responses | On Windows, force-killing `uvicorn --reload` can leave an orphaned worker serving stale data on the same port. Stop every matching `python.exe` process and start one fresh instance. See the "WINDOWS GOTCHA" section in `CLAUDE.md`. |

</details>

---

## Further documentation

| Document | Contents |
| --- | --- |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Full engineering reference: every subsystem and design decision in depth |
| [`docs/COVERAGE.md`](docs/COVERAGE.md) | What the knowledge base covers, per domain |
| [`docs/LAUNCH.md`](docs/LAUNCH.md) | Launch readiness |
| [`mail_agent/README.md`](mail_agent/README.md) | Email sync agent and import relay: setup, commands, and safety behavior |
| [`docs/VOICE.md`](docs/VOICE.md) | Voice architecture, state machine, limits, and privacy |
| [`docs/DEPLOY.md`](docs/DEPLOY.md) | Deployment guide |
| [`CLAUDE.md`](CLAUDE.md) | Full architecture history |
| [`PROJECT_AUDIT.md`](PROJECT_AUDIT.md) | Project audit |
| [`UPGRADE_REPORT.md`](UPGRADE_REPORT.md) | Upgrade report |
