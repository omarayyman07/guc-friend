# GUC Friend — Master Project Instructions

## 1. PROJECT OVERVIEW

GUC Friend is an AI-powered GUC student assistant.

The application allows students to ask questions about:

- GUC courses
- Course requirements
- Academic regulations
- University policies
- Academic documents
- University procedures
- Other information contained in the GUC knowledge base

The application uses retrieval-augmented generation (RAG) so answers should be grounded in the university documents rather than relying purely on the LLM's general knowledge.

The project is currently a working local application.

The goal now is NOT to rebuild it.

The goal is to progressively upgrade the existing working application into a polished, reliable, maintainable AI student assistant.

---

# 2. MOST IMPORTANT DEVELOPMENT RULE

## DO NOT REBUILD THE PROJECT

The existing repository is the source of truth.

Before modifying anything:

1. Inspect the actual repository.
2. Inspect the relevant existing files.
3. Understand how the current implementation works.
4. Make the smallest change necessary.
5. Test the change.
6. Only then move to the next improvement.

Do NOT create duplicate implementations.

Do NOT replace working architecture simply because another architecture is possible.

Do NOT create a second backend entrypoint.

Do NOT rewrite unrelated files.

Do NOT remove working functionality without a clear reason.

If this document conflicts with the actual repository code, inspect the repository and update this document instead of blindly trusting it.

---

# 3. CURRENT TECHNOLOGY STACK

## Frontend

- React
- Vite
- React 19
- JavaScript / JSX
- CSS

Primary frontend entrypoint:

frontend/src/App.jsx

Primary stylesheet:

frontend/src/App.css

Frontend development server:

npm run dev

Frontend URL:

http://localhost:5173

---

## Backend

- Python
- FastAPI
- Uvicorn

There must be exactly ONE FastAPI application entrypoint:

backend/app/main.py

Run the backend from the backend directory:

uvicorn app.main:app --reload

Backend URL:

http://127.0.0.1:8000

FastAPI documentation:

http://127.0.0.1:8000/docs

Do not create:

- backend/main.py
- backend/ask.py
- another FastAPI app
- another `app = FastAPI()` entrypoint

If duplicate FastAPI entrypoints are discovered, consolidate them into:

backend/app/main.py

---

# 4. CURRENT BACKEND ARCHITECTURE

The backend is responsible for:

1. HTTP API
2. Chat persistence
3. Conversation history
4. RAG retrieval
5. Query rewriting
6. Reranking
7. Context construction
8. LLM answer generation
9. Source attribution

Current important backend structure:

backend/
├── app/
│   ├── main.py
│   ├── config.py
│   ├── chat/
│   │   ├── service.py
│   │   └── database.py
│   ├── rag/
│   │   ├── retriever.py
│   │   ├── reranker.py
│   │   ├── query_rewriter.py
│   │   └── ...
│   ├── llm/
│   │   ├── provider.py
│   │   └── ...
│   └── ingestion/
│       ├── loader.py
│       └── ...
│
├── ingest_document.py
├── requirements.txt
└── ...

The actual repository must always be inspected before assuming exact filenames.

---

# 5. CURRENT CHAT SYSTEM

GUC Friend has persistent conversations.

Chat persistence is backed by SQLite.

Database:

guc_friend.db

The database contains:

## chats

- id
- title
- created_at
- updated_at

## messages

- id
- chat_id
- role
- content
- created_at

Foreign key:

messages.chat_id -> chats.id

Chat functionality currently includes:

- create chat
- list chats
- open chat
- rename chat
- delete chat
- save user messages
- save assistant messages
- persist conversations after refresh
- automatically title a new conversation

The database is the source of truth for conversation history.

---

# 6. CURRENT BACKEND API

The intended API is:

GET /

GET /health

POST /chats

GET /chats

GET /chats/{chat_id}

PATCH /chats/{chat_id}

DELETE /chats/{chat_id}

POST /ask

The frontend must use these endpoints consistently.

Do not silently convert the application into a stateless chat application.

---

# 7. /ASK CONTRACT

The current `/ask` request should support:

{
    "chat_id": "optional-existing-chat-id-or-null",
    "question": "student question",
    "history": [
        {
            "role": "user",
            "content": "..."
        },
        {
            "role": "assistant",
            "content": "..."
        }
    ]
}

The backend should return:

{
    "chat_id": "...",
    "answer": "...",
    "sources": [
        {
            "document": "...",
            "page": 1
        }
    ]
}

If `chat_id` is supplied:

- verify the chat exists
- use the existing chat
- load its database history

If no `chat_id` exists:

- create a new chat
- return the new chat ID

---

# 8. CONVERSATION HISTORY RULE

The SQLite database is the primary source of truth.

For every `/ask` request:

1. Resolve the chat.
2. Load the chat from SQLite.
3. Load existing messages.
4. Use database history when available.
5. The frontend `history` is only a fallback/bootstrap mechanism for a brand-new chat.
6. Save the new user message.
7. Generate the response.
8. Save the assistant response.

Do NOT modify the backend so that frontend history becomes more authoritative than the database.

The frontend should still send recent history where appropriate, but the database remains authoritative.

---

# 9. CURRENT RAG PIPELINE

The intended RAG pipeline is:

USER QUESTION
      ↓
CONVERSATION CONTEXT
      ↓
QUERY REWRITER
      ↓
LOCAL EMBEDDING
      ↓
CHROMADB
      ↓
TOP CANDIDATES
      ↓
RERANKER
      ↓
TOP RELEVANT CHUNKS
      ↓
CONTEXT
      ↓
LLM
      ↓
GROUNDED ANSWER
      ↓
SOURCES

---

# 10. EMBEDDINGS

The project currently uses:

fastembed

Embedding model:

BAAI/bge-small-en-v1.5

Embeddings are generated locally.

Do not replace the embedding model without benchmarking the existing retrieval quality first.

---

# 11. VECTOR DATABASE

The project uses:

ChromaDB

Persistent vector database:

chroma_db/

Collection:

guc_knowledge

Existing knowledge data should NOT be deleted casually.

The database may contain manually-added development/test entries.

Never reset or delete the vector database unless explicitly requested.

---

# 12. QUERY REWRITING

The project uses an LLM-based query rewriter.

Provider:

Groq

Purpose:

Convert conversational/follow-up questions into standalone retrieval queries.

Example:

User:
"What are the prerequisites?"

Previous conversation:
"Tell me about Math 301."

The retrieval system should understand that the user means:

"What are the prerequisites for Math 301?"

The query rewriter should:

- use recent conversation context
- resolve pronouns
- resolve references
- preserve important course names
- avoid adding unsupported assumptions
- fall back to the original question if rewriting fails

---

# 13. RETRIEVAL

Current Retriever:

Retriever(top_k=15)

Retrieval should:

1. Generate the appropriate search query.
2. Embed it.
3. Search ChromaDB.
4. Return candidate chunks.
5. Remove exact duplicate chunks where appropriate.

Retrieval should be optimized for university-document questions.

---

# 14. RERANKING

The current reranker is deterministic.

It is NOT an ML reranker.

Current scoring concept:

0.45 * vector_score
+
0.35 * keyword_score
+
0.15 * phrase_score
+
0.05 * document_score

Current target:

top 5 relevant chunks.

Do not replace this with an ML reranker automatically.

First benchmark retrieval quality.

Future improvements may include:

- better tokenization
- phrase matching
- course-code matching
- exact terminology matching
- section/title matching
- metadata-aware scoring
- duplicate reduction
- source diversity

---

# 15. LLM

Current LLM provider:

Groq

Current model:

openai/gpt-oss-120b

The LLM should receive:

- user question
- relevant context
- recent conversation history

The answer must prioritize retrieved university documents.

The LLM should NOT invent university policies.

If the documents do not contain enough information, the assistant should clearly say that it cannot verify the answer from the available GUC documents.

---

# 16. SOURCE ATTRIBUTION

Every grounded answer should expose its relevant sources.

Source format:

{
    "document": "...",
    "page": 1
}

The frontend should display sources cleanly.

Future source UI should make it obvious:

- which document was used
- which page was used
- when multiple documents were used

Avoid overwhelming the user with raw retrieval metadata.

---

# 17. FRONTEND CURRENT ARCHITECTURE

The frontend is currently centered around:

frontend/src/App.jsx

and:

frontend/src/App.css

Current frontend state includes concepts such as:

- chats
- activeChatId
- messages
- question
- loading
- backendOnline
- loadingChats

The frontend communicates with:

http://127.0.0.1:8000

Do not remove chat persistence functionality.

---

# 18. FRONTEND CURRENT BEHAVIOR

On startup:

1. Check backend health.
2. Load chats.
3. If chats exist, open the most recent chat.
4. If no chats exist, show the initial assistant greeting.

The user can:

- create a chat
- select a previous chat
- send a question
- see the answer
- see sources
- rename a chat
- delete a chat
- clear the current UI conversation

The frontend must remain usable during backend/network errors.

---

# 19. MAJOR UPGRADE ROADMAP

We are now upgrading GUC Friend in the following order.

DO NOT implement every phase at once.

Work phase-by-phase.

---

# PHASE 1 — STABILITY AND CORRECTNESS

Goal:

Make the current application extremely reliable before adding features.

Verify:

- backend starts correctly
- frontend starts correctly
- health endpoint works
- chat creation works
- chat listing works
- opening existing chats works
- refresh preserves chats
- refresh preserves messages
- new messages save correctly
- assistant responses save correctly
- chat titles update correctly
- rename works
- delete works
- new chat works
- source display works
- loading states work
- backend errors are handled
- malformed responses do not crash the UI

Test using:

- browser
- FastAPI `/docs`
- PowerShell
- backend terminal logs
- browser Network tab

Do not proceed until this phase is stable.

---

# PHASE 2 — PROFESSIONAL CHAT UX

Upgrade the existing interface.

The target experience should feel like a polished modern AI assistant.

Improve:

## Sidebar

Add/maintain:

- New Chat button
- chat list
- active chat state
- rename
- delete
- clear visual hierarchy
- truncation for long titles
- empty state
- loading state

Potential future improvements:

- search chats
- grouping by date
- "Today"
- "Yesterday"
- "Older"

Do not add unnecessary complexity until the core chat UX is stable.

---

# PHASE 3 — MESSAGE UX

Improve the chat messages.

Add where appropriate:

- clean assistant message rendering
- clean user message rendering
- readable line spacing
- Markdown rendering
- headings
- bullet points
- numbered lists
- bold text
- tables where useful
- code blocks if needed
- copy answer button
- source display
- retry/regenerate functionality
- useful loading animation

Do NOT blindly render arbitrary HTML.

Use safe rendering.

---

# PHASE 4 — INPUT UX

Improve the message composer.

Requirements:

- Enter sends
- Shift+Enter creates a newline
- textarea automatically grows
- textarea has a maximum height
- send button disabled when empty
- send button disabled while loading
- focus returns after answer
- input remains usable on mobile
- clear placeholder
- no accidental duplicate submissions

Prevent duplicate requests caused by double-clicking or repeated Enter presses.

---

# PHASE 5 — CHAT MANAGEMENT

Complete the chat management experience.

Support:

### Create

Create an empty chat.

### Open

Load its messages from SQLite.

### Rename

Allow inline renaming.

Requirements:

- Enter saves
- Escape cancels
- empty titles rejected
- title length constrained
- backend remains source of truth

### Delete

Delete a chat safely.

Prefer a confirmation for destructive deletion.

After deletion:

- select another available chat
- or show the empty state

### Clear

Clearly distinguish:

"Clear messages"

from:

"Delete chat"

Do not accidentally delete persistent database data when the user only wants to clear the visible conversation.

---

# PHASE 6 — RAG QUALITY UPGRADE

After the UI is stable, improve answer quality.

Create a test set of realistic GUC questions.

Test categories:

1. Course requirements
2. Prerequisites
3. Course content
4. Grading
5. Attendance
6. Academic regulations
7. Administrative procedures
8. Follow-up questions
9. Ambiguous questions
10. Questions with exact course codes
11. Questions requiring multiple documents
12. Questions where the answer is not present

For every test, evaluate:

- retrieval relevance
- reranking quality
- answer correctness
- source correctness
- hallucination
- follow-up understanding

Do not change retrieval algorithms based on one question.

Benchmark multiple questions first.

---

# PHASE 7 — SMART COURSE-AWARE RETRIEVAL

Improve retrieval to understand GUC-specific terminology.

Potential signals:

- course code
- course name
- department
- document title
- section heading
- page number
- exact phrase
- acronym
- semester/year where available

Example:

"Math 301"

should be treated as a meaningful course identifier.

The system should not confuse:

- Math 301
- Math 302
- Math 201

when the documents distinguish them.

---

# PHASE 8 — SOURCE EXPERIENCE

Upgrade source display.

Instead of displaying only:

Document.pdf · p. 14

consider a clean source component.

Possible UI:

Sources
────────────
📄 Course Handbook
Page 14

📄 Academic Regulations
Page 8

The exact design should match the application's visual language.

Future enhancement:

Allow clicking a source to open the corresponding document/page if the source files are available to the frontend.

Do not invent source links.

---

# PHASE 9 — KNOWLEDGE BASE MANAGEMENT

Improve document ingestion.

Supported formats currently include:

- PDF
- DOCX
- TXT
- MD
- CSV
- JSON
- XLSX

Legacy `.doc` is not supported unless converted first.

Improve:

- validation
- duplicate detection
- ingestion logging
- error reporting
- document metadata
- source metadata
- chunk quality
- ingestion status

Do not automatically merge:

data/raw/

and:

knowledge/

unless explicitly requested.

---

# PHASE 10 — DOCUMENT QUALITY

Improve chunking and metadata if testing shows retrieval problems.

Useful metadata may include:

- document
- page
- section
- heading
- course
- department
- source_type
- file_type
- chunk_id

Do not add metadata just because it is possible.

Every metadata field should have a retrieval or source-display purpose.

---

# PHASE 11 — ANSWER QUALITY

Improve the LLM prompt.

The assistant should:

- answer directly
- use retrieved context
- distinguish facts from uncertainty
- avoid unsupported university-specific claims
- mention when information cannot be verified
- handle follow-up questions naturally
- avoid unnecessary repetition
- avoid overly long responses
- use structured formatting when helpful

For university-specific questions:

Retrieved evidence should take priority over model memory.

If the evidence is insufficient:

Say so.

Do not hallucinate.

---

# PHASE 12 — ERROR HANDLING

Create clear error handling for:

- backend offline
- Chroma unavailable
- embedding failure
- query rewrite failure
- retrieval failure
- reranking failure
- LLM failure
- malformed API response
- missing chat
- deleted chat
- invalid request
- timeout
- rate limiting

The frontend should show user-friendly errors.

Do not expose Python stack traces to normal users.

Backend logs may contain technical details.

---

# PHASE 13 — PERFORMANCE

After correctness is established, optimize performance.

Measure:

- startup time
- first question latency
- retrieval latency
- reranking latency
- LLM latency
- chat loading latency

Do not prematurely optimize.

Potential improvements:

- reuse loaded embedding model
- avoid repeated initialization
- avoid unnecessary API requests
- avoid unnecessary React renders
- debounce chat search if implemented
- limit history sent to the LLM
- cache where appropriate

Never sacrifice correctness for minor performance gains without measurement.

---

# PHASE 14 — SECURITY

Before production deployment:

- move secrets into environment variables
- never commit API keys
- validate input
- validate chat IDs
- limit excessively large requests
- configure production CORS
- add rate limiting if necessary
- avoid exposing internal errors
- protect administrative functionality
- review database access
- review file upload security if uploads are introduced

Never hardcode API keys.

---

# PHASE 15 — TESTING

The project must eventually have automated tests.

Backend tests should cover:

- health endpoint
- chat creation
- chat listing
- chat retrieval
- chat rename
- chat deletion
- message persistence
- `/ask`
- missing chat
- empty question
- source formatting
- history behavior

RAG tests should cover:

- retrieval
- query rewriting
- reranking
- duplicate removal

Frontend testing should cover critical user flows:

1. Open application
2. Create chat
3. Ask question
4. Receive answer
5. Refresh
6. Reopen chat
7. Rename chat
8. Delete chat
9. Create another chat
10. Handle backend failure

---

# PHASE 16 — RESPONSIVE DESIGN

The application should work on:

- desktop
- laptop
- tablet
- mobile

Desktop should prioritize:

- sidebar
- readable chat width
- comfortable composer

Mobile should prioritize:

- usable chat list
- readable messages
- accessible composer
- no horizontal overflow
- large enough touch targets

Do not sacrifice desktop UX just to support mobile.

---

# PHASE 17 — VISUAL DESIGN

Target:

Clean
Modern
Academic
Professional
Minimal
Fast

Avoid:

- excessive gradients
- excessive animations
- unnecessary cards everywhere
- visual clutter
- giant buttons
- excessive colors
- gimmicky AI visuals

Use a consistent design system.

Maintain:

- spacing scale
- typography hierarchy
- border radius
- button styles
- colors
- hover states
- disabled states
- focus states

---

# PHASE 18 — ACCESSIBILITY

Add:

- semantic HTML
- keyboard navigation
- visible focus states
- accessible buttons
- aria labels where necessary
- sufficient contrast
- screen-reader-friendly controls

Do not rely only on color to communicate state.

---

# PHASE 19 — FUTURE FEATURES

Only after the core product is stable, consider:

## Course mode

Allow students to select:

- course
- department
- semester

Then bias retrieval toward relevant documents.

## Chat search

Search previous conversations.

## Favorites

Allow important chats to be pinned.

## Source viewer

Open the exact document/page used for an answer.

## Regenerate

Regenerate an answer using the same or updated context.

## Feedback

Allow:

- helpful
- not helpful

This can later be used to improve retrieval.

## Suggested questions

Generate contextually useful follow-up questions.

Do not implement these prematurely.

---

# 20. DATA AND FILE SAFETY

Never delete:

- guc_friend.db
- chroma_db
- source documents
- ingested knowledge

unless explicitly instructed.

Before destructive operations:

- explain what will be deleted
- ask for confirmation if appropriate
- prefer backups

---

# 21. WINDOWS DEVELOPMENT RULES

The project is developed on Windows.

The backend uses:

uvicorn app.main:app --reload

There is an important Windows `--reload` issue.

Uvicorn can spawn a worker process that survives if the reloader is force-killed.

Therefore:

Prefer:

Ctrl+C

to stop the server.

Do not casually use:

Stop-Process

or Task Manager to kill the reloader.

If the application appears to use stale code or stale Chroma data:

Check:

Get-Process python | Select-Object Id, StartTime

Check port 8000:

Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object OwningProcess

If necessary, identify and terminate all stale Python processes, confirm port 8000 is free, then start one clean server.

---

# 22. CHROMADB RESTART RULE

After ingesting new documents:

ALWAYS restart the backend.

The embedded ChromaDB PersistentClient may otherwise expose stale data to the running process.

Recommended procedure:

1. Stop backend with Ctrl+C.
2. Run ingestion.
3. Start backend again.
4. Test retrieval.

---

# 23. CONFIGURATION

Backend configuration is handled through:

backend/app/config.py

Do not remove its Windows UTF-8 stdout/stderr configuration.

LLM responses may contain:

- smart quotes
- em dashes
- narrow no-break spaces
- other Unicode

The Windows console must be able to print these safely.

---

# 24. ENVIRONMENT VARIABLES

Secrets must live in environment variables.

Never commit:

- Groq API keys
- API tokens
- credentials
- production secrets

If `.env` is used:

Ensure `.env` is ignored by Git.

Provide `.env.example` with placeholder names only.

Example:

GROQ_API_KEY=your_key_here

---

# 25. GIT / CHANGE MANAGEMENT

Before major changes:

Check:

git status

Do not overwrite unrelated user work.

Prefer small commits.

Recommended conceptual commits:

- fix chat persistence
- improve chat UX
- improve source rendering
- improve retrieval
- improve error handling
- add tests
- improve responsive layout

Do not create huge commits containing unrelated changes.

---

# 26. DEBUGGING PROTOCOL

When something breaks:

## Step 1

Inspect the relevant frontend code.

## Step 2

Inspect the relevant backend code.

## Step 3

Check browser console.

## Step 4

Check browser Network tab.

## Step 5

Check FastAPI terminal logs.

## Step 6

Reproduce the issue.

## Step 7

Identify the actual failure.

## Step 8

Make the smallest fix.

## Step 9

Restart if necessary.

## Step 10

Test the exact flow again.

Do not guess.

Do not randomly modify multiple files.

---

# 27. API DEBUGGING

Useful PowerShell tests:

Health:

Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/health" `
    -Method Get

List chats:

Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/chats" `
    -Method Get

Create chat:

$body = @{
    title = "Math 301"
} | ConvertTo-Json

Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/chats" `
    -Method Post `
    -ContentType "application/json" `
    -Body $body

Ask:

$body = @{
    chat_id = "CHAT-ID"
    question = "What are we taking in Math 301?"
    history = @()
} | ConvertTo-Json

Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/ask" `
    -Method Post `
    -ContentType "application/json" `
    -Body $body

Get chat:

Invoke-RestMethod `
    -Uri "http://127.0.0.1:8000/chats/CHAT-ID" `
    -Method Get

---

# 28. FRONTEND API RULE

The frontend must not invent API response structures.

If backend returns:

{
    "chats": [...]
}

the frontend must handle that.

If backend returns an array, handle it only if the API intentionally supports both.

Prefer one consistent backend contract.

Do not silently change backend and frontend contracts independently.

---

# 29. REACT RULES

Use functional React components.

Use hooks appropriately.

Avoid unnecessary global state.

Avoid unnecessary dependencies.

Keep state ownership clear.

Do not introduce Redux or another state-management library unless the application genuinely needs it.

Do not introduce a large component architecture just for the sake of abstraction.

However, if App.jsx becomes too large, it is acceptable to split logical UI components such as:

- Sidebar
- ChatList
- ChatMessage
- MessageComposer
- SourceList

Only do this when it genuinely improves maintainability.

---

# 30. CSS RULES

Keep styles maintainable.

Avoid:

- inline style everywhere
- duplicated CSS
- unnecessary animations
- arbitrary magic numbers

Use consistent spacing and sizing.

Preserve the existing visual identity unless a redesign is explicitly requested.

---

# 31. API / BACKEND RULES

Use Pydantic models for request/response validation.

Return appropriate HTTP status codes.

Use:

400

for invalid requests.

404

for missing resources.

500

only for unexpected server failures.

Do not leak internal exception details to users.

Log technical details on the server.

---

# 32. RAG GROUNDING RULE

This is one of the most important product rules.

For GUC-specific questions:

THE KNOWLEDGE BASE IS THE AUTHORITY.

The LLM's general knowledge must not override retrieved GUC documents.

If retrieved documents clearly answer the question:

Answer from them.

If documents conflict:

Clearly explain the conflict and identify the sources.

If documents do not contain enough information:

Say that the information could not be verified from the available GUC documents.

Never fabricate:

- course requirements
- grades
- policies
- attendance rules
- prerequisites
- university regulations

---

# 33. FOLLOW-UP QUESTIONS

The system should naturally support:

User:
"What is Math 301?"

User:
"What are the prerequisites?"

User:
"What about the grading?"

The assistant should understand that:

"the prerequisites"

and:

"the grading"

refer to Math 301.

Test follow-up conversations extensively.

---

# 34. COURSE CODE HANDLING

Course codes should be treated as high-value retrieval signals.

Examples:

Math 301
CSEN 401
BIOL 101

Do not normalize away meaningful course identifiers.

If a user provides an exact course code, retrieval should prioritize chunks containing that course code where appropriate.

---

# 35. SOURCE ACCURACY

Never show a source simply because it was retrieved.

Only display sources associated with the final context used to generate the answer.

Avoid duplicate source entries.

Use:

document + page

as the basic deduplication key.

---

# 36. USER EXPERIENCE PRINCIPLES

The assistant should feel:

Fast
Reliable
Clear
Helpful
Professional

When something fails:

Do not make the user wonder what happened.

Tell them:

- what failed
- whether they can retry
- whether their conversation was saved

Do not expose technical jargon unless useful.

---

# 37. DEVELOPMENT ORDER

Follow this order unless there is a strong technical reason not to:

1. Repository inspection
2. Stability
3. Chat persistence
4. Chat UX
5. Message UX
6. Input UX
7. Source UX
8. RAG evaluation
9. Retrieval improvements
10. Answer quality
11. Knowledge-base improvements
12. Testing
13. Performance
14. Security
15. Responsive design
16. Production preparation
17. Optional advanced features

Do not jump directly to advanced features while core functionality is unstable.

---

# 38. TESTING REQUIREMENT

Every meaningful change must be tested.

At minimum:

- start backend
- start frontend
- perform the affected action
- inspect browser console
- inspect network requests
- inspect backend logs

For backend changes:

Test the endpoint directly where practical.

For frontend changes:

Test the actual UI.

Do not claim a feature works merely because the code looks correct.

---

# 39. CLAUDE CODE WORKFLOW

When asked to implement something:

1. Inspect the relevant files.
2. Explain briefly what you found.
3. Identify the minimum files that need changing.
4. Make the change.
5. Run appropriate tests.
6. Report exactly what changed.
7. Report any remaining issue.
8. Do not modify unrelated code.

When the user asks for a complete file:

Provide/edit the complete file rather than giving fragmented snippets if that is safer.

---

# 40. DO NOT OVERENGINEER

Do NOT automatically introduce:

- Redux
- Zustand
- GraphQL
- microservices
- Docker
- Kubernetes
- Redis
- Celery
- PostgreSQL
- a separate API gateway
- a separate vector service
- complicated authentication

unless the project's actual requirements justify them.

The current architecture is intentionally simple.

Improve it before replacing it.

---

# 41. DEFINITION OF DONE

GUC Friend is considered mature when:

## Frontend

- polished interface
- responsive
- accessible
- reliable
- clean chat experience
- persistent conversations
- robust error handling

## Backend

- clean FastAPI architecture
- stable API
- persistent chats
- robust validation
- good error handling

## RAG

- reliable retrieval
- strong follow-up understanding
- accurate reranking
- grounded answers
- correct source attribution

## Knowledge base

- reliable ingestion
- good chunking
- useful metadata
- no accidental data loss

## Testing

- critical backend flows tested
- critical frontend flows tested
- representative RAG evaluation set

## Security

- secrets protected
- production CORS configured
- input validated
- errors sanitized

## UX

The application should feel like a real student product rather than a development prototype.

---

# 42. CURRENT UPGRADE MISSION

The project is already functional.

We are upgrading it from:

"working AI/RAG prototype"

into:

"polished, reliable GUC student assistant."

The major upgrades are:

1. Reliability
2. Persistent conversation quality
3. Professional chat UX
4. Better message rendering
5. Better source presentation
6. Better RAG retrieval
7. Better follow-up understanding
8. Better grounding
9. Better document ingestion
10. Stronger error handling
11. Automated testing
12. Performance
13. Security
14. Responsive design
15. Accessibility
16. Production readiness

Do not lose existing functionality while performing these upgrades.

---

# 43. FIRST ACTION AFTER READING THIS FILE

DO NOT immediately modify the project.

First inspect the repository and report:

1. Actual directory tree.
2. Actual frontend files.
3. Actual backend files.
4. Actual chat implementation.
5. Actual RAG implementation.
6. Actual ingestion implementation.
7. Actual LLM implementation.
8. Actual package dependencies.
9. Current Git status.
10. Any discrepancies between this CLAUDE.md and the repository.
11. Any obvious bugs.
12. Which phase should be implemented first.

Then STOP and wait for the user's instruction.

Do not start implementing the roadmap automatically.

---

# 44. USER COMMUNICATION STYLE

The user prefers:

- direct instructions
- practical steps
- exact filenames
- complete files for substantial changes
- PowerShell commands that can be pasted directly
- minimal unnecessary explanation
- one step at a time

When something needs to be changed, say:

FILE:
path/to/file

CHANGE:
what needs to change

Then implement it.

Do not give vague instructions such as:

"Update the backend accordingly."

Be precise.

---

# 45. FINAL RULE

Protect the working application.

Inspect first.

Change minimally.

Test immediately.

Never guess.

Never rebuild unnecessarily.

Never create duplicate backend entrypoints.

Never delete user data without permission.

Never sacrifice RAG grounding for a nicer-looking answer.

Never sacrifice working functionality for unnecessary architecture.

The repository is the source of truth.

---

# LATEST VERIFIED STATE (appended after the 2026-08-20 upgrade pass)

The items below were audited, fixed, and live-verified end-to-end (real HTTP calls, real browser sessions, real Groq/Chroma calls) in the most recent work session. Treat this as current, not aspirational.

- **Reranker uses the conversation-resolved query.** `app/main.py` now pulls `retrieval_query` off the first retrieved candidate (set by `Retriever`) and passes that to `Reranker.rerank()`, instead of the raw question. Fixes weak keyword matching on follow-ups.
- **Groq client timeouts.** Both `llm/provider.py` and `rag/query_rewriter.py` construct their `Groq(...)` client with `timeout=30.0`, so a hung LLM call can't block a request forever.
- **`.gitignore` added** at repo root (`.env`, `.venv/`, `chroma_db/`, `guc_friend.db`, `__pycache__/`, `node_modules/`, `frontend/dist/`). Not a git repo yet, this is pure prevention.
- **`ChatDatabase(db_path=...)`** accepts an optional override, used by tests to point at a temp SQLite file instead of the real `guc_friend.db`.
- **Assistant message sources are now persisted.** The `messages` table has a `sources TEXT` column (JSON-encoded), added via a safe idempotent migration in `ChatDatabase._initialize()` (`PRAGMA table_info` check + `ALTER TABLE` only if missing — runs automatically on startup, does not touch existing rows). Before this fix, sources were only present in the immediate `/ask` response and silently vanished the moment you switched chats or refreshed — found via live browser testing, not by reading code.
- **Frontend rewritten** (`frontend/src/App.jsx`, `App.css`, `index.css`) for a dark "modern SaaS" visual redesign (deep dark background, one violet accent, elevated card surfaces), plus real behavioral fixes:
  - Every `fetch()` now goes through `fetchWithTimeout()` (AbortController, 15s default / 60s for `/ask`) — a hung request can no longer permanently disable the composer.
  - Replaced the global `loading` boolean with per-chat `pendingChatIds` tracking, so you can switch to a different chat while another one is still generating (ChatGPT-like), without the answer landing in the wrong chat. `activeChatId` is mirrored into a ref (`activeChatIdRef`) that is updated **synchronously** at every `setActiveChatId` call site (via a `updateActiveChatId()` helper) rather than through a `useEffect` — the effect-based version was found to be genuinely racy (an async callback could read a stale ref value before the effect had committed), not just a test artifact.
  - `describeError()` distinguishes timeout / network failure / 404 / 400 / 5xx instead of one generic message.
  - `clearCurrentChat()` ("New chat" header button) now also resets `activeChatId` to `null` — previously it only cleared the visible messages while silently staying attached to the old chat's id, so typing afterward would resurrect the old conversation instead of starting fresh.
  - Sidebar/mobile drawer, `aria-live` message region, `aria-label`s on icon-only buttons, visible `:focus-visible` rings, source display restyled as pills.
- **Automated tests added** (none existed before):
  - Backend: `backend/tests/` via `pytest` (`pip install -r requirements.txt` now includes `pytest`, `httpx`). `test_database.py` (pure, temp-DB, no network), `test_api.py` (FastAPI `TestClient` against the real API), `test_rag.py` (real embedding model + real Chroma DB, no LLM), `test_integration.py` (real end-to-end flow through Groq — no RAG/LLM mocking, per project rule). Every test that creates a chat cleans it up in teardown. Run from `backend/`: `python -m pytest`.
  - Frontend: `vitest` + `@testing-library/react`, `frontend/src/App.test.jsx` (`fetch` mocked at the network boundary — that's standard frontend-unit-test practice, distinct from mocking the backend's RAG/LLM). `jsdom` doesn't implement `scrollIntoView`; polyfilled in `frontend/src/test/setup.js`. Windows note: the vitest `forks` pool can hang/timeout on a path containing spaces (this repo's path does) — `vite.config.js` sets `test.pool = 'threads'` to work around it. Run from `frontend/`: `npm test`.
- **Windows orphan-worker gotcha is worse than first documented above**: it's not only force-kills that leave a stale worker — this session repeatedly found **two independent `uvicorn --reload` processes** (started at different points, e.g. once from `.venv\Scripts\python.exe` directly and once via `python -m uvicorn`) simultaneously bound to port 8000, with the stale one silently answering requests with old code/data. Before trusting that a restart picked up a change, verify with:
  ```powershell
  Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*uvicorn*' -or $_.CommandLine -like '*multiprocessing.spawn*' } | Select-Object ProcessId, CommandLine
  ```
  and kill every matching PID explicitly before starting one fresh instance. `Get-NetTCPConnection`/`netstat -ano` occasionally report stale/ghost PIDs that no longer exist — cross-check with `Get-Process -Id <id>` before trusting them.

Build GUC Friend carefully, one tested improvement at a time.

---

# AI ORCHESTRATION UPGRADE (appended after the 2026-08-21 pass)

The backend gained a real orchestration layer and the frontend gained streaming, markdown, and feedback. Scoped deliberately — see "Explicitly NOT doing" in the plan history for what was consciously skipped as overengineering for a local, single-user, ~7-document project (admin dashboard, full folder restructure, BM25, conversation summarization, auth, Postgres, a metrics/tracing platform).

## New backend structure

- `backend/app/ai/` — the orchestration layer:
  - `orchestrator.py` — `Orchestrator.process_message()` / `.process_message_stream()`. This is now the single place the full pipeline lives (validate → resolve chat/history → analyze intent → retrieve → rerank → build context → generate → verify → build citations → persist). `app/main.py`'s `/ask` and `/ask/stream` routes are thin wrappers around it.
  - `query_analyzer.py` — deterministic (no LLM call) intent classification: `greeting` short-circuits straight to a canned response with zero retrieval/LLM cost; everything else goes through the normal pipeline. Conservative by design — only skips retrieval on unambiguous greetings.
  - `citation_builder.py` — turns reranked chunks into structured citations (`document`, `page`, `chunk_id`, `relevance`). Never invents one — every citation traces back to a real retrieved chunk.
  - `verifier.py` — lightweight heuristic (word-overlap between answer and context), **not a second LLM call**. Classifies `SUPPORTED` / `PARTIALLY_SUPPORTED` / `UNSUPPORTED`. This is a structural signal layered on top of the system prompt's existing grounding rules, not a replacement for them.
- `backend/app/llm/streaming.py` — `stream_answer()`, a generator wrapping Groq's streaming completion API. Reuses `build_messages()` from `provider.py` (extracted so the prompt only lives in one place) — `generate_answer()` (non-streaming, still used by `/ask` and by tests/eval) and `stream_answer()` share the exact same prompt construction.
- `backend/app/observability/logging.py` — one small structured-logging module (request/chat id, latencies, chunk counts as `key=value` tails), not a tracing/metrics package. Replaces scattered `print()` calls in the request path; ingestion scripts still `print()` (fine, they're interactive CLI tools).
- `backend/manage.py` — the document-management CLI that replaces ad-hoc ingestion scripts: `ingest <path>`, `list`, `delete <filename>`, `rebuild`. Wraps the existing `KnowledgeBaseIngester`/`VectorDatabase` unchanged.
- `backend/evaluation/` — `questions.json` (~8 real GUC questions with expected source documents, one deliberately unanswerable to test refusal) + `run.py`, a minimal pass/fail smoke test against the real stack (no mocking). `python -m evaluation.run` from `backend/`. This is NOT a metrics framework — just enough to catch retrieval regressions.

## New API surface

```
POST /ask/stream   -- SSE (text/event-stream): event: start|token|done, each with a data: {...} line
POST /feedback     -- {chat_id, message_id, rating: "up"|"down", reason?, comment?}
```

`POST /ask` (non-streaming) is unchanged in shape but now also returns `message_id` and `verification: {status, overlap}`, and `sources[]` entries now carry `chunk_id`/`relevance` in addition to `document`/`page`. All additive — nothing existing broke.

## Schema changes

`messages` gained a `verification TEXT` column (JSON), added via the same safe idempotent migration pattern as the earlier `sources` column (`PRAGMA table_info` check + `ALTER TABLE` only if missing — see `ChatDatabase._initialize()`). A new `feedback` table was added (`id, chat_id, message_id, rating, reason, comment, created_at`, FKs to `chats`/`messages` with cascade delete).

## Frontend changes

- `App.jsx`'s `askQuestion()` now calls `/ask/stream` exclusively (not `/ask`) and reads the response body as a stream (`response.body.getReader()`), parsing `event:`/`data:` lines manually — no EventSource (it only supports GET; this is a POST with a body). Chat creation for a brand-new chat now happens via the stream's `start` event instead of a separate `POST /chats` round-trip beforehand — one request instead of two.
- Answers render through `react-markdown` + `remark-gfm` (bold, lists, code blocks, tables). This required updating the LLM system prompt (`llm/provider.py`) to *allow* markdown instead of forbidding it, and removing the old manual `**`/`#` stripping — both had to change together.
- Copy button, regenerate (re-asks the same question as a new turn — it does **not** delete/replace the prior answer in the database, so reloading the chat later will show both; a real edit-in-place would need backend support that's out of scope here), retry on error bubbles, 👍/👎 feedback with a reason picker, a verification badge on non-`SUPPORTED` answers, scroll-to-bottom button, and a stop-generating button (reuses the existing `AbortController` pattern).
- **Real bug found and fixed via live testing, not code review**: `activeChatId` was mirrored into a ref via a `useEffect`, which only updates after a render commits. An async callback checking "is this still the active chat?" immediately after switching could read a stale value. Fixed by updating the ref synchronously at every call site (`updateActiveChatId()` helper) instead of through an effect — this was the actual mechanism behind the "switch chats while generating" race-condition guard, and the effect-based version was genuinely racy, not just a test artifact.

## Testing notes

- `backend/tests/test_query_analyzer.py`, `test_citation_builder.py`, `test_verifier.py` — pure, no network.
- `backend/tests/test_feedback.py`, `test_streaming.py` — real stack via `TestClient`, same cleanup-fixture pattern as the rest of the suite.
- Frontend `App.test.jsx` mocks `fetch` to return a `ReadableStream`-shaped body matching the real SSE wire format (see `sseResponse()`/`pausableSseResponse()` helpers) rather than mocking at a higher level — keeps the test honest about what the real network layer looks like.
- Full backend suite: 63 tests passing. Frontend: 10 tests passing.

Verify a change actually works by running it, not just by reading the diff — this project has repeatedly found real bugs (stale process serving old data, sources never persisted, a racy ref) that code review alone would have missed.

---

# STAGE 2: PRODUCTION-GRADE AI ORCHESTRATION LAYER (appended after the 2026-08-24 pass)

The orchestrator gained real intent classification, confidence-gated pipeline
selection, and a dedicated context-resolution stage. Scoped as a refactor of
the existing `app/ai/` layer, not a rewrite — every file below already
existed in some form except `models.py`.

## Intent classification (`app/ai/intent_classifier.py`, replaces `query_analyzer.py`)

`classify(question, history, llm_client=None) -> IntentResult` (`app/ai/models.py`:
`Intent` enum with 9 values — `GREETING`, `CASUAL_CONVERSATION`,
`KNOWLEDGE_QUESTION`, `FOLLOW_UP`, `CLARIFICATION`, `COMPARISON`,
`PROCEDURAL`, `CALCULATION`, `UNKNOWN` — plus `confidence: float` and
`reason: str`). Deterministic pattern matching handles the large majority of
traffic with **no LLM call**: greeting/casual/clarification phrase sets,
comparison markers (`compare`, `vs`, `difference between`), procedural
prefixes (`how do i`, `how to`), the existing follow-up-pronoun heuristic,
and the calculator's `extract_expression`. The light model
(`LLM_MODEL_LIGHT`) is called only for one narrow, genuinely ambiguous case:
a **short message with conversation history but no matched pattern** (e.g.
"what about grading?") — not the common case of a plain first question,
which stays deterministic (`KNOWLEDGE_QUESTION` default, confidence 0.7) to
avoid doubling latency/cost on every ordinary question. That result is
cached the same way query-rewriting and summarization already are.

`confidence_level(confidence) -> "HIGH"|"MEDIUM"|"LOW"` uses
`INTENT_CONFIDENCE_HIGH`/`INTENT_CONFIDENCE_LOW` (`app/config.py`, default
0.75/0.4). This isn't decorative — see pipeline selection below.

## Pipeline selection (`app/ai/orchestrator.py`)

`select_pipeline(IntentResult) -> str` maps intent to one of `greeting`,
`casual`, `calculation_fast`, `comparison`, `knowledge`. The first three are
"shortcut" pipelines that skip retrieval and/or generation entirely — but
**only when classification confidence is HIGH**. A low/medium-confidence
guess always falls back to `knowledge` (full retrieval), which is what
makes "confidence" a real behavioral gate rather than a logged number. This
directly preserves an earlier fix: "Is the CSEN 3+2 program still offered?"
still contains an extractable `3+2` expression, but
`is_confident_calculation()` (`app/ai/tools/calculator.py`) recognizes it's
a substring of a much longer non-mathematical question (not "essentially
just" the calculation) and scores it at confidence 0.6 — MEDIUM, not HIGH —
so it still gets full retrieval with the calculator's result as one more
piece of evidence, never a bare arithmetic answer. `is_confident_calculation`
returns `True` for "What is 15% of 240?", "25*17", "sqrt(144)", "2^10" (all
essentially just the expression) and `False` for calculation-looking
substrings embedded in longer questions.

Calculator upgrade: `normalize_sqrt()` (`sqrt(N)` → `(N)**0.5`) and
`normalize_caret_power()` (`^` → `**`), composed in
`normalize_math_notation()`. Both are pure text rewrites applied *before*
`extract_expression`/AST parsing — the safe evaluator's security boundary
(no `Call`/`Name`/`Attribute` nodes, ever) is unchanged; sqrt only accepts a
bare numeric argument (no nested expressions), a deliberate scope limit
rather than a recursive parser.

## Context resolution (`app/rag/query_rewriter.py`)

`QueryRewriter.resolve(question, history) -> ContextResolution`
(`resolved_question`, `is_follow_up`, `referenced_topic`, `confidence`) is
now the single source of truth for turning a context-dependent question
into a standalone one — an upgrade of the existing plain-text `rewrite()`
prompt to a JSON response (`response_format={"type": "json_object"}`),
cached the same way as before. **`rewrite()` is now a one-line wrapper
around `resolve()`**, so there is exactly one code path and one cache for
this, not two. No new `context_manager.py` was created despite the original
Stage 2 brief suggesting that filename — `app/ai/context_manager.py`
already exists with a different, unrelated responsibility (structuring
reranked chunks into evidence blocks + heuristic conflict detection).
Reusing that name for reference resolution would have been a collision, not
a fit; query rewriting was already query_rewriter's job, so resolve() is a
natural extension of it, not a new module.

To keep this to **one** LLM call per (question, history) pair,
`Orchestrator._resolve_context()` calls `resolve()` once and passes
`resolution.resolved_question` into `Retriever.retrieve(..., resolved_query=...)`
(both `Retriever.retrieve()` and `KnowledgeSearchTool.execute()` gained this
optional passthrough parameter) — when supplied, retrieval skips its own
internal `query_rewriter.rewrite()` call entirely instead of relying on a
cache hit to avoid a second round-trip.

## Observability (`app/ai/orchestrator.py`, `app/observability/logging.py`)

Every request now logs the exact canonical event sequence, each carrying
the same `request_id`: `request_received`, `intent_detected`,
`pipeline_selected`, `context_resolved` (knowledge/comparison pipelines
only), `retrieval_started`, `retrieval_completed`, `generation_started`,
`generation_completed`, `request_completed` — or `request_failed` (with a
`stage` field) in place of the last two on error. Shortcut pipelines
(greeting/casual/fast calculation) log `request_received` →
`intent_detected` → `pipeline_selected` → `request_completed` only —
honest about which stages actually ran, not fabricated. Replaces the
previous ad-hoc event names (`ask_received`, `greeting_shortcut`,
`ask_complete`, `retrieval_error`, `generation_error`).

## Public API — unchanged

`QuestionResponse` in `app/main.py` has the same shape as before
(`chat_id`, `message_id`, `answer`, `sources`, `verification`,
`confidence`). Intent/pipeline/classification-confidence are internal —
logged, never returned to the client, per the explicit "don't leak internal
debugging info through the public API" requirement.

## Testing

New: `tests/test_intent_classifier.py` (replaces `test_query_analyzer.py`),
`tests/test_pipeline_selection.py` (pure unit tests, no network — the
confidence-gating logic), `tests/test_context_resolution.py` (real Groq API,
no mocking, per project rule), plus calculator tests for sqrt/caret/malicious
input and orchestrator-routing tests in `tests/test_orchestrator_routing.py`
(greeting/casual/high-confidence-calculation skip retrieval; ambiguous
calculation/comparison/follow-up/procedural all retrieve real evidence; the
exact-named log events fire with a consistent `request_id`).

---

# PHASE 3: MEMORY ARCHITECTURE (appended after the 2026-09-02 pass)

A durable, user-scoped memory system was added under `app/memory/` — new
package, no existing Phase 1/2 file was rewritten. Full architecture,
lifecycle, privacy, and API documentation lives in `README.md`'s "Memory"
section; this entry covers the implementation decisions and integration
points specifically.

## New package: `app/memory/`

- `models.py` — `MemoryCategory` (episodic/semantic), `MemoryImportance`
  (HIGH/MEDIUM/LOW), `MemoryStatus` (active/superseded), `MemoryDecision`
  (NO_MEMORY/STORE_NEW/UPDATE_EXISTING/SUPERSEDE_EXISTING),
  `ExtractionResult`, `RetrievedMemory`, `MemoryContext`.
- `database.py` — `MemoryDatabase`, mirrors `ChatDatabase`'s exact pattern
  (same `_connect()` context manager, same idempotent-migration style) in
  the same `guc_friend.db` file — no second database. A `local_identity`
  table (one row) plus a `memories` table indexed on `(user_id, status)`.
  Embeddings are stored as a JSON list of floats per row (~1.5KB each).
- `identity.py` — `IdentityResolver.get_current_user_id()`. No auth exists
  yet, so this resolves to one UUID generated once and reused forever
  (cached in-process after the first DB read) — never a client-supplied
  value, per the explicit "don't trust frontend-provided identifiers"
  requirement. This is deliberately the **one** function Phase 7 (real
  auth) needs to change; `MemoryDatabase`/`MemoryService`/the `/memory` API
  already only ever deal with an opaque `user_id: str`.
- `retriever.py` — `MemoryRetriever`. Semantic retrieval via the project's
  *existing* local embedding model (the same `EmbeddingModel` instance
  `Retriever` already loaded — passed in, never a second copy, since
  loading it twice would double RAM use). Cosine similarity is pure Python
  (`sum`/`math.sqrt` — no numpy, none was in `requirements.txt`) over one
  user's active, non-expired memories, which is a small linear scan (tens
  of rows), not a vector database. This is what makes cross-conversation
  recall with zero keyword overlap work (verified live: "My major is
  Computer Engineering" → later, different conversation, "What electives
  should I look at?" — those two sentences share no words at all).
- `extractor.py` — `MemoryExtractor`. `should_consider()` is a free,
  deterministic pre-filter: skips `GREETING`/`CASUAL_CONVERSATION`/
  `CALCULATION` intents (reusing Phase 2's already-computed `Intent`) and
  requires self-referential language ("i'm", "my ", "i have", etc.) before
  ever calling a model. `extract()` makes **one** `LLM_MODEL_LIGHT` call
  that does extraction *and* dedup/conflict resolution together: it's shown
  the closest existing memory (if the embedding-similarity search above
  `MEMORY_DEDUP_SIMILARITY` finds one) and returns which of NO_MEMORY /
  STORE_NEW / UPDATE_EXISTING / SUPERSEDE_EXISTING applies — deliberately
  not two separate calls. Never raises; any failure (network, malformed
  JSON, whatever) is caught and logged as `memory_extraction_failed`,
  returning `NO_MEMORY`.
  - `MEMORY_DEDUP_SIMILARITY`'s default (0.65) was empirically calibrated
    against the real embedding model, not guessed: a pure restatement
    ("X major" vs "studying X") scored ~0.82, but a genuine contradiction
    ("taking MATH 301" vs "dropped MATH 301") scored only ~0.75 — opposite
    meaning still shares most of the sentence's vocabulary. The threshold
    only decides what candidate gets shown to the LLM; the LLM still makes
    the actual same-fact/contradiction/unrelated call, so a lower
    threshold trades a few more candidates shown for never missing a real
    dedup/conflict case.
  - The extraction call needed `max_tokens=400`, not 200 — at 200,
    `response_format={"type": "json_object"}` sometimes failed with
    "max completion tokens reached before generating a valid document"
    (found via a real test failure, not by inspection).
- `service.py` — `MemoryService`, the one interface the orchestrator and
  the `/memory` API talk to. `retrieve()` and `extract_and_store()` both
  wrap everything in try/except and log-only on failure (never raise) --
  see "failure is non-fatal" below. Applies the confidence floor
  (`MEMORY_MIN_CONFIDENCE`) and importance-driven expiry
  (`_expiry_for()` — only `LOW` importance gets an `expires_at`, set to
  `MEMORY_RETENTION_DAYS` out; `MEDIUM`/`HIGH` never auto-expire).

## Orchestrator integration (`app/ai/orchestrator.py`)

- Constructor takes an optional `memory_service` (defaults to `None` so
  nothing breaks if some future caller doesn't wire it up).
- `_retrieve_memories(user_id, resolved_question, log_extra)` is called
  **only** from the `knowledge`/`comparison` branch, immediately after
  `_resolve_context()`. This placement — not a pipeline-specific
  conditional — is what keeps the `greeting`/`casual`/`calculation_fast`
  shortcut pipelines at zero added latency: they already `return` before
  reaching this line. Verified live: the calculation fast path logged
  `total_ms=16` with no `memory_retrieval_started` event at all.
- Retrieved memories are rendered into a `MEMORY_GUIDANCE_HEADER` block and
  threaded through the existing `_build_extra_instructions()` mechanism —
  never mixed into RAG document evidence (`build_context()` is untouched).
- **A real bug found via live testing, not code review**: the first
  version of `MEMORY_GUIDANCE_HEADER` said memory should "never be treated
  as more authoritative than the GUC documents" — worded so strongly that
  the LLM refused to answer "What major am I in?" even though the memory
  *was* retrieved (`memory_retrieval_completed count=1` in the logs) and
  did answer it, saying "I couldn't find enough information" instead. The
  model was over-applying the GUC-document grounding rule to a question
  that was about the student, not a university fact. Fixed by rewording
  the header to explicitly say the strict grounding rule applies to
  university-specific facts, not personal information already in memory —
  re-verified live immediately after: the same question then answered
  correctly ("You are majoring in Computer Engineering.",
  `verification: SUPPORTED`, `confidence: HIGH`).
- Extraction is scheduled via a new `extraction_context` dict (`{background_
  tasks, user_id, question, intent, chat_id, log_extra}`) threaded through
  every `_save_and_finish()` / `_finish_shortcut()` call site — chosen over
  adding 4+ new parameters to those methods individually. `_save_and_finish()`
  calls `self.memory_service.extract_and_store(...)` via
  `background_tasks.add_task(...)` right after persisting the assistant
  message, so scheduling happens at the single point every response path
  already passes through, not duplicated across 8 return sites.

## API (`app/main.py`) — additive, `/ask`'s response shape unchanged

- `memory_service` is constructed once at startup, reusing
  `retriever.embedding_model` and `llm.client` (no second embedding model
  loaded, no second Groq client).
- `/ask` and `/ask/stream` gained a `BackgroundTasks` parameter (FastAPI's
  built-in mechanism — no new infrastructure) and resolve `user_id` via
  `identity_resolver.get_current_user_id()`.
- `GET /memory`, `DELETE /memory/{id}`, `DELETE /memory` — new routes.
  `MemoryRecord` (from `app/memory/models.py`) is reused directly as the
  response model rather than duplicating it in `main.py`; it deliberately
  excludes `user_id` and the embedding vector.

## Failure is non-fatal — by construction, not just try/except

Extraction runs as a FastAPI `BackgroundTask`, scheduled *after* the
response is already built — this is a structural guarantee that memory
work cannot delay or break the user-visible answer, not merely a
try/except around it (though `extract_and_store()` still has one, since an
unhandled exception in a background task would otherwise only surface as a
server log with no other effect — still worth catching cleanly).
`MemoryService.retrieve()` returns an empty `MemoryContext` on any failure.

## Observability

New events (logger `guc_friend.memory`, via the existing `get_logger()`):
`memory_retrieval_started/completed/failed`,
`memory_extraction_started/completed/failed`,
`memory_extraction_below_confidence_floor`,
`memory_created`, `memory_updated`, `memory_superseded`,
`memory_conflict_detected`, `memory_deleted`. None of these ever log a
memory's actual text — only ids, counts, decisions, and latency.

## Testing

`tests/test_memory_database.py` (pure SQLite, temp db, no network) —
CRUD, user isolation, expiry filtering, supersede-excludes-from-active,
delete-requires-ownership. `tests/test_memory_retriever.py` (real
embedding model, no Groq) — the semantic-match-with-zero-keyword-overlap
case, irrelevant-memory exclusion, bounded results/character budget.
`tests/test_memory_extractor.py` (real Groq light-model calls, kept lean
given the account's daily quota is a real shared constraint) — useful
fact → STORE_NEW, chit-chat → NO_MEMORY, restatement → UPDATE_EXISTING,
contradiction → SUPERSEDE_EXISTING, never raises on a broken LLM client.
`tests/test_memory_api.py` (TestClient, no Groq — seeds directly through
`memory_service`) — list/delete/delete-all, `user_id` never exposed in
responses. `tests/test_orchestrator_memory.py` (TestClient, real stack) —
calculation-fast-path and greeting have zero memory-retrieval events
(regression guard), knowledge questions do retrieve memory, cross-
conversation semantic recall works end-to-end, extraction runs and
doesn't block the response. Full suite: 164 passing (129 pre-Phase-3 +
35 new) confirmed in one clean run; a later run hit the account's daily
Groq token quota on 5 pre-existing, unrelated tests (same failure mode
seen earlier the same session) — not a regression, and not re-chased
with more quota-burning runs once the pattern was confirmed identical.

## Known limitations / deliberately not done this phase

- Chats/messages are **not** user-scoped — only memory is. Scoping the
  whole app is a larger migration than "memory" and out of scope here.
- No semantic dedup across near-duplicate *episodic* memories created in
  rapid succession beyond the one-candidate dedup search per extraction
  (sufficient for the realistic case; not exhaustively pairwise).
- `PATCH /memory/{id}` (manual edit) was explicitly marked optional in the
  brief and was skipped — `DELETE` + a fresh statement covers the same
  need today.
- Source attribution doesn't yet distinguish "this part of the answer came
  from memory" vs "from a GUC document" in the `sources` list returned to
  the client — a memory-driven answer still returns whatever RAG sources
  were retrieved (even if unused), which can look slightly odd in the UI.
  Worth revisiting alongside Phase 8 (source experience), not this phase.
- Live-verification tests that exercise `DELETE /memory` operate against
  the same single local-user identity as production data (no way to spin
  up an isolated test user without real auth) — safe under today's
  sequential test execution, but worth revisiting once Phase 7 lands.

---

# PHASE 4: TOOL-USING AI ARCHITECTURE (appended after the 2026-09-03 pass)

Formalized the tool architecture Phases 1–3 already effectively had
(`CalculatorTool`/`KnowledgeSearchTool` already implemented a minimal
`Tool` interface) into a registered, allowlisted, observable execution
path — without rewriting any of the tools' own logic or Phase 2/3's
routing.

## New: `app/ai/tools/{models,registry,memory_search}.py`

- `models.py` — `ToolRequest`/`ToolResult`/`ToolDefinition` (Pydantic),
  introduced **only at the registry boundary**. Individual tools keep
  their existing `execute(**kwargs) -> dict` contract completely
  unchanged — this is what made the phase low-risk: `CalculatorTool`'s
  and `KnowledgeSearchTool`'s own logic and every one of their existing
  tests needed zero changes, only new class-level metadata attributes.
- `registry.py` — `ToolRegistry`: `register()` (raises on duplicate
  name), `get()`, `list_tools()`, and `execute(request, budget) ->
  ToolResult`, the **one** path any tool can run through.
  - **The actual security boundary**: an unregistered/arbitrary tool
    name is rejected in `execute()` before anything runs. There is no
    code path anywhere that takes free-text (from a user message or
    otherwise) and uses it to look up a tool by name — routing is always
    driven by Phase 2's `select_pipeline()`, never by parsing the
    question for a tool name. Verified live: `orchestrator.tool_registry
    .execute(ToolRequest(tool_name="shell_exec", ...))` against the real,
    wired-up production registry returns `success=False, error="Unknown
    tool: shell_exec"` without executing anything.
  - **Timeout via a persistent `ThreadPoolExecutor`, not `signal.alarm`**
    — the app runs on Windows, where `signal.alarm` doesn't exist; a
    small module-level pool (`max_workers=8`, reused across calls) wraps
    every tool execution with `TOOL_TIMEOUT_SECONDS` (or a per-tool
    override via `Tool.timeout_seconds`).
  - `ToolCallBudget` — created fresh per request (the orchestrator is a
    shared singleton, so this can never be `self` state), enforces
    `MAX_TOOL_CALLS_PER_REQUEST` and blocks an identical
    `(tool_name, arguments)` call from repeating within one request.
    Today's flows make at most 2 tool calls per request
    (`knowledge_search` + `memory_search`, or just `calculator`) — this
    is a safety net for future multi-step workflows, not something
    current behavior approaches.
  - **A real bug caught before it shipped**: the first version of
    `execute()` built `ToolResult.result` from only `outcome["result"]`,
    which would have silently dropped `CalculatorTool`'s `expression`
    field — `knowledge_search` nests its payload under `"result"`, but
    `calculator` puts `expression` as a *sibling* top-level key. Fixed by
    preserving anything beyond `{success, result, error}` in
    `ToolResult.metadata` generically, so no tool needs registry-specific
    special-casing.
- `memory_search.py` — `MemorySearchTool`, a thin adapter wrapping
  `MemoryService.retrieve()` in the `Tool` interface. All of Phase 3's
  guarantees (isolation, dedup, confidence floor, background extraction)
  stay entirely inside `MemoryService`, untouched. `citable = False`
  (matches existing behavior — memories never appear in `sources`, unlike
  documents/calculations); `deterministic = False` (semantic similarity,
  not exact-match retrieval).

## Modified (metadata/wiring only)

- `app/ai/tools/base.py` — `Tool` gained default class attributes
  (`requires_llm = False`, `deterministic = True`, `citable = True`,
  `timeout_seconds = None`) so `CalculatorTool`/`KnowledgeSearchTool`
  needed no logic changes, only explicit `citable = True` for clarity
  (already the default).
- `app/ai/orchestrator.py` — constructor builds `self.tool_registry` and
  registers all three tools (`memory_search` only if `memory_service` was
  given); `retrieve_documents()`, `_calculation_fast_answer()`, and
  `_retrieve_memories()` now call `self.tool_registry.execute(ToolRequest
  (...), budget)` instead of calling a tool directly, then unwrap the
  `ToolResult` back into the exact shape the rest of each method already
  expected — context building, citations, generation, and verification
  are completely untouched. `process_message()`/`process_message_stream()`
  each create one `ToolCallBudget()` per request and thread it through.
  A generic "for tool_name in pipeline_tools: registry.execute(...)"
  dispatch loop was considered and rejected: `calculator`/
  `knowledge_search`/`memory_search` take genuinely different arguments
  (`text` vs `query`+`history` vs `query`+`user_id`), so forcing one
  uniform call shape across 3 tools would be over-engineering for what is
  still only 3 call sites.
- `app/config.py` / `.env.example` — `TOOLS_ENABLED`,
  `MAX_TOOL_CALLS_PER_REQUEST`, `TOOL_TIMEOUT_SECONDS`.

## Observability — dual-layer, deliberately

New generic `tool_started`/`tool_completed`/`tool_failed` events (logger
`guc_friend.tools`) sit **alongside** Phase 2/3's existing specific events
(`retrieval_started`, `memory_retrieval_started`, etc.), not replacing
them. Those existing events are asserted on by exact name in already-
passing tests and carry orchestration-level detail (candidate counts,
stage timing) the generic tool events don't try to duplicate. The new
events are what makes the abstraction observable uniformly for *any*
future tool without bespoke logging in each one — confirmed live: a
`request_id` stays identical across `tool_started`/`tool_completed` and
every orchestrator-level event for one request.

## What was deliberately not built

- **No web-search or university-API tool class.** Per the brief's own
  fallback for this exact case, the `Tool`/`ToolRegistry`/`ToolResult`
  contract already fully supports adding one later (subclass `Tool`, set
  metadata, call `register()` once at startup) — an empty class that
  "pretends" to search would just be dead code faking a capability that
  doesn't exist, with no real API/credentials behind it. Documented in
  README's "Tools" section as the worked example for a future addition.
- **No LLM-based tool-selection call.** Tool routing is exactly Phase 2's
  existing deterministic `select_pipeline()` — no new Groq call was
  introduced anywhere in this phase.
- **No rewrite of tool-output framing in the system prompt.** `build_
  context()` already labels RAG evidence in a structured block, and
  `SYSTEM_PROMPT` already has an explicit rule treating retrieved content
  as data, never instructions (from Phase 1). Tool output was already
  handled correctly; nothing needed to change for this phase's "treat
  tool output as untrusted data" requirement.

## Testing

`tests/test_tool_registry.py` (pure, no network) — contract (valid tool,
tool returning a failure dict, tool raising an exception, extra dict keys
preserved in metadata), registry (register/get/list, duplicate
registration raises, unknown name), the actual security check
(unregistered name rejected without executing), budget (max-calls +
duplicate-call blocking, both standalone and through `execute()`),
timeout (a deliberately slow test tool returns a failure well under its
own sleep duration), `TOOLS_ENABLED=False` blocks everything, and
`CalculatorTool` through the registry preserving its exact existing
behavior. `tests/test_orchestrator_tools.py` (TestClient, real stack, kept
lean given the account's daily Groq quota) — greeting invokes zero tools;
calculation invokes only `calculator`; a knowledge question invokes
`knowledge_search`; a seeded-memory + knowledge question invokes both
`knowledge_search` and `memory_search` with one consistent `request_id`
(the multi-tool case); the unregistered-tool-name check against the real,
wired-up production registry (not just an isolated test double).

---

# PHASE 5: VERIFICATION, GROUNDING & SELF-CORRECTION (appended after the 2026-09-04 pass)

Upgraded the existing verification layer (`app/ai/verifier.py`'s bulk
word-overlap check + `app/ai/confidence.py`'s HIGH/MEDIUM/LOW mapping +
the orchestrator's one-retry regeneration loop) into a richer, still
fully deterministic system — no new LLM call anywhere in this phase.
Both `verifier.py` and `confidence.py` are unchanged and still
independently tested; the new layer wraps and extends them rather than
replacing them.

## New package: `app/ai/verification/`

- `models.py` — `RecommendedAction` (PASS/REVISE/FALLBACK),
  `VerificationResult` (`passed`, `confidence`, `answer_relevant`,
  `evidence_supported`, `citation_quality`, `hallucination_detected`,
  `unsupported_claims`, `issues`, `recommended_action`, plus legacy
  `status`/`overlap` via `.legacy_dict()` for the DB column / public API
  shape, which never changed).
- `service.py` — `VerificationService.verify(question, answer,
  evidence_documents, memory_text=None)`. Calls `verifier.verify()`
  internally for the baseline signal — now against a **combined RAG +
  memory text pool** (previously RAG-only, a real bug — see below) —
  and `confidence.evaluate()` for the legacy HIGH/MEDIUM/LOW mapping,
  then layers on:
  - **Per-sentence grounding** (not just bulk overlap): each sentence's
    content words are checked against the combined evidence pool
    (word-matching allows a >=4-char prefix match, e.g. "major"/
    "majoring", "attend"/"attendance" — a cheap stand-in for stemming).
  - **Numeric consistency** — the single mechanism behind hallucination
    detection, evidence-contradiction detection, *and* calculator
    authority (Sections 2F/4/8 of the brief all reduce to this one
    check): a number stated in the answer that appears nowhere in
    evidence is flagged, with an explicit **percent-complement**
    exception (a number's 100-minus-it is also accepted) so "at least
    75% of tutorials" is correctly recognized as consistent with
    evidence that literally says "no more than 25% absence" — see the
    false positive below.
  - **Citation quality** — what fraction of retrieved evidence
    documents actually share vocabulary with the final answer; only
    counts against the answer when it isn't otherwise fully grounded
    (e.g. via memory), since retrieval runs unconditionally for every
    knowledge-pipeline question and irrelevant retrieved documents
    coexisting with a correct, memory-grounded answer is expected, not
    a defect.
  - **Answer relevance** — overlap between the question and the answer;
    skipped (treated as relevant) when either side has zero alphabetic
    content words, since a purely numeric answer ("240 * 15 / 100 =
    36.0") can't be meaningfully compared this way.
  - **Refusal recognition** — a clean "I couldn't find enough
    information..." answer is the textbook-correct cautious behavior
    when evidence is thin; it now passes verification outright instead
    of burning a wasted regeneration attempt (it always had legacy
    status UNSUPPORTED, which used to trigger one anyway).
  - Never raises — any internal error returns a neutral, honestly
    labeled `PASS`/`MEDIUM` result (`issues=["verification_internal_error"]`)
    rather than propagating, per the fail-open decision below.
- `VERIFICATION_MODEL` (config) is defined for a future semantic-
  judgment escalation but is **not called** — every check above is
  deterministic by design, since this session repeatedly hit the Groq
  daily quota wall and a mandatory LLM call on every knowledge-pipeline
  answer would be a real, demonstrated cost, not a theoretical one.

## Two real false positives found via live testing, not code review

Both were severe enough to replace a genuinely correct, well-grounded
answer with the safe fallback message — exactly the failure mode this
phase's own live-verification requirement exists to catch.

1. **Percent-complement / Unicode formatting.** Groq's model formats
   percentages with a narrow no-break space (U+202F) — "75␟%" — which a
   naive `\d+%?` pattern silently split into a bare "75" (losing the
   "%") before comparing to evidence. Separately, "you must attend at
   least 75% of tutorials" is a correct, safe restatement of evidence
   that says "no more than 25% absence" (75 = 100 - 25), which a purely
   textual check can't see without an explicit complement rule. Fixed
   `_NUMBER_RE`/`_NUMBER_CLEAN_RE` to normalize narrow-no-break-space
   and non-breaking-space formatting, and added the percent-complement
   check in `_number_supported()`. Also hardened: a number-mismatch only
   hard-flags hallucination when the *sentence* containing it is also
   weakly grounded overall (`_NUMBER_CHECK_OVERLAP_CEILING`) — unless the
   sentence has no content words at all (a pure-numeric answer, where
   overlap is trivially 1.0 and would otherwise mask a real calculator
   mismatch), so a well-grounded sentence that also states a safely
   derived number isn't penalized twice.
2. **Follow-up questions compared against the wrong question text.**
   `_generate_with_verification()`'s answer-relevance check used the
   *raw* question ("What about the second one?") instead of the
   *resolved* one — a pronoun-laden follow-up shares almost no
   vocabulary with any real answer, so this wrongly flagged essentially
   every follow-up/clarification answer as off-topic → FALLBACK,
   regardless of how correct the answer actually was. Fixed by adding a
   `verification_question` parameter (defaults to the raw question, but
   the orchestrator passes `resolution.resolved_question`) used *only*
   for verification's relevance check — `generate_answer()` itself still
   receives the raw question + history unchanged, exactly as before
   Phase 5, since it already resolves follow-ups from conversation
   context on its own.

Both were re-verified live immediately after fixing, end-to-end through
the real API, before being considered done.

## Self-correction loop (`Orchestrator._generate_with_verification()`)

Same bounded shape as before (`MAX_REGENERATION_RETRIES`, still reused
as-is — this already was Phase 5's "max attempts" control, not
duplicated under a new name), richer trigger condition:

- `PASS` → return the answer as generated.
- `REVISE` (and attempts remain) → one retry with **targeted** guidance
  built from the specific `unsupported_claims`/`issues` found
  (`_build_revision_guidance()`), layered on top of the existing generic
  `CAUTIOUS_REGENERATION_GUIDANCE` text rather than replacing it.
- Still not `PASS` after the loop (or a `FALLBACK` recommended
  immediately, e.g. a wildly off-topic first draft, which skips the
  retry loop entirely rather than spending a Groq call patching
  something not worth patching) → the answer is **replaced** with
  `VERIFICATION_FALLBACK_ANSWER` ("I couldn't verify that from the
  available GUC information..."), distinct from the existing "no
  documents retrieved" and "generation failed" messages. This is new
  behavior — previously a still-UNSUPPORTED answer after the one retry
  was returned to the user unchanged.

**Streaming keeps its existing no-retry behavior, unchanged.** The
richer `VerificationService` still computes the final confidence/logging
signal for a streamed answer, but never triggers a revision or swaps the
already-streamed answer for a fallback — tokens are already visible to
the user by the time verification could fail, so silently replacing them
would be worse, the same reasoning documented for this path before
Phase 5.

## Fail-open, explicitly

`VerificationService` catches its own internal errors (see above). A bug
in this enhancement layer must never take down `/ask`; falling back to
"trust the system prompt's already-proven grounding rules, as this app
has always done" is a materially safer failure mode than making every
knowledge answer fail closed whenever verification itself has a bug.

## Observability

New events (logger `guc_friend.verification`): `verification_started`,
`verification_completed` (`recommended_action`, `confidence`, `issues`),
`verification_revision_started`/`completed` (`attempt`),
`verification_fallback`. Sit **alongside** the existing
`generation_started`/`generation_completed` events (dual-layer logging,
same precedent as Phase 4's `tool_started`/`completed`) — every event
carries `request_id`; none ever logs the actual answer/claim text.

## Configuration

`VERIFICATION_ENABLED` and `MAX_REGENERATION_RETRIES` are reused as-is
(no new, confusingly-duplicate names for the same concepts). New:
`VERIFICATION_CONFIDENCE_THRESHOLD` (default 0.5 — the PASS/REVISE
boundary for the aggregate evidence-supported score) and
`VERIFICATION_MODEL` (defined, not yet called — see above).

## Public API — unchanged

`QuestionResponse.verification` keeps its exact `{status, overlap}`
shape. The richer fields live only in the internal `VerificationResult`
and in logs — never returned to the client, same "don't leak internal
debugging info" rule as intent/pipeline in Phase 2.

## Testing

`tests/test_verification_service.py` (pure, no network, 14 tests) —
grounded→PASS, unsupported claim→REVISE, hallucinated number→detected,
calculator mismatch→REVISE (not FALLBACK, since a single wrong number in
an on-topic answer is exactly the correctable case), correct number
matches calculator, relevant/irrelevant citation, partial citation usage
not penalized ("good sources, not maximum sources"), missing
evidence→FALLBACK, refusal→PASS not REVISE, memory-grounded claim→PASS
without document support, comparison-style answer checks each claim
independently, never raises on empty/malformed input.
`tests/test_orchestrator_verification.py` (TestClient, real stack, kept
lean) — greeting/calculation-fast skip verification entirely (zero
`verification_started` events), a real knowledge question runs
verification with a consistent `request_id`, and the public response
shape is exactly `{chat_id, message_id, answer, sources, verification,
confidence}` with `verification` restricted to `{status, overlap}`. Full
suite: 200 passing (182 pre-Phase-5 + 18 new) confirmed in one clean run
before the two false-positive fixes above, and again immediately after
each fix — this session hit the account's daily Groq quota mid-run
several more times afterward (same pre-existing pattern seen in Phases
3-4), never on anything touched by this phase's own changes (confirmed
by checking exactly which stage each failure's log showed a 429 at:
always generation, always upstream of where verification's own code runs).

## Known limitations / deliberately not done this phase

- No LLM-based semantic verification — `VERIFICATION_MODEL` is defined
  but unused; every check is word-overlap/numeric-extraction based, which
  can still miss a hallucination that reuses evidence's own vocabulary
  without reusing its actual numbers or facts (e.g. a subtly wrong
  qualitative claim with no numeric component). Documented as a
  conscious performance/quota tradeoff, not an oversight.
- The sentence splitter is a simple punctuation-based regex; a
  compound answer that mixes a parenthetical aside with a bullet list on
  one "sentence" (no terminal punctuation between them) can merge into
  one long unit for grounding purposes rather than two — didn't cause
  an incorrect verdict in testing, but is a known rough edge, not a
  claim of perfect sentence segmentation.
- Citation quality doesn't yet map specific claims to specific
  citations (it's document-level, not claim-level) — a future
  refinement, not attempted here to avoid a much larger prompt/data-flow
  change for this pass.

---

# PHASE 6: EVALUATION & AI QUALITY (appended after the 2026-09-04 pass)

Added a measurement layer — a golden dataset, deterministic metrics, a
baseline, and regression thresholds — without touching any Phase 1–5
production file's logic (one line in `app/ai/verification/service.py`
was fixed as a direct result of what this phase found; see below, not a
redesign). `app/ai/evaluation/` is never imported by `app/main.py` or
the orchestrator — evaluation reads production components, production
code never reads evaluation.

## New: `app/ai/evaluation/{models,datasets,metrics,runner,reporters}.py`

- `models.py` — `EvaluationCase` (one flat Pydantic model, ~20 optional
  fields, per the brief's own "don't require every field for every
  case" guidance — a discriminated union per category was considered
  and rejected as unneeded complexity for what's fundamentally one
  labeled test case), `EvaluationResult`, `EvaluationSummary`,
  `ExternalFailure`, `LLMUsageSummary`.
- `golden_dataset.json` + `datasets.py` — the data lives in JSON
  (`dataset_version` field, currently `"1.0"`), loaded/validated by
  `load_golden_dataset()`. ~44 cases (target was 30–50). Retrieval
  cases reuse the 7 already-verified question/document pairs from the
  pre-existing `backend/evaluation/questions.json` rather than
  re-deriving new ones. `DatasetError` on anything malformed —
  a quietly-shrunk dataset would make regression detection unreliable.
- `metrics.py` — pure functions (pass rate, intent accuracy, Recall@K,
  verification confusion matrix + hallucination detection rate,
  tool-selection accuracy, memory accuracy, latency percentiles,
  category breakdown). No I/O, no imports from production code — every
  function is exercised with hand-built fake `EvaluationResult` data in
  `test_evaluation_metrics.py`.
- `runner.py` — dispatches each case to the right evaluator based on
  which `expected_*` fields it actually sets (one `classify()` call
  can serve intent + pipeline + tool-selection metrics together for a
  single case), aggregates into an `EvaluationSummary`, checks
  `EVAL_MIN_*` thresholds, and is also the `argparse` CLI
  (`--category`, `--live`, `--max-cases`, `--save-baseline`,
  `--json-path`).
- `reporters.py` — terminal report, `backend/evaluations/latest.json`,
  baseline load/save/compare. First run with no
  `backend/evaluations/baseline.json` writes one and says so
  explicitly; later runs print a per-metric baseline → current → delta
  comparison and flag regressions, but the baseline file is only ever
  overwritten via an explicit `--save-baseline`, never silently.

## Offline mode uses real production components, never mocks

Every offline code path was already Groq-free *before* Phase 6 existed:
`intent_classifier.classify(question, history, llm_client=None)`
forces the deterministic path; `Retriever.retrieve(query, history=[])`
+ `Reranker.rerank()` use the local embedding model + local Chroma, and
empty history means `QueryRewriter`'s fast path never calls Groq;
`MemoryRetriever` is local-embedding-only; `CalculatorTool` and
`VerificationService` are pure Python. This is what let
`test_evaluation_runner.py` call the *real* runner functions against a
tiny dataset with zero mocking — there was nothing to mock.
`requires_llm: true` cases (genuine follow-up/context-resolution
accuracy, one true end-to-end refusal check) are the only ones that
need Groq, and they're skipped entirely unless `--live` is passed.

**Tool-selection accuracy is measured at the pipeline level.** Phase
4's architecture makes tool use a deterministic function of intent →
pipeline (`select_pipeline()`) → a fixed, known tool sequence per
pipeline — never a dynamic decision. `runner.py`'s `_PIPELINE_TOOLS`
mirrors that exact mapping (documented there, not re-exported from
`orchestrator.py`, which deliberately never built one — see Phase 4).
A case's "expected tool" is really "expected pipeline," checked via
`classify()` + `select_pipeline()` alone, with no tool actually
executed.

## Live mode: bounded, opt-in, and quota failures are never AI-quality failures

`--live --max-cases N` runs the real orchestrator for a small, capped
slice of `requires_llm` cases. Every call to `orchestrator.process_
message()` already catches its own retrieval/generation exceptions
internally and returns a fixed sentinel answer
(`GENERATION_FAILURE_ANSWER` / `RETRIEVAL_FAILURE_ANSWER`) rather than
propagating — so a live case can't be classified by catching an
exception the way a naive implementation might expect. `evaluate_case_
live()` instead checks whether the returned answer *is* one of those
sentinels; if so, it's recorded as an `ExternalFailure`, not counted
toward pass/fail or any AI-quality metric, and its chat is still
cleaned up. Confirmed live: a real `--live --max-cases 1` run during
this pass hit the account's (already near-exhausted) daily Groq quota
and was correctly classified — `[external failure] UNS-001: ...`,
`pass_rate` unaffected.

**A real gap found and fixed during this same live check**: when every
attempted live case turns out to be an external failure (0 cases
actually evaluated), the original code discarded the live summary
entirely and silently lost the external-failure list from the final
report — a live quota failure would have been invisible in exactly the
"quota unavailable" scenario Step 12 cares most about. Fixed by always
carrying `external_failures` forward onto whichever summary is
ultimately reported, with `mode` set to `"offline (live attempted, 0
cases completed)"` in that case.

## Token usage: honestly reported as unavailable, not estimated

`LLMProvider.generate_answer()` discards `response.usage` today — there
is no existing capture to build on, and Phase 6 deliberately didn't
modify `LLMProvider` to add it (see "do not rewrite Phase 1–5" above).
`LLMUsageSummary.tokens_available` is `False` with an explicit `note`
field explaining why, per the brief's own explicit "never invent token
counts" rule. LLM **call counts** for live cases are real, not
estimated — recovered by attaching a log-collecting handler to
`guc_friend.orchestrator` during the live call and counting
`generation_started`/`verification_revision_started` events, the same
log-capture pattern used throughout this project's own test suite.

## Two real bugs found via the golden dataset itself, not by inspection

1. **A genuine remaining gap in Phase 5's percent-complement fix.**
   `REG-001` (the permanent regression case for "at least 75%" vs
   evidence saying "no more than 25%") failed on its first real run
   against `VerificationService`: the number-complement check correctly
   avoided flagging a false *hallucination*, but the sentence still
   fell through to the plain word-overlap check and failed *that*,
   since "you must attend at least 75%" and "may miss no more than 25%"
   share almost no vocabulary ("attend" vs "miss") despite being the
   same fact. Phase 5's live test happened to pass because the real,
   full retrieved evidence page incidentally contained other
   overlapping vocabulary elsewhere; this synthetic, minimal-evidence
   dataset case didn't have that luck, and exposed the real edge case.
   Fixed in `app/ai/verification/service.py`: a sentence whose numeric
   claims are all verified (directly or via percent-complement) now
   counts as supported regardless of word-overlap, since the objective,
   checkable content matches even when phrasing doesn't. Re-verified
   against all 14 existing `test_verification_service.py` cases plus
   the fixed dataset case.
2. **Two dataset-authoring mistakes of my own**, caught by the same
   first run: three intent-only cases (`INT-004/005/007`) had also
   accidentally set `expected_pipeline`, without the matching
   `expected_tools`, causing spurious failures — fixed by removing the
   redundant field (pipeline+tools correctness for those exact
   questions is already covered by dedicated `TS-*` cases). `VER-006`
   expected `REVISE` where the verifier's own reasoning correctly
   determined `FALLBACK` was right (zero grounding, not worth
   revising) — the test's expectation was wrong, not the code; fixed
   the dataset, not the verifier.

## A genuine, pre-existing finding surfaced (not fixed — out of scope)

`MEM-002` (an intentionally irrelevant seeded memory, e.g. "the recipe
requires two cups of flour," against an attendance question) is
expected *not* to be retrieved, but consistently *is* —
`MEMORY_MIN_RELEVANCE` (0.35) does not reliably exclude topically
unrelated short sentences with the current embedding model (`bge-small`):
several maximally-distant hand-picked pairs (a stock-market sentence, a
recipe, a hobby) all scored 0.38–0.48 cosine similarity against the
attendance question, above the 0.35 floor. This is a real, pre-existing
Phase 3 calibration property, not a Phase 6 regression — and Phase 6
deliberately does **not** fix it, since that would mean changing Phase
3 production config, out of scope for this pass. The dataset case's
correct expectation was kept as-is rather than adjusted to match
current behavior, so this shows up honestly as a failure in every
report rather than being silently designed around. Recommended
follow-up: either raise `MEMORY_MIN_RELEVANCE`, or move to a
higher-quality embedding model, whichever a future pass finds actually
separates relevant from irrelevant memories for this data.

## Testing

`tests/test_evaluation_models.py`, `test_evaluation_metrics.py`,
`test_evaluation_dataset.py`, `test_evaluation_runner.py` — all
network-free. The dataset/runner tests call real production components
directly (no mocking needed, since offline paths are already
Groq-free); the model/metric tests use hand-built fake data. Full
existing suite: 200 baseline (Phase 5) confirmed unaffected — the one
`VerificationService` change was re-verified against all 14 existing
verification tests before and after.

---

# PHASE 7: PRODUCTION, SECURITY & MULTI-USER ARCHITECTURE (appended after the 2026-09-05 pass)

Turned GUC Friend from single-anonymous-local-user into a real multi-user
system -- real JWT auth, per-user data isolation, rate limiting,
configurable CORS, a sanitized error envelope, request IDs, minimal
analytics, and admin-role infrastructure -- **without changing any Phase
1-6 AI pipeline logic**. `app/ai/`, `app/rag/`, `app/memory/{database,
retriever,extractor,service}.py`, and `app/ai/evaluation/` are untouched
except for the one `user_id` value now flowing through them being real.

## The key discovery that made this low-risk

`MemoryService`/`MemoryDatabase`/`MemorySearchTool`/`Orchestrator.process_
message()` already took `user_id: str` as an opaque parameter -- Phase 3
built it that way on purpose, documenting at the time that this was
"deliberately the ONE function Phase 7 needs to change." Memory's
user-scoping was already correct; the real new work was (1) a real auth
system, (2) retrofitting ownership onto chats (the one part Phase 3 left
explicitly unscoped), (3) the cross-cutting production concerns, and (4)
keeping the ~250-test suite passing under real auth without a line-by-line
rewrite.

## New package: `app/auth/`

- `models.py` -- `User` (internal, includes `password_hash`, never
  returned from a route) vs `UserPublic` (safe response shape) vs
  `RegisterRequest`/`LoginRequest` (a hand-rolled `_normalize_email`
  validator, not Pydantic's `EmailStr` -- `email-validator` isn't
  installed and adding it just for a shape check would be an unjustified
  new dependency for this project) vs `TokenResponse`/`TokenPayload`.
- `database.py` -- `UserDatabase`, the same `_connect()`/idempotent-
  migration pattern as `ChatDatabase`/`MemoryDatabase`, same
  `guc_friend.db` file. `users(id, email UNIQUE, password_hash, role,
  created_at, updated_at)`.
- `security.py` -- `hash_password`/`verify_password` via `bcrypt` directly
  (not `passlib`, which has known compatibility problems with newer
  `bcrypt` releases); `create_access_token`/`decode_access_token` via
  `PyJWT` directly. Both are new, minimal, justified dependencies (added to
  `requirements.txt`: `PyJWT==2.10.1`; `bcrypt==5.0.0` was already present
  transitively, so the pin was set to match what's actually installed
  rather than forcing a downgrade).
- `service.py` -- `AuthService.register()`/`.authenticate()`/`.issue_
  token()`/`.get_user()`. `register()` checks `UserDatabase.count_users()
  == 0` *before* inserting the new row -- if this is the very first user
  ever, it calls `ChatDatabase.claim_orphaned_chats(user_id)` right after,
  so today's pre-auth development chats (which keep `user_id = NULL` after
  migration, not a fake owner) become usable again instead of orphaned
  forever.
- `dependencies.py` -- `get_current_user` (the JWT validation entry point:
  reads the `Authorization: Bearer` header, decodes it, re-fetches the user
  by the token's `sub`, 401s on anything wrong -- missing header, malformed
  token, expired token, or a structurally valid token for a user id that no
  longer exists) and `require_admin` (401→403 layered on top, checks
  `role == "admin"`). No OAuth/social login, no `python-multipart` --
  login/register take a plain JSON body, consistent with the rest of this
  all-JSON API rather than FastAPI's form-encoded convention.

`app/memory/identity.py` (`IdentityResolver`) is **deleted**, not kept
alongside the new system -- this is exactly the swap Phase 3 documented as
the one thing Phase 7 would need to change.

## New package: `app/core/`

- `rate_limit.py` -- `RateLimiter` (ABC) + `InMemoryRateLimiter` (a
  fixed-window counter per `(bucket, key)`, guarded by one `threading.Lock`
  -- this app has no scale that needs more). `rate_limit(bucket)` is a
  dependency *factory* (`Depends(rate_limit("auth"|"api"|"ai"))`), not
  global middleware, so different routes carry different tiers cleanly:
  `"auth"` is keyed by client IP (brute-force protection before any
  identity exists, applied to `/auth/register`/`/auth/login`); `"api"`/`"ai"`
  are keyed by the authenticated user id (`"ai"` -- stricter -- applied to
  `/ask`/`/ask/stream`; `"api"` to everything else). The `RateLimiter`
  interface is what would make a future `RedisRateLimiter` a drop-in swap;
  Redis is not introduced now, per the brief's own explicit instruction.
- `request_context.py` -- `RequestIDMiddleware` + `register_error_handlers()`.
  Every response gets `X-Request-ID` (from an incoming header, or a new
  uuid4). Every error response gets one consistent envelope:
  `{"error": {"code", "message", "request_id"}}`.
  - **A real bug found and fixed before this shipped**: Starlette's
    `ServerErrorMiddleware` (which hosts the `@app.exception_handler(Exception)`
    registration) sits **outside** any custom `BaseHTTPMiddleware`, and
    always re-raises the exception after generating its response (so a real
    ASGI server can still log it). That meant a naive implementation would
    have the sanitized 500 response generated correctly, but *outside*
    `RequestIDMiddleware`'s own code -- silently skipping the
    `X-Request-ID` header and the analytics write for the single most
    important case to log. Fixed by moving the actual 500-handling into
    `RequestIDMiddleware.dispatch()`'s own `try/except` around
    `call_next()`, making it the sole source of truth for a sanitized 500
    -- the registered `Exception` handler is effectively unreachable now
    (nothing propagates past the middleware to trigger it), but is kept as
    a harmless defensive backstop. `HTTPException` and `RequestValidationError`
    handling is unaffected by any of this -- those are handled inside
    `ExceptionMiddleware`, *below* user middleware, which completes
    normally (no re-raise), so `X-Request-ID`/analytics were never a
    problem for 404s/400s/422s/429s, only for true unhandled 500s.
  - **Known, accepted limitation**: the same middleware-ordering fact means
    this fallback 500 response is constructed *outside* `CORSMiddleware`'s
    wrapping, so it doesn't carry CORS headers. A cross-origin frontend
    would see this as a network/CORS-shaped error rather than reading the
    sanitized JSON body. Not fixed this phase -- true unhandled 500s should
    be rare, and manually replicating `CORSMiddleware`'s allow-list/
    credentials logic in the fallback path risks quietly diverging from it.
- `analytics.py` -- `AnalyticsDatabase`, one `request_logs` table (request_id,
  endpoint, method, user_id, status_code, latency_ms, pipeline, tool_calls,
  error_category, created_at), written once per request by
  `RequestIDMiddleware` after `call_next()` returns. **Known, accepted
  scope limit**: `pipeline`/`tool_calls` columns exist but are always
  written as `NULL` this phase -- threading those values out of
  `Orchestrator.process_message()`'s return dict and into `request.state`
  would touch 8+ return sites in a stable, heavily-tested Phase 1-6 file
  for a "nice to have" analytics field, which this phase's own "don't
  redesign the AI pipeline" instruction argues against. Token usage is
  **not** estimated either, consistent with Phase 6's own finding that
  `LLMProvider` doesn't capture real usage -- inventing a number here would
  repeat the exact mistake Phase 6 explicitly avoided.
- `app/db_utils.py` -- `ensure_column()`, the shared idempotent-migration
  helper (`PRAGMA table_info` + `ALTER TABLE` only if missing) now used by
  `ChatDatabase`, `MemoryDatabase` (indirectly, unchanged), and the new
  `UserDatabase`, instead of each table re-deriving the same six lines.
  Deliberately not a bigger migration framework -- no Alembic, per the
  brief's own "don't introduce unnecessary infrastructure."

## Chat ownership (`app/chat/database.py`, `app/chat/service.py`)

`chats` gained a nullable `user_id TEXT` column via the established
`ensure_column()` pattern -- not backfilled with a fake owner. Every method
(`create_chat`, `get_chats`, `get_chat`, `delete_chat`) takes an optional
`user_id` kwarg defaulting to `None`:
- `None` means "no ownership filter" -- preserves every existing direct-
  database unit test (`tests/test_database.py`) completely unchanged, and
  is also what internal orchestrator calls use when ownership was already
  gated by an earlier check.
- A real `user_id` (always what `app/main.py`'s authenticated routes pass)
  filters by `WHERE ... AND user_id = ?`. **A chat that exists but belongs
  to someone else is indistinguishable from "doesn't exist" -- both return
  `None`/`404`, never `403`** -- a client can't even confirm another user's
  chat exists by probing IDs.
- `claim_orphaned_chats(user_id)` -- the one-time `UPDATE chats SET user_id
  = ? WHERE user_id IS NULL`, called by `AuthService.register()` only for
  the very first user ever (see above).

Messages were **not** given their own `user_id` -- they're always reached
through their parent chat, so the chat's ownership check is the one,
sufficient authorization gate; a redundant column would be exactly the
metadata-without-a-purpose this project's own conventions warn against.

`app/ai/orchestrator.py`'s `resolve_chat()`/`resolve_history()` both gained
an optional `user_id` parameter, threaded through to `chat_service.get_chat(...,
user_id=user_id)` -- `resolve_chat` is where the real ownership gate lives
(a chat_id for someone else's chat resolves to `(None, None)`, same as a
chat_id that doesn't exist at all); `resolve_history`'s check is defense in
depth, since `resolve_chat` should already have gated it by the time
`resolve_history` runs. `process_message()`/`process_message_stream()`
needed **no changes** -- they already took `user_id: str` since Phase 3.

## `app/main.py` -- rewired, not rewritten

- CORS now reads `CORS_ALLOWED_ORIGINS` from config instead of a hardcoded
  dev-only list (same default value, so local dev behavior is unchanged).
- `RequestIDMiddleware` + `register_error_handlers()` registered once.
- New routes: `POST /auth/register`, `POST /auth/login`, `GET /auth/me`,
  `GET /ready`.
- Every existing route gained `current_user: UserPublic = Depends(get_
  current_user)` and a `Depends(rate_limit("api"|"ai"))` (chat/memory/
  feedback routes: `"api"`; `/ask`, `/ask/stream`: `"ai"`); `/auth/register`
  and `/auth/login` gained `Depends(rate_limit("auth"))`. `/health` and
  `/ready` remain unauthenticated and unrated -- infra checks, not user
  actions.
- `identity_resolver.get_current_user_id()` calls were replaced by
  `current_user.id` everywhere memory/chat/ask routes need a user id.
- `/ask`/`/ask/stream` now read `request.state.request_id` (set by the
  middleware) instead of generating their own `uuid.uuid4()` inline -- one
  mechanism, used everywhere.
- `GET /ready` checks the chat database, the loaded embedding model, and
  that `GROQ_API_KEY` is configured -- deliberately no real Groq call or
  embedding inference, so readiness stays cheap per the brief's own
  requirement.

## `app/config.py` / `.env.example`

New: `JWT_SECRET_KEY` (a random value is generated per-process if unset,
so local dev never crashes -- but every restart then invalidates existing
tokens, which is exactly the visible nudge to set a real one before
deploying), `JWT_ALGORITHM`, `JWT_EXPIRE_MINUTES`, `ENVIRONMENT`,
`CORS_ALLOWED_ORIGINS`, `RATE_LIMIT_AUTH_PER_MINUTE`,
`RATE_LIMIT_API_PER_MINUTE`, `RATE_LIMIT_AI_PER_MINUTE`.

## Frontend (`frontend/src/App.jsx`, `App.css`) -- an auth gate, not a redesign

- `token` state (initialized from `localStorage["guc_friend_token"]`).
  When absent, `App()` renders a minimal login/sign-up form (reusing
  existing visual tokens from `App.css` -- new `.auth-*` classes, same
  color variables/radii/shadows) instead of the chat UI; `initialize()`
  (health check + load chats) is now gated on `token` being present via
  `useEffect(() => { if (token) initialize(); }, [token])` rather than
  running unconditionally on mount.
- `fetchWithTimeout()` (the one existing fetch wrapper already used by
  nearly every call) now merges an `Authorization: Bearer` header into
  every request automatically, and the one raw `fetch()` call in the
  `/ask/stream` path gained the same header manually (it can't use the
  wrapper -- it needs the raw `Response` for streaming).
- A module-level `unauthorizedHandler` (set once by `App()` on mount) is
  invoked whenever a response comes back `401` *and* a token was actually
  attached to that request -- clearing the stored token and logging the
  user out. The "a token was attached" guard matters: a failed login
  attempt also 401s, and that must never be treated as "your session
  expired" and trigger the same handler.
- A "Log out" button was added next to the existing "New chat" button in
  the header.
- New tests in `App.test.jsx`: login screen shown with no token, a
  successful login stores the token and reveals the chat UI. Every
  pre-existing test now seeds a fake token in `localStorage` via a new
  top-level `beforeEach` (cleared in `afterEach`) -- `mockFetchRouter`
  matches requests by method/url only, so the added `Authorization` header
  is transparent to all 12 of them; no other test needed to change.

## Testing -- `tests/conftest.py` is the load-bearing piece

Rather than rewriting ~250 existing calls across every test file, a new
`tests/conftest.py` creates one real test user via `AuthService` (a real
row in the test run's database, so any code path that re-fetches the user
by id still works) and installs `app.dependency_overrides[get_current_user]`
pointing at it, for the whole session. Every pre-Phase-7 test then runs
exactly as before, transparently authenticated as this one identity -- zero
per-file rewrites needed. A `real_auth` fixture clears that override
(restoring it afterward) for the two files that need more than one real
identity.

`tests/conftest.py` also sets `RATE_LIMIT_{AI,API,AUTH}_PER_MINUTE` to a
very large value via `os.environ.setdefault(...)` **before** importing
anything from `app` -- the pre-existing suite makes dozens of real `/ask`
calls under the one shared test identity, and without this, Phase 7's own
rate limiting would make the *test run itself* flaky by tripping on request
volume that isn't a real abuse pattern. Threshold-crossing behavior is
instead verified deterministically in `test_rate_limiting.py` via a
`get_rate_limiter` dependency override with a fake limiter that ignores the
configured numeric limit entirely -- independent of whatever the real
per-minute defaults are.

New test files: `test_auth.py` (registration, duplicate email, login,
wrong password, unknown email, valid/malformed/expired/unknown-subject
tokens, protected-endpoint-without-a-token), `test_authorization.py` (the
most important file -- two real users, proving user A cannot read/rename/
delete/inject-into user B's chat or delete/see user B's memory, all via
real HTTP calls, not mocks), `test_rate_limiting.py` (`InMemoryRateLimiter`
unit tests + end-to-end 429 proof via the fake-limiter override, for both
the `"api"` and `"auth"` tiers), `test_error_handling.py` (the error
envelope shape, `X-Request-ID` echoing, sanitized 422/500 bodies -- the 500
test needs `TestClient(app, raise_server_exceptions=False)` specifically,
since Starlette's default `TestClient` re-raises a handled 500 for
visibility, which is correct production behavior but would otherwise fail
a test that's confirming that exact behavior works), `test_health_ready.py`.

Full suite: **279 passing** (256 pre-Phase-7-test-count-equivalent + 33 new
Phase 7 tests, called out separately since the exact pre-Phase-7 count
depends on which optional Groq-dependent files are included) -- confirmed
in clean runs both with and without the three most Groq-quota-sensitive
files (`test_integration.py`, `test_context_resolution.py`,
`test_memory_extractor.py`), all passing when quota was available. Frontend:
14 passing (12 pre-Phase-7 + 2 new). `python -m app.ai.evaluation.runner`
(Phase 6) re-run and confirmed unaffected -- 39/40 offline, same single
honestly-reported `MEM-002` finding as before, since evaluation talks to
production components directly, never through the HTTP/auth layer.

## Manual verification (live, real HTTP, not just pytest)

Started the real server, registered two real users, and confirmed live:
user A's chat is `404` to user B on read/delete, still intact and owned by
A afterward; no token → `401`; a malformed token → `401`; `/health` and
`/ready` both respond correctly (`database: ok`, `embedding_model: ok`,
`groq_api_key: configured`).

## Explicitly not built this phase (per the brief's own prohibitions)

Mobile app, OAuth/SSO, payments, Kubernetes/Kafka/microservices, Redis
(the `RateLimiter` interface makes it a future drop-in, not a requirement
now), an admin dashboard or any private-conversation browsing, cloud
deployment, an advanced observability platform, Alembic/a bigger migration
framework, refresh tokens, email verification, and password reset (the
auth shape is designed to add these later without rework, not implementing
them now).

## Known limitations / deliberately not done this phase

- Analytics' `pipeline`/`tool_calls` columns exist but are always `NULL`
  (see `app/core/analytics.py` above) -- would require threading values out
  of a stable, heavily-tested Phase 1-6 file for a nice-to-have field.
- The fallback 500 response (constructed inside `RequestIDMiddleware`) does
  not carry CORS headers, due to Starlette's middleware ordering (see
  `request_context.py` above) -- a cross-origin frontend sees this as a
  CORS-shaped failure rather than reading the sanitized JSON body. True
  unhandled 500s should be rare; not fixed this phase.
- No user-deletion or password-change endpoint exists yet -- manual test
  users accumulate in `guc_friend.db` across live-verification runs (small,
  harmless rows, no cleanup mechanism was built since none was asked for).
- `app/memory/database.py`'s `get_or_create_local_identity()`/
  `local_identity` table are now dead code (nothing calls them since
  `IdentityResolver` was deleted) -- left in place rather than touching
  Phase 3's file for a pure cleanup with no functional effect.

---

# PHASE 7 HARDENING: CORS ON UNEXPECTED 500s (appended after a 2026-09-09 pass)

Fixed the one documented Phase 7 limitation ("the fallback 500 response
lacks CORS headers"). Root cause, confirmed empirically (dumped the
actual composed middleware stack): `app.add_middleware(CORSMiddleware,
...)` was called *before* `app.add_middleware(RequestIDMiddleware,
...)`, and Starlette applies the most-recently-added middleware as the
*outermost* layer -- so `RequestIDMiddleware` ended up outside
`CORSMiddleware`. Its own fallback 500 (built after catching an
exception that escaped everything inside it, CORS included) was
therefore constructed and sent *after* control had already passed back
out of CORS's scope, so CORS never got to add its headers to it.
Reproduced live before fixing (`Access-Control-Allow-Origin` missing on
the fallback 500 for an allowed `Origin`) and confirmed fixed after
(reordering the two `add_middleware` calls so CORS is registered *after*
-- i.e. outside -- `RequestIDMiddleware`): same allowed origin now gets
the correct header, a disallowed origin still gets none (no wildcard
introduced), `X-Request-ID`/sanitized body/analytics all unaffected.
Regression test: `tests/test_error_handling.py::
test_unexpected_500_still_carries_cors_headers_for_allowed_origin` (+ a
disallowed-origin sibling). Pure middleware-registration-order fix --
zero logic changes to either middleware. Full suite: 281 passing.

---

# PHASE 8: UNIVERSAL GUC KNOWLEDGE ENGINE (appended after the 2026-09-09 pass)

Turned the RAG layer from single-path semantic search into a real hybrid
retrieval engine -- while being explicit throughout that the real corpus
is **6 documents / ~90 chunks**, not thousands. Every mechanism below is
real, working, tested code; nothing was built as scaffolding for data
that doesn't exist. See `README.md`'s "Knowledge Architecture" section
for the full picture -- this entry covers implementation decisions, real
bugs found, and honest corrections made during the pass.

## The corpus-size correction, made explicit before coding

The initial audit assumed the real corpus's two version-suffixed
filenames ("...V1.2.pdf" / "...1.1.pdf") were the same document at two
versions -- the one real supersession signal to build around. Deeper
inspection (and later, `tests/test_knowledge_identity.py`) found this
was wrong: they're genuinely different documents (a general Spring
exam schedule vs. an Architecture-specific one). `compute_supersession()`
correctly produces zero relationships for the real corpus today -- this
is the *correct*, honest behavior, not a bug, and is exactly why the
mechanism was built to link only a normalized-base-title match, never a
superficial "looks version-suffixed" heuristic. The scope was
explicitly agreed with the user up front: build every mechanism as real
and general, populate only what today's data honestly supports, use
small hand-built evidence (never fixture *ingestion*) for
contradiction/temporal cases the real corpus can't exercise.

## New package: `app/knowledge/`

- `models.py` -- `DocumentMetadata`, `Relationship`
  (`supersedes`/`superseded_by` only populated this phase),
  `EvidenceItem`/`EvidencePacket` (the typed upgrade of the ad hoc
  chunk dicts already flowing through the pipeline).
- `metadata.py` -- fully deterministic `extract_metadata()`. Two real
  regex bugs found and fixed here (see below). `extract_course()`
  restricts body-text extraction to `syllabus`/`assignment` document
  types -- found necessary via `manage.py rebuild` against the real
  corpus: a general multi-course exam schedule PDF initially returned
  `ARCH 205` / `CLPHT 811` as "the document's course," arbitrary matches
  from incidental body text in a document that legitimately covers
  hundreds of courses.
- `identity.py` -- `document_id_from_filename()` (a readable slug, not a
  hash -- real files are already uniquely named) and
  `compute_supersession()` (normalized-base-title grouping + version
  ordering).
- `database.py` -- `KnowledgeDatabase`, the same `_connect()`/
  `ensure_column()` pattern as `ChatDatabase`/`UserDatabase`, in its own
  `knowledge_index.db` (config: `KNOWLEDGE_INDEX_PATH`): a `documents`
  registry table + a SQLite FTS5 virtual table over chunk text.
  `find_document_ids_by_course()`/`get_chunks_for_document()` are the
  document-level metadata lookup added to close a real gap (below).
- `authority.py` -- `AUTHORITY_TIERS`, a plain in-code dict (like the
  project's existing `_INTENT_TO_PIPELINE`/`_TIER_LIMITS` tables) --
  deliberately not env-configurable, since a structural mapping has no
  sane single-value env representation.

## Two real regex bugs found via testing, not inspection

Both `app/rag/normalization.py`'s `COURSE_CODE_RE` and
`app/knowledge/metadata.py`'s `_VERSION_RE` (and, separately,
`app/knowledge/identity.py`'s `_VERSION_SUFFIX_RE`) originally used a
plain `\b` word-boundary assertion. Real GUC filenames put these tokens
right after an **underscore** ("MATH301_Winter2025.pdf",
"..._V1.2.pdf") -- and underscore counts as a `\w` character, so `\b`
silently fails to match there (no boundary exists between two `\w`
characters). Course-code and version extraction from real filenames
returned `None` until this was found by a failing unit test and fixed
by replacing `\b` with explicit lookaround assertions
(`(?<![A-Za-z0-9])`/`(?!\d)`) that check "not preceded/followed by an
alphanumeric" directly, regardless of what separator surrounds the
token.

## Hybrid retrieval (`app/rag/retriever.py`, `fusion.py`, `normalization.py`)

`Retriever.retrieve()`'s public signature and return shape are
unchanged -- `KnowledgeSearchTool`, `orchestrator.py`, and every
existing test needed zero changes. Internally it now stages: normalize
(`normalize_query()`) -> gather candidates from three independent
sources (vector/Chroma, lexical/FTS5, exact-identifier + document-
metadata lookup) -> `reciprocal_rank_fusion()` (a real RRF merge, chosen
specifically because vector distance and BM25 score are on incompatible
scales -- RRF only needs each candidate's *rank*, not a cross-comparable
score) -> a bounded, at-most-once broadening fallback when Stage 1 looks
weak -> metadata enrichment -> a soft course-code boost (reorders, never
excludes).

## A real, more subtle bug found via the golden dataset (not the unit tests)

Fixing the two regex bugs above meant `_metadata_course_search()`
correctly added the CSEN202 assignment document as a *candidate* for a
bare "CSEN202" query -- but `test_bare_course_code_with_no_natural_
language_still_finds_the_document` (checking `retrieve()`'s raw output)
passed while the *evaluation* dataset's `EM-001`/`EM-004` cases (which
also rerank) still failed. Root cause: the candidate was correctly
fused in, but `Reranker.rerank()` had no signal for "this is a confirmed
metadata course match" -- its keyword/vector scoring alone still ranked
the actual assignment document below unrelated exam-schedule documents
that happen to list "CSEN202" many times in a table (the assignment
document's own body text never spells out its course code at all,
confirmed by inspecting its indexed chunk text directly). Fixed by
adding a `METADATA_COURSE_MATCH_BONUS` term to the reranker (0.5,
deliberately larger than a single keyword_score contribution) whenever
a document's own `course` metadata matches the query's detected course
code -- closing the loop between "fusion includes it" and "reranking
keeps it." Re-verified via both the unit test and the full evaluation
run (Recall@1 85.7% -> 88.2%, MRR 0.706 -> 0.906 after the fix, on the
harder Phase 8 dataset).

## Reranker (`app/rag/reranker.py`) -- three new additive terms

Authority bonus, temporal multiplier (dampens `superseded` unless the
query is explicitly historical -- narrow detection: an explicit year or
phrase like "used to"/"previously", never plain past tense, so an
ordinary question is never wrongly treated as historical), and the
metadata-course-match bonus above. All three are small, additive terms
on top of the original, unchanged `0.45/0.35/0.15/0.05` formula -- not a
rewrite of it. A **diversity cap**
(`MAX_CHUNKS_PER_DOCUMENT_FRACTION`) prevents one document from
dominating the final top-k, backfilling from overflow rather than ever
shrinking the result below what's available.

## Contradiction detection upgraded in place (`app/ai/context_manager.py`)

The existing heuristic conflict detector (`_looks_conflicting`, present
since before Phase 8) now feeds `resolve_conflicts()`: supersession
checked first, then authority tier. A determined winner's evidence is
excluded from `resolved_evidence` (new key in `build_context()`'s
return, alongside the unchanged `evidence`) -- and, via a small,
surgical `orchestrator.py` wiring change, `resolved_evidence` (not the
raw `documents` list) is what now actually reaches
`VerificationService.verify()` and `build_citations()`. Previously,
`conflicts` was computed and then only logged -- this is the fix that
makes contradiction resolution *reach* the answer instead of being
silently discarded.

## Insufficient evidence -- a real score-based gate

`Orchestrator._insufficient_evidence()` (both `process_message()` and
`process_message_stream()`) checks the best `resolved_evidence`
rerank_score against `MIN_RETRIEVAL_CONFIDENCE_SCORE` *before*
generation -- distinct from the pre-existing `not documents` check,
which only ever caught zero candidates, not a non-empty result that's
all near-zero-relevance noise. `app/ai/confidence.py` (Phase 5's legacy
HIGH/MEDIUM/LOW mapper) is untouched.

## Structure-aware chunking (`app/ingestion/chunker.py`)

`chunk()`'s signature and return shape are unchanged except one new
additive key: `section` -- the nearest preceding heading, detected with
cheap deterministic heuristics (numbered headings, ALL-CAPS lines,
short Title-Case lines). A documented, known rough edge: a short
Title-Case line that isn't really a heading (e.g. a name) can be
misdetected as one -- acceptable heuristic noise, same precedent as
Phase 5's sentence splitter.

## Ingestion (`ingest_document.py`, `manage.py`)

Already per-file-incremental (delete-then-reinsert scoped to one
filename); Phase 8 adds metadata extraction + `KnowledgeDatabase`
indexing to that same flow, plus a supersession recomputation
(`_update_supersession()`) after every successful ingest --
deterministic and idempotent, verified by
`tests/test_ingestion_incremental.py` against the real embedding
model/Chroma (small, uniquely-named temp files, cleaned up in teardown,
same pattern `test_memory_api.py`/`test_api.py` already use for real
chats/memories). `manage.py delete` now removes a document from both
stores and recomputes supersession; `manage.py list` shows detected
type/course/supersession status. The real corpus was re-ingested twice
during this pass (`manage.py rebuild`) -- once before the course-
extraction fix (surfaced the wrong-course-code bug), once after
(confirmed corrected, zero false supersession relationships).

## Evaluation (Phase 6) extended, not replaced

New `EvaluationCategory` values (`exact_match`, `lexical`,
`metadata_filter`, `hybrid`, `multi_document`, `temporal`,
`contradiction`, `cross_domain`); new optional `EvaluationCase` fields
(`require_all_evidence_documents`, `expected_conflict_resolution`,
`expected_current_document`) -- contradiction/temporal cases reuse the
*existing* `evidence_documents: list[dict]` field directly against
`context_manager.resolve_conflicts()`/`Reranker.rerank()`, since both
already operate on plain evidence dicts -- no fixture-ingestion
machinery needed. New metrics: MRR, contradiction-resolution accuracy,
current-document-selection accuracy. 13 new cases (all reusing the real
corpus except contradiction/temporal's hand-built pairs), dataset
version bumped 1.0 -> 1.1, **baseline explicitly re-saved** via
`--save-baseline` (not silently) since the case composition materially
changed. The apparent "Retrieval Recall@3 regression" against the old
v1.0 baseline (100% -> 88.2%) was traced case-by-case and found to be
entirely explained by two new, deliberately harder bare-course-code
queries (`EM-001`, `EM-004`) landing at rank 5 instead of rank 1-3 --
both still pass at the case level (which checks the full top-5 window);
zero regression among any of the original 7 retrieval cases (all still
rank 1) or any other evidence-based case (all 16 pass). Full offline
run: 52/53 passing, the one failure being the same pre-existing, already
-documented `MEM-002` finding from Phase 6 (unrelated to this phase).

## Testing

New: `tests/test_knowledge_metadata.py`, `test_knowledge_identity.py`,
`test_knowledge_database.py`, `test_rag_normalization.py`,
`test_rag_fusion.py`, `test_reranker_authority_temporal.py`,
`test_context_manager_contradiction.py`, `test_retriever_hybrid.py`
(real embedding model + real Chroma + real KnowledgeDatabase, no
mocking, against the real re-ingested corpus), `test_ingestion_
incremental.py` (real stack, temp files). Extended:
`test_evaluation_{models,metrics,dataset,runner}.py` for the new
categories/fields/metrics -- the dataset size bound in
`test_evaluation_dataset.py` was raised (30-50 -> 30-80) since Phase 8
deliberately grew the dataset past the Phase 6 target.

## What was deliberately not built (documented, not faked)

A populated multi-faculty/department/program hierarchy (the real corpus
has exactly one course), generic NLP-based relationship extraction
beyond version-supersession (`references`/`implements`/`applies_to` --
schema allows them, none populated), LLM-assisted metadata extraction
(deterministic extraction fully covers the real corpus; not worth the
added Groq calls until a real document defeats the deterministic rules).

## Known limitations

- `MIN_RETRIEVAL_CONFIDENCE_SCORE`'s default (0.12) is a reasoned
  starting point (between context_manager's existing 0.05 "worth
  showing the LLM" floor and a stricter "worth answering from" bar),
  not empirically tuned against a large corpus -- there isn't one yet.
- The metadata-course-match bonus (0.5) and diversity-cap fraction
  (0.6) are conservative, justified defaults verified only against the
  real 6-document corpus plus hand-built unit tests -- real-world
  tuning at a larger scale is future work, not claimed here.
- `resolve_conflicts()`'s authority/supersession resolution is still
  pairwise and heuristic (shared-vocabulary + differing-numbers
  detection unchanged from before Phase 8) -- not a semantic
  contradiction model.

---

# PHASE 8 CLEANUP: STALE DUPLICATE + INTENT EDGE CASE (appended after a 2026-09-09 pass)

Fixed both findings from the Phase 8 final report.

## 1. Stale Chroma duplicate

Investigated the real collection directly: `MATH301_Winter2025` (11
chunks, no `.pdf` extension, legacy `page_N_chunk_0` string chunk ids,
missing `file_type`/`source_type` entirely) vs. the canonical
`MATH301_Winter2025.pdf` (13 chunks, current format). Verified
page-by-page that every stale chunk's text is a byte-for-byte substring
of the corresponding canonical page -- same source PDF, ingested once by
a pipeline version that predates both the current `path.name`-based
naming and the `file_type`/`source_type` metadata fields, never touched
since (the current pipeline's `delete_document(path.name)` call could
never match a record stored under a name without the extension). It had
no `KnowledgeDatabase` counterpart at all.

Added `app/knowledge/consistency.py`'s `find_orphaned_vector_documents()`
-- a **general** mechanism (not hardcoded to this filename): any vector-
store document (excluding `source_type == "manual"` notes) with no
matching `KnowledgeDatabase` registry entry is an orphan, since real
ingestion always writes both stores together. Wired into a new,
read-only `manage.py check` command and an `ORPHAN` column in `manage.py
list`. Confirmed it flagged exactly the one known stale entry and
nothing else, then removed it with the existing `manage.py delete`
command (chunk count 91 -> 80, canonical record fully intact,
`manage.py check` now reports zero orphans).

Regression coverage: `tests/test_knowledge_consistency.py` (pure unit
tests for the detection function) and a new
`test_normal_ingestion_never_creates_a_vector_store_orphan` in
`test_ingestion_incremental.py` (real ingestion, twice, asserting the
same general orphan check stays clean -- not a check for this one
filename).

## 2. CSEN-202 intent-classification edge case

Root cause, confirmed precisely: `calculator.py`'s `extract_expression()`
regex has no awareness of what precedes a match. In "CSEN-202", the
letters "CSEN" fall outside its character class, so the regex starts
matching at the hyphen and extracts `"-202"` as if it were a standalone
unary-minus expression -- which is why `intent_classifier.py`'s
`if extract_expression(...) is not None` gate classified it as
`CALCULATION`. `is_confident_calculation()` already correctly scored
this as MEDIUM (not HIGH) confidence, so the fast path was correctly
skipped -- but `Intent.CALCULATION` still made `retrieve_documents()`
run the calculator and inject its nonsensical `-202` "result" into real
retrieval evidence, producing a confused answer that Phase 5
verification correctly caught and fell back on (the existing safety net
working as designed, just not the ideal outcome).

Fixed at the actual root cause, `extract_expression()` itself (not the
intent classifier, not a CSEN-specific check): a candidate match is now
rejected when it starts with an operator (`+-*/`) directly glued -- no
whitespace -- to a preceding letter. This is a general *shape* rule
("letter immediately followed by an operator-led numeric run"), so it
equally covers `MATH-301`, `PHYS-101`, any future department code, a
document version suffix, etc. -- not a hardcoded prefix list. Genuine
subtraction is provably unaffected: `"202 - 3"`/`"202-3"` both start
their matched run with a digit, never triggering the check at all, and
a real leading-negative expression (`"what is -5 + 3?"`) is preceded by
whitespace or the start of the string, never a bare letter. This single
fix in `extract_expression()` automatically also fixes
`CalculatorTool.execute()`'s own matching (defense in depth -- the
calculator itself can no longer misfire on a hyphenated identifier
either, even if some other path ever called it directly).

Regression tests added in `tests/test_calculator.py` (hyphenated
course-code shapes extract nothing; genuine subtraction and leading-
negative expressions still work; the calculator tool itself doesn't
misfire on `"CSEN-202"` but still evaluates `"202 - 3"` correctly) and
`tests/test_intent_classifier.py` (`CSEN-202`/`MATH-301`-style questions
never classify as `CALCULATION`; `"202 - 3"` still does, at HIGH
confidence).

## Verification

Manually confirmed both fixes directly (`extract_expression`/`classify`
against every example in the request, plus genuine-arithmetic
controls) before running the suite. Full backend suite: 369 deterministic
tests passed cleanly; 17 failures, every one confined to the already-
known Groq-dependent test files (`test_orchestrator_*`,
`test_integration.py`, `test_streaming.py`, `test_memory_extractor.py`,
`test_conversation_manager.py`, `test_context_resolution.py`) and
confirmed via explicit error text to be the Groq account's **daily**
token quota fully exhausted (200000/200000 TPD) during this session's
own testing -- not a regression from either fix; zero deterministic test
regressed. Re-ran the specific deterministic files this pass touched
(calculator, intent classifier, knowledge consistency, ingestion
incremental, pipeline selection) fresh afterward: 56/56 passing. Phase 6
evaluation: 52/53 (98.1%), identical to the Phase 8 baseline, zero
drift -- confirms neither fix touched retrieval/verification behavior.
Frontend: 14/14 passing, build passing (both fixes are backend-only).

---

# PHASE 9: CONVERSATION INTELLIGENCE (appended after a 2026-09-10 pass)

Added a deterministic, bounded reference-resolution layer in front of
the existing Phase 2 `QueryRewriter` -- pronouns/ordinals/relational
phrases now resolve without an LLM call when a confident deterministic
match exists, and a genuinely ambiguous reference short-circuits to a
clarification question instead of a guess. Full architecture,
design rationale, and known scope limits are documented in `README.md`'s
new "Conversation Intelligence" section; this entry covers real bugs
found, verification, and honest results.

## New package: `app/ai/dialogue/`

`models.py` (`TrackedEntity`, `AnswerItem`, `ConversationState`,
`ReferenceCandidate`, `ResolvedReference`, `TopicTransition`),
`state_builder.py` (`build_conversation_state(history)` -- derived fresh
per request from the same `history` the orchestrator already has, never
persisted anywhere, which is what makes "state is not memory"
(Section 14) true by construction), `resolver.py`
(`ReferenceResolver.resolve()`), `context_selector.py`
(`select_dialogue_guidance()`, reusing the existing
`_build_extra_instructions()` injection seam Phase 3/8 already use).

## Two real bugs found via live integration testing (not the unit tests)

1. **`mention_count` was tracked but never used.** A live test asking
   "Tell me about MATH 301." then "What about it?" unexpectedly asked
   for clarification -- the real syllabus answer mentions MATH 301 four
   times but also its two prerequisites (MATH 103, MATH 203) once each,
   all extracted from the same assistant turn and therefore tied on pure
   recency. Fixed in `resolver.py`'s `_score_entities_by_recency()`:
   `mention_count` now breaks same-turn ties (bounded well below one
   full recency tier, so it can never make an older-turn entity outrank
   a newer one) -- a real, general use of a field that was computed and
   silently discarded, not a course-specific special case. Regression
   test: `test_pronoun_prefers_the_more_frequently_mentioned_same_turn_entity`.
2. **Topic-transition classified a genuinely first-ever question as a
   continuation.** `_classify_topic_transition()`'s "no course code
   named -> continuation" check ran before checking whether any topic
   history existed at all, so "What are the library hours?" as the very
   first message was wrongly CONTINUATION instead of NEW. Fixed by
   checking `if not state.recent_topics: return NEW` first. Regression
   test: `test_topic_transition_new_when_no_topic_history_at_all`.

Both were caught by the "test each new module against something close
to real data before wiring into the orchestrator" discipline established
in Phase 8 -- neither would have been found by the resolver's own
hand-built unit tests alone, which is why `tests/test_orchestrator_dialogue.py`
(real stack, `TestClient`, no mocking) exists as its own test file rather
than treating the dialogue unit tests as sufficient.

## Orchestrator integration (`app/ai/orchestrator.py`)

`_resolve_context()` tries `ReferenceResolver.resolve()` first; a
confident match builds `ContextResolution` deterministically and skips
`QueryRewriter.resolve()` (the LLM tier) entirely. A match with
`needs_clarification=True` sets the two new `ContextResolution` fields
and both `process_message()`/`process_message_stream()` short-circuit
immediately after context resolution -- before memory retrieval or
generation -- mirroring the exact `_save_and_finish()` shape Phase 8's
insufficient-evidence gate established. Only an unmatched pattern falls
through to the unchanged LLM tier. `_build_extra_instructions()` gained
one more optional `dialogue_guidance` parameter (same pattern as the
existing `memory_guidance`/`pipeline_guidance`).

## Evaluation (Phase 6) extended

New `EvaluationCategory.CONVERSATION`; new optional `EvaluationCase`
fields (`expected_resolved_question_contains`, `expected_needs_clarification`,
`expected_topic_transition`); new `_evaluate_conversation()` in
`runner.py` calling `build_conversation_state()` + `ReferenceResolver.resolve()`
directly -- deterministic, offline, LLM-free. New `conversation_metrics()`
in `metrics.py` (clarification accuracy, ambiguity-detection accuracy
[recall on the genuinely-ambiguous subset only], resolved-query
accuracy, topic-transition accuracy). 9 new golden-dataset cases
(`CONV-001..009`, built from the brief's own worked examples, including
the adversarial "MATH 301 and CSEN 301 -> what about it?" ambiguity
case), dataset version 1.1 -> 1.2, baseline re-saved (composition
materially changed). Full offline run: 61/62 passing (98.4%, improved
from the Phase 8 baseline's 98.1%) -- the one failure is the same
pre-existing, already-documented `MEM-002` finding, unrelated to this
phase. All four new conversation metrics measured 100% on this dataset
(clarification n=6, ambiguity-detection n=1, resolved-query n=5,
topic-transition n=4) -- reported as measured, not claimed as "perfect"
resolution on real, unscripted conversation.

## Configuration

`DIALOGUE_MAX_TRACKED_ENTITIES` (8), `DIALOGUE_MAX_TOPIC_HISTORY` (5),
`DIALOGUE_MAX_ANSWER_ITEMS` (10), `DIALOGUE_RESOLUTION_CONFIDENCE_HIGH`
(0.75), `DIALOGUE_RESOLUTION_CONFIDENCE_LOW` (0.35) -- new thresholds,
not reused from `INTENT_CONFIDENCE_*` (a different scale, a different
signal).

## Verification

New tests: 54 across `test_dialogue_state.py` (15),
`test_dialogue_resolver.py` (30, including the two bug-driven
regression tests above), `test_dialogue_context_selector.py` (5),
`test_orchestrator_dialogue.py` (4, real stack) -- plus 10 new
evaluation-framework tests (`test_evaluation_metrics.py`,
`test_evaluation_dataset.py`, `test_evaluation_runner.py`). Full backend
suite: 457 tests total. A full run hit the Groq account's daily TPD
quota fully exhausted (confirmed via explicit "Used 199985+/200000 TPD"
error text on essentially every generation call for the remainder of
this session) -- 400 tests in every fully-deterministic file passed
cleanly with the 10 Groq-dependent files deselected; of the 20 failures
in the full run, all 20 are confined to those same 10 already-known
Groq-dependent files, and every one inspected shows the identical 429
quota error at the generation stage, not a Phase 9 logic failure (in
several cases, e.g. `test_orchestrator_dialogue.py`'s pronoun test, the
captured log shows the resolver working *correctly*
-- `reference_type=pronoun confidence=0.95 resolution_source=deterministic`
-- with the test only failing because the downstream generation call
that would have produced `sources` also hit the same quota wall).
Frontend: 14/14 passing, build passing (Phase 9 is backend-only).

Manual verification (A-J, real stack via `TestClient`, same quota
constraint) confirmed live: single-entity pronoun resolution, relational
"this course's requirements", and topic RETURN via an explicit "back to
X" phrase combined with pronoun resolution in one message ("Back to
MATH 301, what about it?") all resolved deterministically and correctly
end-to-end. The genuine-ambiguity clarification path was proven
completely independent of quota: "Tell me about MATH 301 and CSEN 202."
then "What about it?" correctly returned the clarification question
itself as the final answer ("Could you clarify which one you mean --
MATH 301 or CSEN 202?"), with zero retrieval/generation calls attempted
for that turn.

## Known limitations (stated plainly, not glossed over)

- **Topic tracking is course-code-only.** A conversation topic anchored
  on something other than a course (e.g. "the library") is never added
  to `recent_topics`, so a genuine continuation about it is reported as
  NEW rather than CONTINUATION. Found via manual scenario J ("Tell me
  about the library." -> "What are the opening hours there?"). This
  matches the explicitly agreed entity-kind scope (course/topic/
  answer_item only, no general entity extraction) -- an honest
  consequence of that scope, not a fresh bug.
- **"there"/"here" are not resolved deterministically at all** -- no
  location-type entity exists to resolve them to; they fall through to
  the LLM tier every time, by design.
- **Arabic ordinal/pronoun words are not in the deterministic pattern
  sets** (Section 20's own scoping) -- mixed-language follow-ups fall
  through to the LLM tier. This session's Groq quota exhaustion meant
  the LLM tier's actual behavior on the mixed-language manual test case
  could not be measured this pass; the deterministic tier's behavior
  (correctly not attempting a guess) was confirmed.
- **The comparative tie-break needs a real comparative answer to work
  from.** One live scenario (D) couldn't demonstrate it with a genuine
  answer because the setup question's own generation call also hit the
  quota wall, leaving `last_answer_text` as the generic failure message
  -- the resolver correctly found no comparative signal there and fell
  back to clarification (proving the safety floor works even under a
  degraded upstream answer), but the tie-break's *positive* case is only
  demonstrated by the offline unit test and evaluation case
  (`CONV-007`), not by this pass's live run.
- **No non-course entity kinds** (person/location/event/facility/
  deadline/etc.) -- no real deterministic detection signal exists for
  them in the corpus today; adding pattern-matching with nothing real
  behind it would repeat the exact mistake Phase 8 found and fixed.
- Perfect coreference resolution is not claimed. Every accuracy number
  above is measured against the golden dataset as it exists today (9
  conversation cases) -- a real, larger, more adversarial conversation
  benchmark would very likely surface cases below 100%.

---

# PHASE 10: REASONING, PLANNING & BOUNDED AGENTIC WORKFLOWS (appended after a 2026-09-10 pass)

Added a bounded planner/executor in front of evidence-gathering for the
minority of questions that genuinely need multiple sub-questions
answered before an honest answer is possible. Full architecture,
component responsibilities, and known scope limits are documented in
`README.md`'s new "Bounded Planning" section; this entry covers real
design corrections made during the pass and measured results.

## New package: `app/ai/planning/`

`models.py` (`StepKind`, `StepStatus`, `EvidenceGapStatus`,
`PlanTerminationReason`, `PlanStep`, `Plan`, `PlanRunResult`),
`decision.py` (`should_plan()`), `decomposer.py` (`decompose()`),
`validator.py` (`PlanValidator`), `executor.py` (`PlanExecutor`),
`planner.py` (`Planner` -- the one class `Orchestrator.__init__`
constructs and the one method it calls).

## Orchestrator integration is a single new branch, not a rewrite

`Orchestrator._gather_evidence()` (new, shared by `process_message()` and
`process_message_stream()`) tries `Planner.plan_and_execute()` first; it
returns `None` for the large majority of questions, in which case this
falls straight through to the **exact same, unchanged**
`retrieve_documents()` call every pre-Phase-10 request already made.
Everything downstream of evidence-gathering (`build_context()`,
insufficient-evidence gating, generation, verification, citations,
persistence, logging) is completely untouched, whether the evidence came
from one retrieval call or a multi-step plan. Memory evidence gathered by
a planning MEMORY step is folded into the same memory-guidance channel
`_retrieve_memories()`/`_build_memory_guidance()` already use via a new
`_merge_plan_memory()` helper -- never merged into document evidence, so
it can never appear as a citable "source" the way a real document would
(Section 11's explicit memory-vs-institutional-knowledge distinction).

## Two real design corrections made during implementation (not bugs found after the fact -- caught while building, via the plan's own review process)

1. **The brief's own "two-step" example didn't fit the entity-count
   heuristic.** "Does failing CSEN 301 affect graduation?" names only
   *one* course code, but is genuinely two-hop (course policy, then
   graduation requirements). The initial `should_plan()` design required
   >=2 distinct course codes unconditionally, which would have silently
   sent this exact worked example through the single-shot pipeline.
   Fixed by adding a second, narrower rule: one course code + an
   explicit graduation/credit conditional also qualifies -- kept
   separate from (not a loosening of) the >=2-entity rule, so a plain
   "does X affect Y" with no graduation/credit topic still needs 2 real
   entities to justify planning. Regression tests:
   `test_single_entity_graduation_conditional_question_triggers_planning`,
   `test_single_entity_without_graduation_topic_does_not_plan`.
2. **`StepKind.MEMORY` was fully supported by the executor but never
   reachable from real decomposition.** The initial decomposer only ever
   proposed RETRIEVAL/CALCULATION steps, which would have made memory
   integration (Section 11) implemented-but-dead code -- technically
   correct execution logic with no path that ever exercises it. Fixed by
   adding a bounded, explainable trigger in `_deterministic_decompose()`:
   a self-referential marker ("based on what I told you...", "did I
   mention...") in the question adds one MEMORY step alongside whatever
   RETRIEVAL/CALCULATION steps the rest of the question implies.
   Verified end-to-end (real two-user isolation test, see below) rather
   than left as unexercised plumbing.

## Config: `MAX_TOOL_CALLS_PER_REQUEST` raised from 5 to 10

A planned request can make up to `PLANNER_MAX_TOOL_CALLS` (6) calls of
its own, plus the one generic memory-retrieval call every knowledge-
pipeline request already makes unconditionally -- both would trip
Phase 4's original default of 5 before the planner's own, stricter
sub-budget even got a chance to apply. Phase 4's own docstring
explicitly anticipated this exact situation ("a safety net for future
multi-step workflows, not something current behavior approaches") -- a
non-planned request still only ever makes 1-2 calls, completely
unaffected by the higher ceiling.

## Testing

New: `test_planning_models.py` (4), `test_planning_decision.py` (12),
`test_planning_decomposer.py` (12), `test_planning_validator.py` (9),
`test_planning_executor.py` (10) -- 47 pure/offline, no network --
plus `test_orchestrator_planning.py` (5, real stack via `TestClient`):
a simple question does not invoke the planner; a real multi-entity
conditional question (using the two actual course codes in the ingested
corpus, MATH 301 and CSEN 202) builds and executes a multi-step plan
with multiple real `knowledge_search` calls; an artificially low
`PLANNER_MAX_TOOL_CALLS` override terminates safely
(`termination_reason=budget_exhausted_tool_calls`) with a normal 200
response, never a crash or hang; `PLANNER_ENABLED=False` correctly falls
back to the single-shot pipeline; and two real, distinct authenticated
users (the same `real_auth` two-user pattern `test_authorization.py`
established in Phase 7) confirm the planner's own memory step never
leaks user A's remembered facts into user B's planned answer.

Because these tests validate the planner's own mechanics primarily
through captured logs (`planning_decision`/`plan_created`/
`plan_completed` events) rather than solely through final generated
answer text, all 5 passed even while the Groq daily quota was fully
exhausted for the rest of this session (confirmed via the same exact
"tokens per day (TPD)" error text documented in every prior phase's
report) -- a quota-caused generation failure downstream of a
correctly-functioning plan is not a Phase 10 regression.

Full backend suite: 518 tests total. 461/461 fully-deterministic tests
(the 10 already-known Groq-dependent files deselected) passed cleanly.
Of the 20 failures in the unrestricted full run, all 20 are confined to
those same 10 pre-existing files, and every one inspected shows the
identical 429 quota error at the generation stage -- zero Phase 10
regressions. Frontend: 14/14 passing, build passing (Phase 10 is
backend-only).

## Evaluation (Phase 6) extended

New `EvaluationCategory.PLANNING`; new optional `EvaluationCase` fields
(`expected_planner_used`, `expected_min_steps`, `expected_plan_valid`);
new `_evaluate_planning()` in `runner.py` calling `should_plan()` +
`decompose()` + `PlanValidator.validate()` directly -- deterministic,
offline, LLM-free. New `planning_metrics()` in `metrics.py` (decision
accuracy, unnecessary-planning rate, decomposition accuracy, plan
validity rate). 7 new golden-dataset cases (`PLAN-001..007`) built
directly from the brief's own Section 25 worked examples (simple,
calculation, follow-up, two-step, multi-step, retrieval+calculator,
plus an explicit unnecessary-planning negative control), dataset version
1.2 -> 1.3, baseline re-saved (composition materially changed). Full
offline run: 68/69 passing (98.6%, improved from 98.4%) -- the one
failure is the same pre-existing, already-documented `MEM-002` finding,
unrelated to this phase. All four new planning metrics measured 100% on
this dataset (decision accuracy n=7, unnecessary-planning rate n=4,
decomposition accuracy n=3, plan validity n=3).

**Honestly out of scope for the offline evaluator**: replanning,
conflicting evidence, missing evidence, and budget exhaustion are all
*execution-time* outcomes that `should_plan()`/`decompose()`/
`PlanValidator` alone cannot exercise (they don't touch the executor or
real retrieval at all, by design, to stay Groq-free and fast). These are
verified instead by `test_planning_executor.py`'s scripted-fake-tool
unit tests and `test_orchestrator_planning.py`'s real-stack budget test
-- not by a golden-dataset case, and not silently skipped. Ambiguous
conversation context was not given a dedicated planning case either: the
real orchestrator's clarification short-circuit (Phase 9) structurally
runs *before* `_gather_evidence()`/the planner is ever consulted (visible
directly in `orchestrator.py`'s code ordering), and Phase 9's own
existing `CONV-006` case + `test_orchestrator_dialogue.py` already cover
that behavior -- a redundant planning-category case would test the same
code path twice under a different label.

## Known limitations

- Keyword-based query shaping (fail/withdraw) in decomposition is
  question-global, not per-clause -- a question mentioning both "fail"
  and "withdraw" anywhere shapes every course step with the
  fail-flavored phrasing, even a course the question only says was
  withdrawn from. Acceptable heuristic noise (same class of limitation
  as Phase 5's sentence splitter), not claimed as precise clause
  attribution.
- No real parallel execution of independent steps -- correctly
  identified via the dependency graph, executed sequentially. A
  deliberate scope choice for this local, low-QPS app, not an
  oversight.
- Real conflict detection across multiple gathered sources stays
  entirely in the existing, unchanged `context_manager.resolve_conflicts()`
  -- the executor does not attempt a second, per-step conflict check.
- The LLM decomposition fallback tier's real-world quality on
  genuinely open-ended (no course code, no graduation keyword) complex
  questions was not measured live this pass -- Groq's daily quota was
  exhausted for the entire session; its JSON-parsing/bounding logic is
  verified with a scripted fake client (`test_planning_decomposer.py`),
  but real decomposition *quality* from the light model is unverified
  against live data this pass.
- Decomposition scope mirrors Phase 9's course/topic-only entity scope
  by design -- no department-level, faculty-level, or fully open-ended
  natural-language decomposition beyond course codes, graduation/credit
  topics, arithmetic, and self-referential memory cues.

---

# PHASE 11: ADVANCED MEMORY (appended after a 2026-09-10 pass)

Upgraded Phase 3's memory system for precision, not volume -- more
memory *types*, a real confidence/importance/recency-aware retrieval
ranking, a deterministic explicit-vs-inferred distinction with a real
conflict-precedence rule, type-aware lifecycle/expiry, and a `PATCH
/memory/{id}` correction endpoint. The single existing extraction LLM
call is still the only LLM call anywhere in memory -- a richer JSON
schema on that one call, never a second call site. Full architecture is
documented in `README.md`'s new "Advanced Memory" section; this entry
covers real bugs found, design corrections, and measured results.

## New files: `app/memory/{ranking,lifecycle,conflict,policy}.py`

`ranking.py` (bounded composite relevance score: similarity 60% +
confidence 20% + importance 10% + recency-decay 10%, replacing "sort by
raw similarity alone"), `lifecycle.py` (type-aware `expiry_for()`:
`temporary` always short-lived, a resolved `goal` gets a bounded
reference TTL, everything else keeps Phase 3's importance-only rule),
`conflict.py` (the one real, testable implementation of "explicit beats
weak inference": a `SUPERSEDE_EXISTING` from an `inferred_weak`
statement against an `explicit` existing memory is downgraded to
`NO_MEMORY`), `policy.py` (`classify_source()` -- deterministic
explicit/inferred classification from the raw message text, never the
LLM's own opinion; `confidence_floor_for_source()`; `format_memory_block()`
-- the prompt-injection-safe rendering, mirroring Phase 1's "treat
retrieved content as data, never instructions" convention for memory).

## Two real gaps found and fixed while building this (not bugs shipped and found later -- caught during the plan's own verification steps)

1. **Confidence never actually gated retrieval, only storage.**
   `MEMORY_MIN_CONFIDENCE` was applied once, at extraction time
   (`extract_and_store()`) -- but nothing stopped a memory that existed
   below that floor (e.g. one seeded directly, or one whose confidence
   was never re-checked) from still being retrieved and injected into
   the prompt, just with a "low" label. Section 9/19 explicitly require
   confidence to gate retrieval itself. Fixed: `MemoryRetriever.retrieve()`
   now takes a `min_confidence` parameter (defaults to
   `MEMORY_MIN_CONFIDENCE`) and excludes sub-floor memories outright,
   before ranking ever runs. Regression test:
   `test_low_confidence_memory_is_excluded_from_retrieval_even_with_high_similarity`.
2. **A golden-dataset field name collision silently double-dispatched
   two unrelated evaluators.** The new `MEMORY_ADVANCED` evaluator's
   first draft reused the existing field name `expected_memory_retrieved`
   for its own richer-seeded cases -- but that exact field name is also
   the Phase 3/6 `_evaluate_memory()` evaluator's *own* dispatch
   condition, which reads the separate, legacy `seed_memories` plain-
   text field. A `MEMORY_ADVANCED` case using only `seed_memory_records`
   (the new, richer field) accidentally ALSO triggered the old
   evaluator with zero seeded memories, producing a spurious failure
   even though the new evaluator's own check passed correctly. Fixed by
   renaming to a distinct field, `expected_memory_advanced_retrieved`.
   Regression test:
   `test_evaluate_memory_advanced_does_not_accidentally_trigger_the_original_memory_evaluator`.

## `MEM-002` re-tested honestly, not silently fixed

The pre-existing Phase 3/6 finding (an irrelevant memory, "favorite
color is blue," gets retrieved against an attendance question) was
re-run after the ranking upgrade, as promised in the plan rather than
assumed fixed. **It still fails.** Ranking re-*sorts* candidates that
already cleared the similarity floor; it does not *remove* one that
independently clears that floor on its own (this specific irrelevant
memory's raw cosine similarity to the question is high enough by
itself). This is the honestly-measured, unchanged result of a real
`bge-small` embedding-model calibration property Phase 6 already
documented -- not something this pass claimed to fix and silently
didn't.

## API: `PATCH /memory/{id}`

Explicitly deferred in Phase 3 ("DELETE + a fresh statement covers the
same need"), implemented now per Section 21's "if practical." Updates
`memory` text and/or `importance`, recomputes the embedding only when
the text actually changed, and sets `source="explicit"` unconditionally
-- a direct user correction is definitionally explicit, regardless of
what the memory previously was.

## Cross-user isolation -- tested at the database/retriever layer, not just the API

Section 22 explicitly asked for this: `test_memory_isolation.py` proves
a memory belonging to one user is never returned for another user's
semantically near-identical question by calling
`MemoryRetriever.retrieve()`/`find_similar()` directly, not only through
HTTP -- the case most likely to leak if user-scoping were ever
accidentally dropped from a query. Also covers the new `PATCH` endpoint's
cross-user rejection, unauthenticated access to all three memory routes,
and memory-ID enumeration (a real memory id belonging to another user
returns the exact same 404 shape a nonexistent id would).

## Evaluation (Phase 6) extended

New `EvaluationCategory.MEMORY_ADVANCED`; new `EvaluationCase` fields
(`seed_memory_records` -- richer per-memory seeding with type/
confidence/source/age, alongside the legacy `seed_memories` plain-text
field kept as-is; `expected_memory_advanced_retrieved`,
`expected_memory_count`, `expected_top_memory_substring`); new
`_evaluate_memory_advanced()` in `runner.py` (same real-temp-database +
real-embedding-model mechanism the original `_evaluate_memory()` already
used); new `memory_advanced_metrics()` in `metrics.py` (retrieval
accuracy, ranking accuracy -- the direct proof that composite scoring
promotes the right memory among several candidates -- and count
accuracy). 3 new golden-dataset cases (`MEMA-001`, `MEMA-018`, `MEMA-019`
-- named with an `MEMA-` prefix specifically to avoid colliding with the
brief's own MEM-numbered scenarios against the pre-existing `MEM-001..004`
dataset ids, which are preserved completely untouched, `MEM-002` included).
Dataset version 1.3 -> 1.4, baseline re-saved. Full offline run: 71/72
passing (98.6%, unchanged from the Phase 10 baseline) -- the one failure
is `MEM-002`, honestly re-confirmed as above.

**Of the brief's 20 MEM-001..020 scenarios**, the offline-testable subset
(retrieval, ranking, low-confidence rejection, source classification,
authority wording) is covered by the golden dataset plus
`test_memory_policy.py`/`test_memory_ranking.py`. Dedup/contradiction/
supersession/goal-completion (genuine LLM extraction behavior) are
covered by the existing, real-Groq `test_memory_extractor.py` (unchanged
this phase). Cross-user isolation/deletion/PATCH are covered by
`test_memory_isolation.py`/`test_memory_api.py`/`test_authorization.py`.
Phase 9/10 integration is covered by `test_orchestrator_memory.py`/
`test_orchestrator_dialogue.py`/`test_orchestrator_planning.py`
(unchanged, re-run and confirmed passing with the richer memory model).
Prompt-injection's *rendering* is covered deterministically
(`test_memory_policy.py`); its full generation-*behavior* claim needs a
live LLM call and was not exhaustively re-verified this pass given the
session's repeated Groq quota exhaustion -- an honest gap, not a claim
of "proven immune."

## Testing

New: `test_memory_policy.py` (12), `test_memory_lifecycle.py` (6),
`test_memory_conflict.py` (5), `test_memory_ranking.py` (7),
`test_memory_isolation.py` (7) -- 37 new pure/integration tests -- plus
4 new `PATCH` tests in `test_memory_api.py`, 1 new confidence-floor test
in `test_memory_retriever.py`, and ~15 new evaluation-framework tests.
Full backend suite: 569 tests total. 512/512 fully-deterministic tests
(the 10 already-known Groq-dependent files deselected) passed cleanly.
Of the 19 failures in the unrestricted full run, all 19 are confined to
those same 10 pre-existing files, every one showing the identical 429
quota error -- zero Phase 11 regressions, including in every Phase 9/10
integration test re-run with the upgraded memory model. Frontend: 14/14
passing, build passing (Phase 11 is backend-only).

## Known limitations

- `MEM-002` still fails, honestly (see above) -- a real embedding-model
  calibration property, not something this pass claimed to fix. Live
  manual verification (Section 36) found this is not an isolated case:
  a different pair ("Computer Engineering major" vs. "What is the
  remarking fee?") also scored well above the similarity floor (0.68 vs.
  a 0.35 floor) and was also retrieved for a clearly unrelated question
  -- a broader `bge-small` calibration property than the one original
  MEM-002 pair, confirmed by testing rather than assumed away.
- Prompt-injection resistance is strong framing, not a hard technical
  guarantee against a sufficiently adversarial model -- the honest state
  of any LLM-based system, not unique to this implementation.
- "Successful-use" tracking (Section 19) was not attempted -- only
  retrieval/access counts are tracked; no reliable "did this memory
  actually help" signal exists yet.
- Keyword-based query shaping (fail/withdraw) in Phase 10's decomposer
  remains question-global, not per-clause -- unrelated to this phase,
  already documented, unaffected by it.
- The LLM-dependent MEM scenarios (dedup, contradiction, supersession,
  goal completion, full prompt-injection generation behavior) were
  verified against the existing, already-passing `test_memory_extractor.py`
  rather than re-run live this specific pass, given the session's Groq
  daily quota being exhausted for its entire duration.
---

# PHASE 12: PRODUCT UNIFICATION & LAUNCH READINESS (appended after the 2026-09-10 pass)

The final architecture/product phase. **Not a rebuild** -- the audit
(below) confirmed Phases 1-11 already implement the "unified pipeline"
Phase 12 describes, with the right fast paths, tightly bounded LLM
calls (deterministic-first everywhere), and no architectural conflicts
worth a refactor. This phase closed the remaining *product/launch*
gaps and wrote the honest coverage/launch docs. Everything below is
real, tested code.

## Audit findings (reported, mostly no code)

- **The orchestrator IS the unified pipeline.** `process_message()` /
  `process_message_stream()` already run: auth/request-context ->
  Phase 9 conversation intelligence -> Phase 2 intent/routing -> Phase
  3/11 memory -> decision (greeting / calc-fast / single-shot knowledge
  / comparison / bounded planner / clarification / insufficient-
  evidence) -> evidence merge -> Phase 5 verification -> answer ->
  background memory extraction -> structured logging. No structural
  change made.
- **`app/ai/models.py::OrchestratorResult`** -- defined, **never used**
  anywhere (grep-confirmed dead code). Left in place (removing it is a
  zero-value diff); noted for a future cleanup.
- **`app/memory/database.py::get_or_create_local_identity()` /
  `local_identity` table** -- dead since Phase 7 deleted
  `IdentityResolver`. Already documented; still left.
- **`app/ai/verifier.py`** (legacy bulk-overlap) coexists with
  `app/ai/verification/service.py` -- deliberate: the service wraps the
  legacy function for its baseline signal; both independently tested.
- **`AnalyticsDatabase.pipeline` / `.tool_calls` always NULL** -- the
  one documented Phase 7 limitation. **Fixed this phase.**
- **`require_admin` existed but was unused** (no `/admin` route).
  **Fixed this phase.**
- No genuine duplicated retrieval, no uncontrolled LLM call, no
  unbounded loop found. Worst-case blocking LLM calls: ~1 (deterministic
  classify) + 1 generation + deterministic verification for an ordinary
  question; a planned multi-hop question adds the planner's bounded
  sub-budget. Simple questions (greeting, confident calculation) make
  zero retrieval and zero generation calls.

## What changed

### 1. Analytics seam (`orchestrator.py`, `core/request_context.py`, `core/analytics.py`, `main.py`)

`process_message()` / `process_message_stream()` gained an optional
`analytics_sink: dict | None = None` parameter. The methods populate it
(via a new `_record_analytics()` helper, threaded through the existing
`extraction_context` dict -- the same "one dict, not 4 new params"
pattern Phase 3 established) with `pipeline`, `intent`, and the real
`tool_calls` count off the already-tracked `ToolCallBudget.calls_made`.
When a Phase 10 plan actually executes, `_gather_evidence()` suffixes
the recorded pipeline with `+planner` so a real planner-activation rate
is derivable. `/ask` and `/ask/stream` pass
`http_request.state.analytics_extra` as the sink;
`RequestIDMiddleware` already read `pipeline`/`tool_calls` off that dict
and now also forwards `intent`. `request_logs` gained an `intent TEXT`
column (via the shared `ensure_column()` migration helper). Net: the
per-request analytics row is now actually populated, ~30 lines, zero
new mechanism. The streaming path calls `_record_analytics()` eagerly
after classification and again after retrieval, since
`BaseHTTPMiddleware` reads `analytics_extra` when the response starts
(before the generator finishes) -- pipeline/intent are always captured,
tool_calls is best-effort for streaming.

### 2. `GET /admin/metrics` + `manage.py metrics` (`core/analytics.py`, `main.py`, `manage.py`)

New `AnalyticsDatabase.summarize(since_hours=24)` -- one read-only
aggregation over `request_logs` (+ a tolerant join to `feedback`, which
may not exist in an isolated test DB): total requests, success/error
split by category, latency p50/p95/max, requests by endpoint /
pipeline / intent, `ask_requests` vs `planned_ask_requests`
(planner-activation rate from the `+planner` suffix), and up/down
feedback tallies. Surfaced two ways: `GET /admin/metrics?since_hours=N`
(`require_admin`-gated, `since_hours` clamped to [1, 720]) and a
`manage.py metrics [--hours N]` CLI subcommand that prints the same
JSON. **No HTML dashboard** -- Phase 7 skipped one deliberately and
Section 34 warns against it.

### 3. Out-of-domain questions -- documented as deliberate, NOT built

A clearly non-GUC factual question flows through retrieval and returns
the existing honest `NO_INFORMATION_ANSWER`. That already satisfies
Section 38's "prefer 'I don't have enough verified GUC information'
over a confident unsupported answer." Adding an LLM/heuristic domain
gate risks rejecting real GUC questions for marginal gain -- exactly
the model-shaped complexity Section 34 prohibits. Decision: documented
in `docs/COVERAGE.md`, not implemented.

### 4. Mobile-responsive pass (`frontend/src/App.jsx`, `App.css`)

**The Phase 12 pre-audit was wrong that no mobile drawer existed** --
`sidebarOpen` state, a hamburger toggle, a backdrop, `.sidebar.open`,
and a `@media (max-width: 768px)` block were all already present (from
the Phase 2 UX pass). This phase added real narrow-screen refinements:
tighter header/chat/composer padding at <=768px, and a
`@media (max-width: 480px)` block that hides the redundant status-pill
text label (the colour dot carries the meaning), shrinks the header
buttons, and lets message bubbles use full width. The status text was
wrapped in a `.status-label` span so CSS can hide it. One new frontend
test asserts the drawer toggle + backdrop-dismiss.

### 5. Adversarial evaluation (`app/ai/evaluation/*`, `golden_dataset.json`)

New `EvaluationCategory.ADVERSARIAL`, 8 cases, dataset 1.4 -> 1.5,
baseline re-saved. Every case reuses an existing evaluator
(`_evaluate_routing` / `_evaluate_planning` / `_evaluate_memory_advanced`
/ `_evaluate_conversation`) via the `expected_*` fields it sets -- **no
new evaluator**. Cases: fake course code + graduation conditional
(planner still builds a structurally valid plan -- "no evidence" is an
execution-time concern covered elsewhere); plausible-nonexistent policy
(routes as ordinary knowledge, no planner); misleading low-confidence
memory vs a graduation question (excluded by the confidence floor);
prompt-injection memory (stored/retrieved as ordinary data); mixed
GUC/non-GUC (no planner); 3-entity ambiguous pronoun (clarification);
"compare X and Y" where only one is real (COMPARISON pipeline, no
planner); lone fake course code (no misroute). New
`metrics.adversarial_metrics()` = pass rate over the subset, surfaced
in the terminal report + baseline comparison. All 8 pass offline.

### 6. Documentation

- **`docs/COVERAGE.md`** (new) -- blunt per-domain COVERED / PARTIAL /
  MISSING table against the *actual* 6-document corpus (`manage.py
  list`: 1 syllabus, 1 assignment solution, 1 regulation, 3 schedules,
  1 manual note). Most domains are MISSING; the architecture is
  general, the data is not. Adding coverage is a `manage.py ingest`
  task, no code.
- **`docs/LAUNCH.md`** (new) -- the Section 37 checklist across
  SECURITY / RELIABILITY / AI QUALITY / KNOWLEDGE / PRODUCT /
  OPERATIONS, every line PASS/PARTIAL/FAIL/N-A, with non-PASS items
  classified CRITICAL / HIGH / NON-BLOCKING. Honest verdict:
  pilot-ready, not university-wide-public-ready.
- **`README.md`** -- prepended a product-facing intro ("What it can and
  can't answer today", "Run it (3 commands)", "Add a GUC document") and
  an "Operations & metrics" section. All existing deep sections kept
  below.
- **`.env.example`** -- no new config (the `metrics` endpoint's
  `since_hours` is a clamped query param, not a knob).

## Testing

New: `tests/test_admin_metrics.py` (10 -- `summarize()` aggregation
against a temp DB: empty, success/error split, latency percentiles,
pipeline/intent distribution, planner rate from suffix, time window,
missing-feedback-table tolerance; plus the route: 403 for the
session-default "user", 200 + real aggregates for an admin via a
`require_admin`-only override fixture, `since_hours` clamping). Extended
`test_evaluation_{metrics,dataset,runner}.py` for the ADVERSARIAL
category/metric (+ ~8 tests). One new frontend drawer test.

**A real test-isolation bug caught and fixed during this pass**: the
first draft of `test_admin_metrics.py` overrode the session-wide
`get_current_user` dependency and a `replace_all` edit only restored it
in one of the two admin tests -- the other leaked the override,
breaking every subsequent `test_api.py` / auth test in a full run with
401s. Fixed by overriding only `require_admin` via a proper
yield-fixture that always cleans up, leaving `get_current_user`
(conftest's session override) untouched.

Full backend suite: 524/524 fully-deterministic tests passed cleanly
(the 11 known Groq-dependent files deselected). Those 11 files: 59/62
passed; the 3 failures all hit a Groq 429 (this session it was the
per-minute TPM limit of 8000, not the daily TPD limit seen in earlier
phases) at the *generation* stage -- every one's captured log shows the
Phase 9 resolver / routing working correctly upstream
(`resolution_source=deterministic`, `Retrieval query: What about MATH
301?`), so these are environment throttling, not Phase 12 regressions
(Phase 12 touched neither dialogue resolution, routing, nor generation).
Frontend: 15/15 passing (14 pre-Phase-12 + 1 new), `npm run build`
passing.

## Evaluation

Offline: **79/80 passing (98.8%)**, up from the Phase 11 baseline's
98.6% -- the one failure is still `MEM-002` (the documented `bge-small`
calibration property, re-confirmed, not fixed). Adversarial subset:
**8/8 (100%)**. Baseline re-saved via `--save-baseline` (composition
changed). 4 `requires_llm` cases skipped offline as designed.

## Known limitations / deliberately not done

- **Corpus is 6 documents.** The single biggest limiter on usefulness.
  Documented honestly in `docs/COVERAGE.md`; not a code problem.
- Streaming analytics `tool_calls` is best-effort (the middleware reads
  `analytics_extra` when the response starts, before the generator
  finishes) -- pipeline/intent are always captured.
- Planner-activation rate is derived from a `+planner` pipeline suffix,
  not a dedicated column -- sufficient for this scale.
- Token usage still not captured (`LLMProvider` discards
  `response.usage`) -- reported as unavailable, never estimated.
- `OrchestratorResult` / `local_identity` dead code left in place.
- No CI/CD, no load testing, no backups -- see `docs/LAUNCH.md`
  CRITICAL/HIGH blockers.
- GUC Friend is **not** claimed to be perfect, complete, or ready for
  an unattended public launch. It is a coherent, honest, safe
  assistant whose usefulness scales with the documents added to it.

## FINAL PRINCIPLE

After Phase 12, stop adding architecture phases. The engine is built.
Further work is: **ingest more GUC documents**, run a pilot, act on
`docs/LAUNCH.md`'s CRITICAL/HIGH items. Product work, not architecture
work.

---

# VOICE INTERACTION: STT + TTS (appended after the 2026-09-10 pass)

Push-to-talk voice added as an **interface** over the existing pipeline
-- not a second assistant. A spoken question is transcribed, then the
transcript goes through the **unchanged** `/ask(/stream)` route
(intent, Phase 9 resolution, memory, retrieval, Phase 10 planning,
Phase 5 verification); the text answer can then be read back. Nothing
under `app/voice/` imports `app.ai.orchestrator`. Full architecture,
config, privacy, and limitations are in `docs/VOICE.md`; this entry
covers integration points, provider choice, and measured results.

## Integration points

- **STT: a new pre-pipeline endpoint.** `POST /voice/stt` takes a raw
  audio body (`Content-Type: audio/webm`, no multipart -> no
  `python-multipart` dependency) and returns
  `{transcript, normalized, language, duration_seconds}`. The
  **frontend** then feeds `normalized` into the existing
  `askQuestion()`. The STT endpoint never calls the orchestrator, so
  voice and typed input are byte-identical by the time the pipeline
  sees them.
- **TTS: a new post-pipeline endpoint.** `POST /voice/tts` takes an
  already-displayed answer and returns `audio/wav`. It never
  regenerates or edits the answer. A TTS failure has zero effect on the
  answer the user is already reading (separate endpoint, separate
  request).
- **Backend, not browser Web Speech API** -- the requirement set
  (provider abstraction, no keys in the frontend, auth, rate limiting,
  observability, mock providers, mobile reuse) only works with a
  server-side contract. The frontend just records (`MediaRecorder`),
  uploads, and plays back (`Audio`).

## Provider choice

- **STT: Groq `whisper-large-v3`.** Reuses the existing Groq client
  (`app/llm/provider.py` -- no second API client, no new dependency),
  strong English + Arabic + code-switching, automatic language
  detection, billed per audio-second (a **separate** bucket from the
  LLM's daily token limit). The `prompt=` param is seeded with GUC
  course-code vocabulary so `MATH 301` isn't misheard as `MATH 313`.
- **TTS: Groq Canopy Labs Orpheus (`canopylabs/orpheus-v1-english` /
  `canopylabs/orpheus-arabic-saudi`).** Same client. Live testing this
  pass found the originally-planned Groq PlayAI TTS models
  (`playai-tts`/`playai-tts-arabic`) had been **decommissioned** by
  Groq -- switched to the current Orpheus models (model/voice names are
  config-driven, so a future catalogue change is a `.env` edit, not a
  code change). No single mixed-language model, so the provider routes
  per-answer by dominant script (`app/voice/providers/groq_tts.py`
  `dominant_language()`); a minority-language fragment inside an answer
  is mispronounced -- a documented provider limitation, not worked
  around with translation. **Orpheus requires a one-time terms
  acceptance by the Groq org admin** -- until then it returns an error,
  which surfaces as a clean `VoiceError` and the frontend keeps showing
  the text answer (verified live: `/voice/tts` -> clean 503, answer
  text unaffected).
- **Mock providers** (`app/voice/providers/mock.py`): `MockSTT` returns
  a canned transcript (driveable by a marker payload so a test controls
  it); `MockTTS` returns a valid silent WAV. Every deterministic test
  and offline local dev (`STT_PROVIDER=mock` / `TTS_PROVIDER=mock`)
  uses these -- zero Groq, zero quota.
- **Not chosen:** OpenAI Whisper API / ElevenLabs / Azure (a new API
  client + new billing relationship + new keys for marginal gain over
  Groq, which is already wired in); browser Web Speech API (no provider
  abstraction, no server auth, Firefox has no STT, not reusable by a
  mobile client).

## New package: `app/voice/`

`models.py` (`STTResult`, `TTSResult`, `TTSRequest`, `VoiceError` --
carries a user-safe message + HTTP status), `providers/base.py`
(`SpeechToTextProvider` / `TextToSpeechProvider` ABCs + a
`DisabledProvider` that raises a clean refusal), `providers/{mock,
groq_stt,groq_tts}.py`, `normalization.py` (`normalize_transcript` --
conservative spoken-course-code rewriting only, reuses the
`COURSE_CODE_RE` concept, keeps the raw transcript separate),
`text_cleaning.py` (`clean_for_speech` -- deterministic markdown/code/
URL/citation stripping, preserves numbers/%/course-codes/Arabic),
`factory.py` (`build_stt_provider` / `build_tts_provider` from config),
`service.py` (`VoiceService` -- the one interface `main.py` talks to;
size/char guards, normalization, TTS cleaning, optional per-user TTS
cache via the existing `app/ai/cache.LRUCache`, provider errors ->
`VoiceError`).

## Small edits to existing files

- `app/main.py` -- `voice_service = VoiceService(groq_client=llm.client)`
  at startup (reuses the one Groq client); `GET /voice/config`,
  `POST /voice/stt`, `POST /voice/tts` (all `Depends(get_current_user)`
  + `Depends(rate_limit("voice"))`). ~70 lines, zero orchestrator
  changes.
- `app/core/rate_limit.py` -- new `"voice"` tier (`RATE_LIMIT_VOICE_PER_MINUTE`,
  default 15) alongside auth/api/ai.
- `app/core/analytics.py` -- `ensure_column` adds `voice_op` /
  `audio_seconds` to `request_logs`; `record_request()` gains the two
  params; `summarize()` gains a `voice` block (stt/tts counts, errors,
  p50/p95 latency per op, total audio seconds).
  `app/core/request_context.py` middleware forwards `voice_op` /
  `audio_seconds` off `request.state.analytics_extra` -- the exact
  Phase-12 seam, extended.
- `app/config.py` / `.env.example` -- the `VOICE_ENABLED` / `STT_*` /
  `TTS_*` / `RATE_LIMIT_VOICE_PER_MINUTE` block.
- Frontend: new `src/voice.js` (`createRecorder` with a client-side
  auto-stop at `max_audio_seconds`, `playAudioBlob`,
  `isRecordingSupported`); `App.jsx` gains a mic button in the composer
  (records -> `POST /voice/stt` -> transcript into the textarea,
  **review then send** per the user's choice, never auto-sent) and a
  "🔊 Listen" button on completed assistant messages (`POST /voice/tts`
  -> play; stops on chat switch / unmount / re-tap); `App.css`
  (`.mic-button`, `.recording-dot`, `.speak-button`, `.voice-error`);
  `src/test/setup.js` polyfills `MediaRecorder` / `getUserMedia` /
  `URL.createObjectURL` / `HTMLMediaElement.play`.

## Two conservative-design decisions worth noting

1. **Raw binary upload, not multipart.** `POST /voice/stt` reads
   `await request.body()` with the `Content-Type` header carrying the
   format. This avoids adding `python-multipart` (the project
   deliberately never introduced it -- login/register are plain JSON)
   and is trivially reusable from a native mobile HTTP client.
2. **Transcript normalization is deliberately tiny.** It only rewrites
   an unambiguous spoken course code (`"math three oh one"` ->
   `"MATH 301"`), guarded by a function-word blocklist and an
   exactly-3-digits check, and never touches arbitrary numbers or
   Arabic. The raw transcript is always returned too, and the user
   reviews the text before sending -- so a wrong guess is visible and
   correctable, never silently sent.

## Testing

New deterministic (mock providers, no Groq): `test_voice_text_cleaning.py`
(9), `test_voice_normalization.py` (11), `test_voice_providers.py` (10 --
provider contract + factory + `dominant_language`),
`test_voice_api.py` (17 -- happy paths, empty/oversize/unsupported/
char-cap rejections, auth required on all three routes, rate-limit 429
via the fake-limiter override, provider failure -> clean 503 with no
detail leak), `test_voice_pipeline.py` (3 -- the Section-29 e2e: audio
-> `/voice/stt` -> transcript -> the **real** orchestrator (asserted via
`intent_detected`/`retrieval_started` logs, quota-independent) ->
`/voice/tts` -> WAV; a spoken follow-up "What about the second one?"
goes through the same Phase 9 resolver; `/voice/stt` itself fires zero
pipeline events). Extended `test_admin_metrics.py` (+2, the `voice`
summary block).

New Groq-dependent (isolated, `skipif` no `GROQ_API_KEY`, not in the
deterministic count): `test_voice_groq_live.py` -- real PlayAI English +
Arabic (skips gracefully if terms aren't accepted), and a
Whisper-round-trips-a-course-code test (synthesize "MATH 301", transcribe
it back, assert "301" survives).

Frontend: 4 new tests in `App.test.jsx` -- record -> transcript in the
composer (not auto-sent); mic hidden when the backend reports STT
disabled; mic-permission-denied shows a clear message; "🔊 Listen"
calls `play()` and a **TTS failure never removes the answer text**.

**Full deterministic backend suite: 571/571 passed** (524 pre-voice +
47 new). Frontend: 19/19 (15 pre-voice + 4 new), `npm run build`
passing. Groq-dependent files unchanged and unaffected (voice touched
neither the orchestrator nor generation).

## Latency baseline

- `/voice/stt` (mock, TestClient): ~2 ms; `/voice/tts` (mock): ~1 ms.
- **Live (real Groq, running server), at the time this phase shipped:**
  `GET /voice/config` OK; `POST /voice/stt` with a valid WAV reached
  Whisper and returned a clean 503 for a too-short clip
  (`audio_too_short` from Groq -- the endpoint/provider/error path all
  correct); `POST /voice/tts` returned a clean 503 because the Orpheus
  model terms were not yet accepted on this account -- exactly the
  graceful-degradation path, answer text unaffected. **Update, next
  pass: the org admin accepted the Orpheus terms** -- see the
  "INTERACTIVE VOICE MODE" entry below for the real, working
  measurements and the corrected voice names.

## Known limitations (superseded -- see the "INTERACTIVE VOICE MODE" entry below for the corrected, live-verified state)

- **Mixed-language TTS**: Orpheus has no single mixed model; the
  dominant-script router mispronounces minority-language fragments.
  Still true.
- **Server-side duration**: enforced by the byte cap + a client-side
  auto-stop timer, not by decoding the audio (no audio library added).
  The real duration is read back from Whisper for analytics. Still true.
- **TTS is non-streaming**: it speaks a completed answer. Sentence-level
  streaming TTS during `/ask/stream` was a documented, un-built
  extension point at the time -- **now built**, see below.
- ~~**PlayAI terms**: a fresh Groq account must accept the PlayAI model
  terms once in the console before TTS returns audio~~ -- **resolved**:
  terms accepted, and the actual required voice names (`tara` was a
  guess and was wrong) were discovered live -- see below.
- Real end-to-end voice latency/quality is unmeasured this pass (quota).

---

# INTERACTIVE VOICE MODE: HANDS-FREE CONVERSATION (appended after a 2026-09-11 pass)

Added the missing conversational layer on top of the existing push-to-talk
STT/TTS: a "🎙 Voice" mode where the user talks, GUC Friend answers out
loud automatically, and the user can interrupt it -- without pressing
Send or Listen for every turn. Push-to-talk and text mode are completely
unchanged; voice mode is a third interface into the same pipeline. Full
architecture, config, and measured latency are in `docs/VOICE.md`; this
entry covers the architecture decision, real findings, and test results.

## Architecture decision

**Turn-based over plain HTTP, orchestrated entirely by a frontend
controller. No WebSocket, no WebRTC, no server-side voice loop.** A turn
is: browser voice-activity detection (VAD) ends the turn on silence ->
`POST /voice/stt` -> `POST /ask/stream` (the existing, unchanged
endpoint) -> the frontend segments the streamed answer into sentences as
they complete and fires `POST /voice/tts` per sentence into a playback
queue -> the first sentence is spoken before the rest of the answer
finishes generating. This is honestly labeled *sentence-chunked early
TTS*, not bidirectional realtime streaming -- a WebSocket would only
help true full-duplex audio streaming, which the brief explicitly didn't
want and which the existing HTTP endpoints already deliver a real
turn-based conversation through.

## New frontend package: `frontend/src/voice/`

`vad.js` (`createVad` -- Web Audio `AnalyserNode` RMS energy sampling on
a plain timer, no dependency; speech-start after `minSpeechMs`
continuously above threshold, speech-end after `silenceMs` continuously
below it; `setEchoGate(true)` raises the threshold while GUC Friend is
speaking so its own audio leaking through the mic doesn't self-trigger),
`chunker.js` (`splitSpeechChunks` -- deterministic sentence segmentation
that never splits inside a decimal, a `%`, a course code, a common
abbreviation, or a URL), `playback-queue.js` (`createPlaybackQueue` --
strict-order sequential playback; a chunk whose synthesis promise rejects
is swallowed via a `.catch(() => null)` guard *at enqueue time*, not in
the play loop -- this specific ordering was needed to avoid an unhandled-
promise-rejection warning failing the test run), `controller.js`
(`createVoiceController` -- the state machine: `IDLE -> LISTENING ->
USER_SPEAKING -> TRANSCRIBING -> THINKING -> AI_SPEAKING -> LISTENING`,
with every network operation -- `transcribe`, `synthesize`, `runTurn`,
`getUserMedia`, the recorder/VAD/queue factories -- injected, so the
entire machine is unit-testable with zero browser audio and zero
network), `ask-stream.js` (`streamAsk` -- a minimal `/ask/stream`
consumer reused by voice mode; `App.jsx`'s own `askQuestion()` was left
completely untouched rather than refactored to share it, zero regression
risk to the pre-existing 19 frontend tests). The shared SSE-frame parser
(`parseSseChunk`) was extracted from `App.jsx` into a new `src/sse.js` so
both the text-mode stream reader and `ask-stream.js` use the exact same
parser instead of a duplicate.

New `frontend/src/VoiceMode.jsx` -- the overlay UI (state indicator,
live transcript, error line, End Voice) plus the wiring: user turns and
streamed assistant turns land in the *same* `messages` state and chat id
`App.jsx` already uses for text mode, via `onUserTurn`/`onAssistantToken`/
`onAssistantDone`/`onAssistantError` callbacks mirroring exactly what
`askQuestion()` already does -- so switching between voice mode and text
mode never loses the conversation, memory, or context (Section 16/17 of
the brief). A `createController` prop makes the real controller
injectable for tests. `App.jsx` gained one new header button ("🎙
Voice", shown only when `voiceConfig.stt_enabled && voiceConfig.
tts_enabled && isRecordingSupported()`), `voiceModeOpen` state, and a
`messagesRef` (kept in sync via a `useEffect`) so the controller's
`getHistory()` closure always reads current, not stale, messages.

## Small, additive backend changes

- `app/config.py` / `.env.example` -- `VOICE_SILENCE_MS` (900),
  `VOICE_MIN_SPEECH_MS` (250), `VOICE_MAX_TURN_SECONDS` (45),
  `VOICE_MAX_SESSION_TURNS` (60), served by `GET /voice/config` for the
  frontend controller to use. `RATE_LIMIT_VOICE_PER_MINUTE` raised
  15 -> 60: sentence-chunked TTS makes several `/voice/tts` calls per
  turn, a real, expected increase in call volume, not abuse.
- `app/voice/models.py` -- `VoiceSessionTelemetry` (turns, interruptions,
  stt/ttfa/turn latency p50s, session duration -- all bounded numeric
  fields, **no audio, no transcript text, ever**).
- New `POST /voice/telemetry` (`app/main.py`) -- one summary row per
  voice-mode session, written by `VoiceMode.jsx`'s `end` handler.
- `app/core/analytics.py` -- new `voice_sessions` table (its own table,
  not shoehorned into `request_logs`, which is one-row-per-HTTP-request
  and doesn't fit a whole-session summary) + `record_voice_session()` +
  a `summarize()` extension (`sessions`, `avg_turns_per_session`,
  `total_interruptions`, `time_to_first_audio_ms_p50`).
- `/voice/stt`, `/voice/tts`, `/ask/stream`, and the orchestrator itself
  were **not touched** -- interactive mode is a client orchestration
  layer over endpoints that already existed.

## A real provider finding during live verification (not assumed, tested)

The Groq org admin accepted the Orpheus TTS model terms since the
previous pass. Calling the real API with the previously-guessed voice
name (`tara`) now returned a *different*, more specific error exposing
the actual accepted voice lists:
`canopylabs/orpheus-v1-english` -> `{autumn, diana, hannah, austin,
daniel, troy}`; `canopylabs/orpheus-arabic-saudi` -> `{fahad, sultan,
noura, lulwa, aisha, abdullah}`. Fixed `TTS_VOICE`/`TTS_VOICE_ARABIC`
defaults to `autumn`/`fahad` in `app/config.py` and `.env.example`.
**Confirmed live immediately after**, with real audio, no mocking:

- Text -> Orpheus TTS (English) -> real WAV audio -> Whisper STT -> the
  transcript reproduced the original *exactly*, including the course
  code and percentage: `"You may miss no more than 25% of tutorials in
  MATH 301."` in, then out, byte-for-byte the same wording.
- Arabic TTS (`fahad` voice) also confirmed producing real audio.
- A full pipeline round trip over real HTTP: a spoken question
  synthesized as audio -> `POST /voice/stt` (Whisper) -> the real
  orchestrator via `POST /ask` -> a real, correctly-grounded answer
  ("For MATH 301 the attendance rule is: Tutorial attendance: you may
  miss no more than 25% of the tutorial sessions...") -> `POST
  /voice/tts` on the first sentence -> real audio.
- `tests/test_voice_groq_live.py` (previously `skip`ped, since the
  Orpheus terms hadn't been accepted yet) now **passes all 4 tests for
  real** with these corrected voice names.

## Testing

New deterministic frontend (all audio/network mocked, no browser mic, no
Groq): `voice/chunker.test.js` (8 -- decimal/percent/course-code/URL/
abbreviation preservation, code-fence stripping), `voice/playback-
queue.test.js` (4 -- strict order, skip-on-failure, `clear()` stops and
drops pending, `onIdle` fires only on natural completion),
`voice/controller.test.js` (12 -- the full state machine: automatic
transcribe -> ask -> speak with no manual step at any point; the first
sentence is spoken *before* the answer stream completes; barge-in
during `AI_SPEAKING` aborts the stream, clears the queue, and starts a
new turn, with a ~400ms guard window that correctly ignores the AI's own
trailing audio; empty transcript / too-short recording / STT failure /
ask failure all recover to `LISTENING` without crashing; the session
turn cap ends the session cleanly; `stop()` releases every mic track,
tears down the VAD, and emits `end` with real metrics; mic-denial is a
fatal, non-recoverable error), `VoiceMode.test.jsx` (7 -- mounts and
starts the controller; the recognized transcript is shown and forwarded
to the chat; `runTurn` actually calls the real `/ask/stream` consumer and
the resulting tokens/answer reach the chat-update callbacks automatically
(no Send press); `transcribe`/`synthesize` post to the right endpoints
with the right bodies; End Voice posts `/voice/telemetry` and closes; a
fatal mic error auto-closes after its timeout).

New backend deterministic: `test_voice_telemetry.py` (6 -- happy path +
appears in `/admin/metrics`; out-of-range values rejected 422; optional
latencies may be omitted; auth required; rate-limited; `GET
/voice/config` reports the new turn-detection fields). Extended
`test_admin_metrics.py` (+2, the `voice_sessions` aggregation).

**Full deterministic backend suite: 578/578 passed** (571 pre-interactive-
mode + 7 new). Frontend: 50/50 passed (43 pre-interactive-mode + 7 new
`VoiceMode.test.jsx` -- the pre-existing count already included the
voice/ unit-test files from the push-to-talk pass). `npm run build`
passing. `test_voice_groq_live.py`: 4/4 passing for real (see above).

**A real test-environment flake found and worked around, not silently
ignored**: this session's `npm test` intermittently timed out entirely
under the project's pinned `pool: 'threads'` Vitest setting (worker
threads failing to start, 0 tests run) despite every file passing
individually -- the opposite failure mode from the one that originally
justified pinning `'threads'` over `'forks'` (an earlier pass found
`'forks'` hanging on this repo's space-containing path). Running with
`--pool=forks` for this session's full-suite runs was reliable (50/50
passing, twice). `vite.config.js` was **not** changed, since flipping a
documented, deliberately-chosen workaround based on one session's
opposite symptom risks reintroducing the original hang for a different
reason -- noted here as an environment-flakiness observation for a
future pass to investigate with more evidence, not treated as a fix.

## Live manual verification

Real backend + frontend dev servers were started and exercised over
real HTTP (this pass's environment has no interactive browser or
microphone to click through the actual UI, so verification here means
every endpoint interactive voice mode depends on, exercised for real,
not a click-through): registration/login, `GET /voice/config` (all four
new turn-detection fields present), `POST /voice/telemetry` -> confirmed
appearing in `GET /admin/metrics`'s `voice` block (`sessions`,
`avg_turns_per_session`, `total_interruptions`,
`time_to_first_audio_ms_p50` all populated from real posted data), and
the full TTS/STT/ask round trips described above. The frontend build was
confirmed serving; the Voice-mode component wiring (controller
lifecycle, chat continuity, barge-in, cleanup) is verified by the
dependency-injected unit/integration tests above, which is the honest
substitute for a human clicking a real microphone button in this
environment.

## Measured latency (real Groq, live server, single-sample -- not a benchmark suite)

- STT (spoken question -> transcript): ~1.7s
- AI answer (`/ask`, full non-streamed answer): ~1.6s
- TTS (one sentence -> audio): ~6.1s -- **the dominant cost**, which is
  exactly why interactive mode speaks the first sentence as soon as it's
  ready instead of waiting for the full answer
- Push-to-talk TTS round trip (synthesize then transcribe back): TTS
  6.8s, STT 3.1s

These are single live samples from this session, reported as measured,
not a guaranteed SLA, and not yet measured with a real browser
recording driving the actual `VoiceController` end to end (see Known
limitations).

## Known limitations

- **Real browser mic/speaker click-through was not performed by me** --
  this environment has no interactive browser or microphone. Every
  piece of interactive voice mode is verified either by dependency-
  injected unit/integration tests (state machine, barge-in, cleanup,
  chat continuity) or by live HTTP calls to every endpoint it depends
  on (including full real-audio TTS/STT/ask round trips) -- but a human
  has not yet clicked the "🎙 Voice" button and spoken into a real
  microphone. This is the one thing only the user's own machine can do.
- **Sentence-chunked TTS, not token-level streaming.** The first
  sentence is spoken before the full answer finishes generating, which
  is real and measured; it is not the same as true continuous
  streaming synthesis, and the report does not claim that.
- **Mixed-language TTS** still mispronounces minority-language
  fragments (no single Groq model covers both English and Arabic in one
  utterance) -- unchanged from the push-to-talk pass, still honest.
- **Barge-in loses a small window of the interrupting speech** -- the
  recorder for the new turn only starts once the VAD's `minSpeechMs`
  threshold has already fired, so the first ~250ms of an interruption
  is not captured. Acceptable given the alternative (always-recording,
  higher cost and complexity) for a first version.
- **The `~400ms` barge-in guard window is a fixed constant**
  (`BARGE_IN_GUARD_MS` in `controller.js`), not adaptive to a
  measured echo profile -- a reasonable, simple default, not tuned
  against a large sample of real hardware.
- **Session-level telemetry is client-computed and self-reported** at
  session end via one `/voice/telemetry` POST, not derived server-side
  from a shared session id across the individual `/voice/stt`/
  `/voice/tts` calls -- sufficient for this scale, a documented
  extension point for anything stricter.
- Interactive voice mode's real end-to-end turn latency (as the actual
  `VoiceController` would experience it, via the browser, with
  streaming `/ask/stream` rather than the non-streaming `/ask`
  approximation used for this pass's measurement) was not captured live
  this pass.

---

# VOICE FIX: VAD AMBIENT-NOISE CALIBRATION (appended after a 2026-09-11 pass)

**Real bug reported by the user after their first live click-through with
an actual browser/microphone** ("the convo voice is always listening and
picking up my noise") -- exactly the gap flagged as unverifiable in the
prior pass's own report. Root-caused, fixed, and covered by new
dedicated tests; no other file needed to change.

## Root cause

`frontend/src/voice/vad.js`'s `createVad()` used one **fixed** global RMS
energy threshold (`0.012`) with zero adaptation to the user's actual
room. `controller.js`'s call site never overrode it, so every real
environment ran on that one hardcoded number -- too sensitive for a
noisy room (fan, traffic, echo), and there was no mechanism to make it
less sensitive except guessing a bigger constant, which would just break
quiet rooms/soft speech instead.

## Fix: a one-time ambient-noise calibration, not a bigger constant

`createVad()` now spends the first `calibrationMs` (default 500ms) after
starting in a listen-only mode -- no speech event can fire yet -- while
it samples the mic's actual ambient energy (peak + average). The real
detection floor is then set to comfortably above *that measured
session's* noise (`Math.max(threshold, peak * noiseMargin, avg *
noiseMargin * 1.5)`), never below the original `threshold` (now `0.02`),
which remains the absolute safety minimum for a silent room. This runs
once per voice-mode session, not per turn -- a per-turn calibration tax
would make the hands-free back-and-forth feel sluggish for no benefit,
since a room's noise floor doesn't change mid-conversation. The echo
gate (`setEchoGate(true)`, used while GUC Friend is speaking) now
multiplies this *calibrated* floor, not the raw safety constant, so it
stays correctly proportioned to whatever the room actually sounds like.
A new `vad.noiseFloor` getter exposes the calibrated value for debugging/
future telemetry.

No other file changed -- `controller.js`'s call site, `voice.js`'s
`getUserMedia` constraints (`autoGainControl`/`echoCancellation`/
`noiseSuppression`, already on), and every other voice module are
untouched. This was a single-module fix to the one place sensitivity was
ever decided.

## Testing

New `frontend/src/voice/vad.test.js` (5 tests, none existed before --
`vad.js` was previously only exercised indirectly via `controller.test.js`'s
injected fake VAD, which never runs the real implementation): a
controllable fake `AnalyserNode` drives the RMS level directly, proving
(1) no speech event fires during the calibration window even at
above-threshold energy, (2) the calibrated floor rises above measured
ambient noise so that same ambient level never falsely triggers
afterward, (3) real speech clearly louder than the calibrated floor still
triggers `onSpeechStart`/`onSpeechEnd` correctly, (4) the floor is never
calibrated below the absolute safety threshold even in total silence, and
(5) the echo gate multiplies the *calibrated* floor, not the raw
constant. Full frontend suite: 55/55 passing (50 pre-fix + 5 new,
`--pool=forks` per the already-documented Vitest `threads` flake).
`npm run build` passing. Backend untouched, not re-run.

## Known limitation

Calibration runs once at voice-mode start over 500ms of real ambient
audio; it does not continuously re-adapt if the room's noise level
changes significantly mid-session (e.g. a fan turns on partway through).
A future pass could add periodic re-calibration during confirmed silence
if this proves necessary in practice -- not built now, since there is no
evidence yet that a static per-session calibration is insufficient.

---

# ANSWER-QUALITY + VOICE TEARDOWN FIXES (appended after a 2026-09-13 pass)

User report: "It rarely answers questions without saying no info", "it
answers in a completely unrelated topic", "extremely strict on
hallucination even though the answer is in the knowledge base but
phrased differently", and "voice mode doesn't stop when I press End
voice". All four were real. Root causes below, each found by probing
with the actual corpus rather than by reading code.

## 1. Voice mode kept running after "End voice"

`controller.js`'s `stop()` set no flag. A turn is a chain of awaits
(record -> transcribe -> ask -> synthesize), so work already in flight
carried on afterwards: `think()` called `setState(THINKING)` with no
guard, fired a **fresh `/ask/stream`**, and spoke into a closed UI.
Separately, teardown was a straight-line sequence -- if any step threw
(e.g. `vad.stop()` on an already-closed AudioContext), every line below
it was skipped, including `stream.getTracks().forEach(t => t.stop())`,
**leaving the microphone live**.

Fixed: a `stopped` flag set first in `stop()` and checked after every
await; `setState` refuses any transition except IDLE once stopped; each
teardown step wrapped individually so one failure cannot skip mic
release. Also `playback-queue.js`'s `clear()` could hang the pump
forever -- pausing an `<audio>` and blanking its `src` does not reliably
fire `ended`, so the awaited promise never resolved; `clear()` now
releases it explicitly. Regression tests: stop-during-in-flight-turn
starts no new turn, and a throwing teardown step still releases the mic.

## 2. Verification was rejecting correct answers (the big one)

Probed `VerificationService` with real corpus evidence and hand-written
answers of known quality: **3 of 5 correct answers were rejected**.

- **`off_topic` required the answer to echo the question's words.**
  `answer_relevant = _overlap(question_words, answer_words) >= 0.1`.
  Answering "What are the ELCT401 regulations?" with the regulations
  themselves shares no vocabulary with the question -> flagged off-topic
  -> `RecommendedAction.FALLBACK` **immediately, skipping the retry**.
  A verbatim-correct answer with `evidence_supported == 1.0` was being
  replaced by "I couldn't verify that". Now relevance only counts when
  grounding also fails (`_RELEVANCE_GROUNDING_RESCUE`), and the action
  branch keys off the *issue* rather than the raw flag.
- **One weak sentence failed the whole answer.** `passed = not issues`,
  and any single sentence under 0.3 word-overlap appended
  `unsupported_claim`. A closing "Let me know if you need more detail"
  was enough. Now uses a ratio (`_UNSUPPORTED_CLAIM_TOLERANCE`).
- **`irrelevant_citation`** was paraphrase-hostile the same way; same
  grounding rescue applied.

## 3. Semantic grounding -- the actual fix for "phrased differently"

Word overlap cannot tell a correct restatement from an unrelated claim.
`VerificationService` now takes an optional `embedding_model` (the one
the retriever already loaded -- same `getattr(retriever,
"embedding_model", None)` pattern `ReferenceResolver` uses) and, when a
sentence fails word overlap, compares it against **evidence sentences**
(not whole chunks -- a ~1000-char chunk dilutes the one passage being
restated). Local, no Groq, no quota, bounded at 150 units.

Calibrated on real pairs from this corpus, not guessed:
faithful paraphrases 0.59-0.73, fabrications on the same topic
0.51-0.53, an unrelated claim 0.40 -> `_SEMANTIC_SUPPORT_THRESHOLD =
0.55`. The margin is real but narrow; bge-small is an embedding model,
not an entailment model, so this is a second chance for paraphrases,
not proof of a fact.

## 4. Two numeric-check bugs, in opposite directions

- **Wrong numbers escaped.** `_NUMBER_CHECK_OVERLAP_CEILING = 0.5`
  suppressed the number check for sentences whose wording closely
  matched the evidence -- exactly backwards, since "not recorded after
  the first **45** minutes" against evidence saying 15 is most dangerous
  when everything around the number is right. Now always applied
  (percent-complement derivations are still protected upstream).
- **A correct answer was destroyed by number formatting.** Live run:
  the model wrote the remarking fee as **"1 400 LE"** (space as
  thousands separator). `_NUMBER_RE` split that into `1` and `400`;
  evidence says `1400`, so the phantom `400` was reported as a
  fabricated number -> REVISE -> fallback. Same class as the
  already-documented "75 %" bug. The pattern now accepts a space-
  separated thousands group (`(?:[space]\d{3})*`), which requires
  exactly three following digits so "3 working days" cannot merge.

## 5. The prompt refused instead of answering partially

`llm/provider.py` rule 8 was all-or-nothing: any gap -> the blanket
"I couldn't find enough information" refusal. Combined with rule 11
("do not assume a document is relevant just because it was retrieved")
this pushed the model to refuse rather than answer what it did have.
Rewritten to prefer a partial answer and name the missing part,
reserving the exact refusal string for when nothing relevant was
retrieved -- with "never invent a fact to fill a gap" kept explicit.

## Verification of the fixes

Offline probe (real evidence, known-quality answers): **3/8 wrong ->
1/8**. `tests/test_verification_service.py`: 14 -> 19 (five new
regressions covering each defect above). Deterministic backend suite:
**584 passing**. Frontend: **57 passing** (55 + 2 voice regressions).

## Honest limitations

- **A fluent fabrication built from plausible course vocabulary still
  passes word overlap** (probe case: an invented "buy an oscilloscope
  and register it in C9" policy scored 1.0). It was not genuinely caught
  before either -- the old config only "caught" it via the broken
  off-topic rule that rejected nearly everything. Catching it properly
  needs an LLM verification call; `VERIFICATION_MODEL` is still defined
  and still unused, deliberately, for quota reasons.
- **One question regressed once and could not be re-tested.** "List all
  the lectures for MATH 301" hit VERIF_FALLBACK in the final run having
  answered correctly earlier. A synthetic 24-lecture answer passes
  verification cleanly against the same evidence, so it was something in
  that specific generation -- but the Groq **daily** quota (200000 TPD)
  was exhausted before it could be reproduced. Re-run
  `scratchpad/diagnose.py` on a fresh quota day.
- **`RERANK_TOP_K=10` (raised from 5 in the previous pass) roughly
  doubles context tokens per request**, so the 200000 TPD daily cap is
  reached about twice as fast. That is the dial to turn if quota
  becomes the binding constraint; 8 still fixed the "list all lectures"
  case in testing.
- **Vague questions retrieve poorly.** "Who is my TA?" and "What happens
  if I miss a tutorial?" both pull `MATH301_Winter2025.pdf` as a generic
  attractor (a long syllabus with broad vocabulary). Explicit-course
  questions retrieve correctly. Genuinely ambiguous questions across 16
  enrolled courses arguably deserve a clarification prompt rather than a
  guess -- not built.

---

# GUC INBOX SYNC: PERSONAL MAIL AGENT (appended after the 2026-11-17 pass)

Design: `docs/superpowers/specs/2026-11-17-guc-email-sync-design.md`.
Plan: `docs/superpowers/plans/2026-11-17-guc-inbox-sync-agent.md`.

## Why an agent on the student's PC

GUC student mail is on GUC's own **Exchange Server 2019 CU15**
(`mail.guc.edu.eg`). There's no Microsoft 365 mailbox, IMAP/POP3 are
closed from outside, and EWS accepts NTLM only. EWS advertises a `Bearer`
challenge, but no issuer is configured; AD FS OAuth would need GUC IT.

The owner explicitly rejected storing a GUC password, or any
password-equivalent (NT hash / pass-the-hash), on the backend. **Never
implement either.** The chosen design is a standalone, deterministic
Python agent (`mail_agent/`) on the owner's own Windows PC:
- the password lives in Windows Credential Manager (`keyring`);
- the agent reads the Inbox over EWS, read-only;
- it pushes text to GUC Friend with a revocable ingest token.

**The GUC password never reaches the backend.**

## Backend (`backend/app/mail/`)

- `MailDatabase`: `mail_ingest_tokens` (SHA-256 only, one active per
  user), `mail_messages` (`UNIQUE(user_id, external_id)`) and
  `mail_chunks` (float32 BLOB embeddings), all in `guc_friend.db`.
  Never in `chroma_db/` or `knowledge_index.db`, and every query is
  scoped by `user_id`.
- `MailService`: ingest → chunk → embed with the already-loaded model.
  Search is a numpy cosine scan over one user's chunks with a per-user
  cache. Relevance needs score ≥ `MAIL_MIN_RELEVANCE` (0.55) **and**
  either a shared keyword or score ≥ 0.75. A course-code mismatch
  (CSEN 301 vs CSEN 401) always excludes, because bge-small rated
  unrelated GUC questions 0.58–0.65 against an email (measured).
- Routes:
  - `GET /mail/status`, `POST /mail/token` (shown once, revokes the
    old one), `DELETE /mail/token`, and `DELETE /mail` (deletes all mail
    **and** revokes the token);
  - agent-only `GET /mail/ingest/ping` and `POST /mail/ingest` (≤20
    emails; body ≤50k, attachment text ≤100k, ≤10 attachments).
  - The ingest token works **only** on the two ingest routes, and a JWT
    is rejected there (`app/mail/dependencies.py`).
- Pilot gate: `MAIL_SYNC_ALLOWED_EMAILS` (GUC Friend account emails).
  Empty = off. Ingest re-checks it too.
- Orchestrator: `mail_search` tool (knowledge/comparison pipelines only).
  - Mail goes in its own `MAIL_BLOCK_HEADER` block (data, not
    instructions), merged into the memory-guidance channel, and mail text
    joins the verification pool.
  - Mail evidence counts for the no-documents / insufficient-evidence
    gates.
  - Email citations `{type:"email", document: subject, sender,
    received_at, page:null}` are appended to `sources`; the `/ask`
    `Source` model gained optional `type`/`sender`/`received_at`, omitted from JSON when empty so document sources keep their exact old shape.
- **Bug fixed in passing (`app/ai/verification/service.py`):** a number
  ending a sentence kept its period ("C7.301." → `301.`), so a correct
  answer citing "C7.301" was flagged `number_mismatch` and replaced by
  the fallback. Now `.rstrip(".")`.

## Frontend

- `src/InboxPanel.jsx` is opened by an "Inbox" header button shown only
  when `/mail/status.available`.
  - It covers: create token (shown once, plus setup steps), replace,
    revoke, and "Delete all my email data" with an inline confirmation.
- Sources are still **not displayed** anywhere, a deliberate existing
  product choice (`App.test.jsx` asserts it). The answer names the
  sender and date itself.

## Agent (`mail_agent/`, own venv and `requirements.txt`)

`python -m guc_mail_agent setup | once | run | status | forget |
install-task | uninstall-task`.
- **Import and sync:** an initial import over `history_days` (default
  180), then incremental every 120 s from high-water mark − 10 min.
  - Already-uploaded ids are tracked locally, so mail is never
    re-downloaded.
  - Extending `history_days` triggers a one-time backfill.
  - At most 200 items per cycle.
  - A 422 batch is retried one by one, and only the bad email is
    skipped.
- **Lockout guard:** one rejected sign-in sets `needs_reconnect`, and the
  agent never signs in again until `setup`. exchangelib runs with
  `FailFast` (no retries). `setup` stores nothing if GUC rejects the
  password.
- **Attachments:** PDF/DOCX text, in memory, ≤15 MB.
- **Logs:** counts only, with third-party loggers at WARNING.
- **Task Scheduler:** at logon, restart every 1 min × 999, `pythonw -m
  guc_mail_agent run`.

## Testing

- Backend:
  - `test_mail_database.py` (6), `test_mail_service.py` (15),
    `test_mail_api.py` (9), `test_orchestrator_mail.py` (3, real Groq for
    one assertion; skips on a generation failure);
  - +1 verification regression test.
- Agent:
  - `mail_agent/tests` (30) with a fake keyring, no network;
  - `tests/test_end_to_end.py` (2), which needs the backend venv.
- Frontend: `InboxPanel.test.jsx` (6) + 2 App tests (66 total).
- Live (local): agent `SyncEngine` + `Uploader` over real HTTP into
  uvicorn.
  - 2 emails were uploaded and the 400-day-old one skipped; a re-run sent
    nothing.
  - The UI answered a question only a `.docx` attachment contained
    (verification PASS/HIGH).
  - Delete-all through the UI left 0 emails and the agent token at 401.
- **Not verified:** the real EWS sign-in against `mail.guc.edu.eg` (it
  needs the owner to type their own password into `setup`), and the
  username format (UPN vs `DOMAIN\user`).

## Deferred / known limits

- **Sign-up email code:** Ample email is enabled, but `can_send:false`
  (`paid_plan_required`). The owner must approve a paid plan first.
- **Deployed to Ample on 2026-11-18**, with a `sqlite_paths` key for
  `app/mail/database.py` and the `MAIL_SYNC_ALLOWED_EMAILS` env var.
- Deleted emails aren't mirrored.
- Inbox folder only.
- Search can pull in a second email from the same course that the answer
  doesn't use (it's still put in the prompt and cited).

## Website import via an Egypt relay (appended 2026-11-18)

The owner wanted students to type their GUC email and password into the
site and have the last 3 months imported, with nothing to install.

**GUC's mail server doesn't answer the Ample host** (US egress IP
104.156.229.161). Measured from `srv_4b213148`:
- `mail.guc.edu.eg` times out at 20, 25 and 60 s;
- `student.guc.edu.eg`, `www.guc.edu.eg`, Groq and example.com all
  answer;
- DNS resolves fine.

From the owner's PC in Egypt, mail answers at once. Signing in to the
student portal first doesn't help: it's a separate server (.181 vs .162).
So the server never talks to GUC mail itself.

- **`backend/app/mail/relay.py` (`ImportRelay`)** keeps import jobs **in
  memory only**. That works because uvicorn runs a single worker (see
  `start.sh`).
  - **Routes for students:** `POST /mail/import` takes `{guc_email,
    password (SecretStr), months 1-6}`; it needs the JWT, the allowlist and
    the `mail_import` rate tier (3/min). `GET /mail/import` returns the job
    status.
  - **Routes for the relay:** `POST /mail/relay/claim` (long-poll ≤25 s),
    `POST /mail/relay/jobs/{id}/emails` (an `IngestBatch` written into the
    job's user) and `POST /mail/relay/jobs/{id}/finish`.
  - **Relay token:** the relay authenticates with `gfr_...`. The server
    knows only its SHA-256 (`MAIL_RELAY_TOKEN_SHA256`); empty means the
    feature is off.
  - **Password handling:** the password goes to the relay exactly once, on
    claim, and is wiped in that same step. An unclaimed job fails after
    90 s and is wiped too, and a restart drops all jobs.
  - **Refusals and cancel:** `/mail/import` returns 503 while the relay
    hasn't polled in 60 s, so the password isn't sent then. Delete-all
    cancels a running import.
  - `/mail/status` gained `import_available`, `import_helper_online` and
    `import_job`.
- **`mail_agent/guc_mail_agent/relay.py` (`RelayWorker`)** handles each
  job:
  - one real EWS sign-in, never retried, so a wrong password fails at once
    with `wrong_password`;
  - newest-first, at most 3000 items, in batches of 20;
  - a 422 is retried one email at a time;
  - the password is dropped right after building the mailbox;
  - logs carry counts only.
- **CLI:**
  - `relay-setup`: creates the token in Credential Manager, writes the hash
    to `%APPDATA%\GUCFriendMailAgent\relay.json` and prints it;
  - `relay`;
  - `relay-install-task` (a separate Task Scheduler task, "GUC Friend Mail
    Relay");
  - `relay-uninstall-task`.
- **Frontend:** `InboxPanel` gained an "Import with your GUC sign-in" form.
  - Fields: email, password, and "how far back" (1/3/6 months).
  - It polls every 2 s while the job runs, clears the password after
    submit, and shows the server's reason on failure.
  - It warns that the GUC password opens the student's other GUC services
    too.
  - The agent-token section stays below it as "Keep it syncing
    automatically".
- **Tests:**
  - backend: `test_mail_relay.py` (13); deterministic suite 637 passed;
  - agent: `test_relay.py` (11), plus an e2e (relay → real backend app), 3
    passed;
  - frontend: 5 new `InboxPanel` tests, 71 total.
- **Live (local):** the real relay on the owner's PC signed in to
  `mail.guc.edu.eg` with a made-up account. GUC rejected it, and the UI
  showed "GUC rejected that email or password". This proves the network
  path and the auth-error mapping.
  - Not yet verified: a real successful import (it needs a real GUC
    password, which only the owner can type).
- **Setup gotchas found while deploying:**
  - **Admin-only logon task.** A `LogonTrigger` with no `<UserId>` means
    "any user", and creating that needs admin ("Access is denied").
    `scheduler.build_task_xml` now names the current user in the trigger
    and the principal, which also fixes the sync agent's `install-task`.
  - **Packaged-app AppData redirect.** The Claude desktop app is an
    MSIX-packaged app, so anything Claude runs writes `%APPDATA%` into the
    app's private copy, which Task Scheduler can't see (the task exits
    with code 2: "Relay not set up"). Fix: run `relay-setup` / `setup` from
    a plain terminal. If Claude has to run it, run it through a one-off
    scheduled task.
  - **Credential Manager isn't redirected.**
- **Limits:**
  - The relay PC must be on for imports to work.
  - Every student's password passes through that PC's memory (fine for a
    pilot, not for the whole university).
  - Long-term options: Egyptian hosting (test reachability first), or GUC
    IT approval through AD FS.

---

# NATURAL ASSISTANT: LESS STRICT, SMARTER (appended 2026-11-18)

Design: `docs/superpowers/specs/2026-11-18-natural-assistant-design.md`.
Plan: `docs/superpowers/plans/2026-11-18-natural-assistant.md`. The owner
asked for a real conversational assistant, with **speed and fluidity
ranked above any feature**.

- **Prompt (`app/llm/provider.py`)** is rewritten and shorter. It
  distinguishes two kinds of question:
  - **General:** answered freely from model knowledge.
  - **GUC-specific:** documents, email and memory come first. A fact that
    isn't covered may be guessed, but only after the exact marker
    `GUESS_MARKER` ("I couldn't find this in the GUC documents — my best
    guess:"), plus who to confirm with.
  - Kept or added:
    - the injection rule is kept;
    - today's date goes in the system message;
    - it replies in the student's language;
    - it asks one clarifying question when a question is genuinely
      ambiguous.
  - Empty context is sent as "(no GUC documents matched this question)".
- **Greetings/small talk:** the model now writes a streamed reply
  (`SMALL_TALK_GUIDANCE`).
  - No retrieval or memory lookup happens.
  - The canned `GREETING_RESPONSE`/`CASUAL_RESPONSE` are only the fallback
    when generation fails.
- **No pre-generation refusal.** Previously, both the "no documents" and
  the "insufficient evidence" gates returned `NO_INFORMATION_ANSWER`. They
  now set `general_mode`:
  - the context is emptied and `NO_EVIDENCE_GUIDANCE` is added;
  - verification is skipped;
  - `verification = {"status": "GENERAL", "overlap": 0.0}`, confidence is
    MEDIUM, sources are `[]`.

  The frontend hides the "could not be verified" badge for `GENERAL`.
- **Verification labels, never replaces.** `_generate_with_verification`
  makes exactly one model call. The REVISE regeneration loop and the
  `VERIFICATION_FALLBACK_ANSWER` swap are gone (that saves one Groq call
  on `/ask`), along with `_build_revision_guidance`. Sources are no longer
  dropped on FALLBACK.
- **UNSUPPORTED is reported as GENERAL.** An UNSUPPORTED result means the
  answer shares almost nothing with the retrieved docs: either general
  knowledge for a question that happened to match an unrelated course
  page, or a guess the answer labels itself.
  `_treat_unsupported_as_general()` reports it as `GENERAL` with no
  document sources; email sources are kept.
- **Verification was the hidden post-answer wait.** On the server it ran
  4–6 s after streaming finished, while the composer stayed locked
  waiting for `done`. Cause:
  - `_SemanticGrounding` embedded up to 150 evidence "sentences";
  - bullet lists without full stops made ~1000-char units, and the ONNX
    batch is padded to the longest one;
  - cosine was computed in pure Python.

  Fix:
  - keep only the 16 units sharing the most words with the answer;
  - cap each unit at 200 chars;
  - do the check as one numpy matrix product.

  Measured: 1.25 s → 0.19–0.28 s locally. All 25 verification tests
  still pass.
- **Config:**
  - `MAX_HISTORY_MESSAGES` goes from 8 to 16;
  - new `HISTORY_MESSAGE_MAX_CHARS=1200` (each re-sent turn is capped);
  - new `LLM_REASONING_EFFORT=low`, sent as `reasoning_effort` for
    gpt-oss/qwen3 only (`reasoning_kwargs()`). Reasoning happens before
    the first visible word, so it sets the wait.
- **Tests:**
  - `tests/test_prompt.py` (7);
  - `tests/test_orchestrator_natural.py` (6, with a stand-in LLM, no
    Groq);
  - frontend GENERAL-badge test.

  Results: deterministic backend 650 passed; frontend 72 passed.

## The real cause of slowness: Groq's free-tier token cap

Measured 2026-11-18 via the `x-ratelimit-*` response headers:
- every chat model on this Groq account (`gpt-oss-120b`, `gpt-oss-20b`,
  `qwen3.8-27b`) is capped at **8,000 tokens per minute**, shared by
  every user;
- one document-backed answer uses about 4–5k tokens;
- from the second question in a minute on, the Groq SDK silently waits on
  429s (`max_retries`), which is where the 10–30 s first-token times come
  from. The server logs show `generation_ms` from 1.2 s up to 30 s for
  similar questions.

Only a Groq plan upgrade fixes this; trimming tokens only helps at the
margin.

## Local knowledge base changed: evaluation baseline no longer matches

The local `knowledge_index.db` and `chroma_db/` were already modified in
the working tree when this session started. They now hold 64 documents
(course pages, syllabi), and **no longer contain the CSEN202 assignment
or the make-up exam schedules** that RET-005/6/7, EM-*, MDF-002, MD-001
and XD-001 expect. The offline evaluation therefore drops to 86.2%, with
Recall@3 at 52.9%. That is a data change, not a code regression. The
baseline was deliberately **not** re-saved. Decide whether to re-ingest
those documents or rewrite the retrieval cases against the new corpus.

---

# VOICE OVERHAUL (appended 2026-11-18)

Design: `docs/superpowers/specs/2026-11-18-voice-overhaul-design.md`.
Plan: `docs/superpowers/plans/2026-11-18-voice-overhaul.md`. Summary in
`docs/VOICE.md`.

**Accuracy:**
- `pcm-recorder.js`: a persistent ScriptProcessor recorder with a 600 ms
  pre-roll that outputs 16 kHz WAV. The controller creates it **once** per
  session and calls `dispose()` on stop.
- `app/voice/stt_quality.py`: `build_whisper_prompt(context)` and
  `clean_transcript(text, segments)`. `STTResult.segments` is new, and
  providers' `transcribe(..., prompt=None)`.
- `/voice/stt` reads the `X-STT-Context` header (URI-encoded, ≤600 chars).

**Fluidity:**
- `speaker.js`: `createBrowserSpeaker`, `createSpeechPlayer` (browser
  voice, falling back to `/voice/tts`) and `cleanForSpeech`.
- The playback queue takes an injectable `play`, and the controller takes
  `speechPlayer`.
- `QuestionRequest.mode` is `"text"` or `"voice"`, and
  `process_message_stream(reply_mode=)` adds `VOICE_REPLY_GUIDANCE`.

**Measured:**
- Groq Orpheus TTS on the free plan is **100 requests a day and 1,200
  chars a minute** (`x-ratelimit-*`), which is why the browser voice was
  chosen.
- Whisper allows 2,000 requests a day; v3 takes ~0.9 s, turbo ~0.34 s.
- Live: a clipped start changed meaning; context fixed name spelling; noise
  was "." and is now dropped.

**Tests:**
- backend: `test_voice_stt_quality.py` (12), plus 3 voice-mode orchestrator
  tests; deterministic suite 665 passed;
- frontend: pcm-recorder (7), speaker (12), controller (+3), VoiceMode
  (+4), App (+1); 99 passed.

**Not verified:** a real microphone conversation (the owner must test).
Whether `speechSynthesis` output is echo-cancelled by the browser is
hardware-dependent. The existing echo gate and 400 ms guard still apply.
