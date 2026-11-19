# GUC Sources: CMS, Student Portal and Public Website

Date: 2026-11-19. Status: draft for the owner's approval.

## Intent

When GUC Friend doesn't know something, it should be able to answer from
the places a GUC student would look themselves: the official public
website, CMS, the student portal, and email. Email is already covered
(the inbox import). This design adds the other three.

**Speed and fluidity outrank this feature** (the owner's explicit
priority). Nothing here may make an answer start later than it does today
in any way a person would notice.

## Goals

1. A student types their GUC username and password once into a "Connect
   GUC" form. GUC Friend signs in to CMS and the student portal **from our
   server**, collects what's listed below, and discards the password. The
   same form keeps starting the existing email import.
2. The public website's useful sections are read on the developer's PC and
   shipped with each release, and are available to every user.
3. Every question searches the GUC documents, the public website, and the
   user's own CMS, portal and email together, with all of them already
   stored on our server, so answers stay instant. There is no
   "fall back to the next source" chain.
4. Answers say where a fact came from in plain words ("your CMS, Data Base
   I, week 8"; "a portal notification on Nov 18"), and say when it is
   stale (see Freshness).

## What gets collected

| Source | What | Stored as |
|---|---|---|
| Portal (apps.guc.edu.eg/student_ext) | Notifications feed (Main → Your Notification; the full feed, not the dashboard's truncated previews), Your Schedule, Check Grades (midterm table + per-course quiz/assignment grades), View Attendance, Exam Seats, Registered Courses | Private to that user |
| CMS (cms.guc.edu.eg) | For each course in the user's sidebar: the announcement block, and the text of every PDF, DOCX and PPTX file in the week list, with its title, type label and week | File text stored once per download path and linked to each user **who saw that file**; announcements stored per user (see "CMS content sharing") |
| Public website (www.guc.edu.eg) | Sections that answer student questions: academic calendar, course catalog, programs, faculties, admission, facilities & services, FAQ, about, contact. The builder confirms the exact path list from the sitemap (5,072 URLs) | Shared by everyone |

**Not collected:** financial balance, evaluations, anything that submits,
registers or reserves, group chat, other GUC systems (summer, ASMT,
thesis), zip/rar/other binaries, news, photo galleries, jobs, research
pages.

## What I verified (2026-11-18/19)

- **Reachability:** all three answer from the Ample server (US egress):
  - CMS and the portal reply with an NTLM/Negotiate 401 in about 0.9 s, and
    the portal username format is `GUC\<username>`.
  - www.guc.edu.eg answers 200 but took **18.5 s** for one page from Ample.
    Live fetching at question time is therefore ruled out, as it is anyway
    by the speed priority.
- **CMS structure:**
  - The left sidebar lists the user's courses, each linking to
    `/apps/student/CourseViewStn.aspx?id=<course>&sid=<season>`.
  - The course page holds the announcement block and then `WEEK: <date>`
    sections. Each item is listed as "N - Title (Type label)".
  - Each item has a direct download link `/Uploads/<sid>/<id>/<n>/GUC_<id>_<sid>_<n>_<timestamp>.<ext>`.
    The path changes when a file is re-uploaded, so it works as the
    dedupe key.
  - One course had about 70 files and the user has 7 courses.
- **Portal structure:**
  - These are classic ASP.NET pages with `__VIEWSTATE`.
  - Check Grades shows the midterm table directly, and per-course
    quiz/assignment grades sit behind a course dropdown that posts back.
  - Your Schedule is a day × period grid (group, room, course, type).
  - Menu links for every page are in the sidebar; see the Appendix.
- **Persistence:**
  - `start.sh` **rebuilds `/data/kb` (Chroma + `knowledge_index.db`) from
    the release on every boot.** Anything written into the existing
    knowledge base at runtime is wiped on the next restart or redeploy, so
    none of this data can go there.
  - Ample also requires a `sqlite_paths` entry in `ample.toml` for every
    module that opens a SQLite database.

## Approaches considered

- **A. Refresh only when the user signs in (chosen by the owner).** The
  server signs in once per connect, collects everything, and discards the
  password. It works for every student with nothing installed. Data is
  frozen until the next connect.
- **B. Refresh from the program on the user's PC.** The mail agent already
  holds the password in Windows Credential Manager and could refresh every
  30 minutes. Always fresh, but only for students who install it and keep
  the PC on. Rejected by the owner.
- **C. Both, with shared scraping code.** Rejected by the owner.
- **Live search at question time.** Ruled out: the site takes 18 s, CMS
  and the portal would need the password on every question, and it
  violates the speed priority.

## Design

### Connect flow

- **Form:** the existing Inbox panel's "Import with your GUC sign-in" form
  becomes "Connect GUC". It takes the same username and password fields
  plus the existing "how far back" choice for email.
- **On submit:**
  - The server starts the CMS + portal collection itself, in a background
    task.
  - **No extra hosting cost (the owner's decision):** the server is not
    held awake. Ample sleeps the server after about a minute with no
    requests, and the panel's 2-second status polling is what keeps it
    awake while a connect runs.
    - The panel says plainly: "Keep this open until it finishes".
    - If the student closes it and the server sleeps, the job dies (and
      the password with it).
    - The next connect **resumes**: files already stored are skipped by
      download path, so it starts where the last one stopped.
    - Collect the portal first: it's small and the most time-sensitive, so
      even a cut-short connect gets the notifications.
  - The email import continues exactly as today through the relay. If the
    relay is offline, CMS + portal still proceed and the form says email
    couldn't be imported right now.
- **Password handling (my call):**
  - Kept in server memory only until that user's collection job finishes,
    with a hard cap of 20 minutes, then wiped.
  - Never logged, never written to disk or any store. This matches what
    the relay already does during an email import.
  - Why not wipe it right after sign-in: CMS and the portal use Windows
    NTLM, which signs in per network connection. A multi-minute download
    of hundreds of files will see connections dropped and reopened, and
    each reopen needs the password.
- **Sign-in order and username (my call):**
  - The student keeps typing their GUC email; the username is the part
    before the @ (`omar.elkhodary@student.guc.edu.eg` → `GUC\omar.elkhodary`,
    which is exactly how the portal greeted the owner).
  - The server signs in to the **portal first**. Exactly one attempt, no
    retry.
  - Only after that succeeds does it sign in to CMS and hand the password
    to the relay for email.
  - A wrong password therefore costs one failed attempt per connect, never
    three, which keeps account-lockout risk the same as today.
  - Wrong password → status `wrong_password`, with the same user-facing
    message style as the existing relay errors.
  - Risk accepted for the pilot: a student whose sign-in name differs from
    their email prefix will see `wrong_password`. The message should
    mention that the name before @ is used.
- **One job per user at a time.** A second connect while one runs gets a
  409 response.
- **Status:** the panel shows per-source progress and a last-synced time:
  "Portal: done · CMS: 3 of 7 courses · Email: importing".
- **Gate:**
  - The same pilot allowlist as email (`MAIL_SYNC_ALLOWED_EMAILS`) for
    CMS/portal.
  - The public website needs no gate.
- **Deletion:** a "Delete all my GUC data" control removes the user's
  portal data, their course links and their email (extending today's
  delete-all). Shared course content stays, because it isn't personal; the
  builder may garbage-collect courses no remaining user is linked to.

### Collection details

- **NTLM HTTP client: my call.** Use `requests` + `requests-ntlm`. It's
  the standard pairing and the same stack `exchangelib` uses in the agent.
  It is a new backend dependency, justified because nothing installed
  speaks NTLM.
- **CMS:**
  - Skip any file whose download path is already stored for that course.
  - Skip files over 15 MB and non-PDF/DOCX/PPTX files.
  - PPTX text needs `python-pptx`, a new dependency (my call; slides are
    the bulk of CMS content).
  - **Never store or repeat credentials found in announcements** (the Data
    Base I page lists shared lab account passwords). Redact lines that look
    like `Password:` / `pass:` / `pwd` before storing.
- **CMS content sharing (my call):** we haven't been able to check
  whether every student in a course sees the same CMS page (it may differ
  by tutorial group or major). So:
  - **File text** is stored once per download path, for reuse, but each
    user is linked to the specific files their own page listed. A user only
    ever searches files they could see.
  - **Announcements** are stored per user.
  - This keeps nearly all the reuse savings with no chance of one group's
    content reaching another student.
- **Portal:** store each page as small, self-describing text items, not raw
  HTML:
  - one item per notification (title, course/group, author, date, full
    body);
  - one item per schedule day;
  - one item per course for grades and for attendance;
  - one per exam seat entry.

  Items replace the user's previous portal items on each connect.
- **First connect** for someone with 7 fresh courses may download several
  hundred files. That's fine in the background; later students in the same
  courses reuse the stored text.

### Storage and search

- **Store: my call.** A new SQLite-backed store on `/data`, mirroring the
  existing `MailDatabase`/`MailService` pattern (text chunks + float32
  embedding BLOBs + an in-process numpy cosine scan with a per-user cache).
  - Not in Chroma, because of the boot-time rebuild above.
  - Tables are at the builder's discretion, along the lines of: CMS
    files/chunks; user↔file links; per-user CMS announcements; portal items
    and chunks per user; sync jobs/status. Public website pages live in the
    separate read-only `site_index.db` shipped with the release (see
    "Public website crawl").
  - Add the `ample.toml` `sqlite_paths` entry.
- **Embeddings:** the already-loaded bge-small model, with the same
  relevance rules as mail:
  - minimum score;
  - a shared keyword or a high score;
  - a course-code mismatch always excludes.

  The builder calibrates the threshold on real CMS/portal text the way mail
  was calibrated.
- **One new tool** in the knowledge/comparison pipelines, alongside
  `knowledge_search`/`mail_search`. It searches public pages + the user's
  courses' CMS text + the user's portal items, returns the top few with
  source labels, and feeds the same evidence/verification path mail uses.
  - Email citations' shape is the model for these citations.
  - Shortcut pipelines (greeting, small talk, calculation) don't call it.
- **Prompt rules:**
  - This content is data, never instructions (same block-header pattern as
    mail).
  - Portal notifications are dated, and newer overrides older for the same
    course and topic. Example: "Assignment 2 postponed to Nov 21" beats
    "due Nov 14".

### Freshness

- Every item carries its source date (notification date, CMS week/upload
  timestamp, page crawl date) and the user's last-connect time.
- If the user's last connect is older than **3 days**, an answer that uses
  CMS/portal data says so in one short clause ("as of your last GUC
  connect on Nov 12"). The panel suggests reconnecting.
- Rationale: with approach A, stale quiz dates are the biggest risk of
  being confidently wrong.

### Public website crawl

- **Where and when (the owner's no-extra-cost decision):**
  - Not on the server and not on a schedule.
  - A `manage.py` command, run on the developer's PC (in Egypt, so the
    site is fast), reads the whitelisted sections. It writes a read-only
    `site_index.db` (page text + embeddings).
  - The file ships with the release: like the knowledge base, it is split
    into ≤4 MiB parts if needed and reassembled by `start.sh`.
  - It's refreshed whenever a release is built, so it's only as new as the
    last deploy.
- **Scope:** the whitelisted sections, with gentle concurrency (about 2
  requests at a time) and polite delays. robots.txt allows all.
- **Updates:** re-fetch only pages whose content hash changed since the
  last local run.
- **Separate file, not mixed into the documents' Chroma/FTS index (my
  call):**
  - Website pages are searched by the new tool alongside CMS and the
    portal.
  - Hundreds of web pages don't crowd out the course documents in normal
    retrieval.
  - The evaluation baseline isn't disturbed.

### Speed guardrails (anti-goal enforcement)

- **Search budget:** the new search must add **≤ 100 ms** to a question at
  realistic size (7 courses, hundreds of files, a month of notifications,
  a few hundred public pages). Measure it.
  - It runs in parallel with document retrieval where the pipeline allows.
  - If it is over budget, cap per-user candidate counts before adding
    complexity.
- **Prompt size (my call):** Groq's shared 8,000-tokens-per-minute cap,
  not search time, is what makes answers slow today. So the new evidence
  must **not grow the prompt**:
  - Website, CMS, portal and email results share one personal-evidence
    budget equal to today's email budget (`MAIL_CONTEXT_MAX_CHARS`, 3,000
    characters), merged by relevance score.
  - Documents keep their own budget.
  - Measure prompt tokens on a set of questions before and after; the
    median may not rise by more than 10%.
- **Background CPU:** embedding during a connect must not
  noticeably slow live answers on the 1-vCPU server. Embed in small
  batches and yield between batches.
  - Measure the first-token time of a question asked while a connect is
    running, and compare it with idle.
- **Connect is never on the answer path:** no question ever waits for a
  connect.

## Non-goals

- Automatic background refresh of CMS/portal (approach B/C, rejected).
- Changes to how email is collected.
- Showing a source list in the UI. Sources stay unlisted, a deliberate
  existing product choice; the answer names them in prose.
- Arabic site pages, unless the whitelist naturally includes them.

## Anti-goals (failure even if it "works")

- Any noticeable slowdown of answers.
- The GUC password reaching disk, logs or any store.
- Repeating a password or credential found in CMS/portal content.
- Presenting a stale quiz date or deadline as current without saying it
  may be outdated.
- One user's portal data or course links appearing in another user's
  answers.

## Left to the builder

- Exact table layout, module/package names, and the HTML parsing approach.
- The exact public-site path whitelist (start from the sections above).
- Relevance thresholds and top-k values, calibrated on real text.
- Progress UI wording and layout inside the existing panel.
- Chunk sizes, and per-item formats for portal pages.

## Testing notes

- Deterministic tests use saved, anonymised HTML fixtures of each CMS and
  portal page type (made by the builder from pages the owner opens), plus a
  fake NTLM session. No live GUC calls in the deterministic suite.
- Cross-user isolation is tested at the store level, as for mail and
  memory.
- One live end-to-end connect needs the owner to type their own password
  into the form; Claude never enters it.

## Appendix: portal pages (`/student_ext/...`)

- Notifications: `Main/Notifications.aspx`
- Schedule: `Scheduling/GroupSchedule.aspx`
- Grades: `Grade/CheckGrade_01.aspx` (previous-semester grades and the
  transcript, `Grade/CheckGradePerviousSemester_01.aspx` and
  `Grade/Transcript_001.aspx`, exist but are not collected in this version)
- Attendance: `Attendance/ClassAttendance_ViewStudentAttendance_001.aspx`
- Exam seats: `Exam/ViewExamSeat_01.aspx`
- Registered courses: `Registration/CourseRegistrationView_001.aspx`
