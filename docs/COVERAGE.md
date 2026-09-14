# GUC Friend — Knowledge Coverage

_Last audited: 2026-09-10 (Phase 12)_

This document is deliberately blunt about one thing: **GUC Friend's
retrieval/reasoning architecture is general, but its knowledge base is
not.** The system can only answer from the documents that have actually
been ingested. Today that is **6 real documents (~79 chunks) plus 1
manual note**. Most GUC topics a student might ask about are simply not
in the corpus yet, and for those the honest, intended behaviour is:

> "I couldn't find enough official GUC information to answer that."

That is a feature, not a gap in the code. Adding coverage is a data
task (`python manage.py ingest <file>`), not a code change.

## Current corpus

| Document | Type | Chunks | What it covers |
|---|---|---|---|
| `MATH301_Winter2025.pdf` | syllabus | 13 | MATH 301 — content, grading, attendance, prerequisites (Winter 2025) |
| `(_CSEN202_) 3 - Practice Assignment 8 Solution ...pdf` | assignment solution | 17 | One CSEN 202 practice assignment + worked solution |
| `Remarking regulations (2).pdf` | regulation | 4 | The remarking / re-correction request process and fees |
| `Make up exams schedule for Spring courses_Sep 2026_V1.2.pdf` | schedule | 33 | Spring make-up exam dates/rooms (general) |
| `Architecture Make up exam schedule for spring courses Sep 2026_1.1.pdf` | schedule | 3 | Spring make-up exam schedule (Architecture-specific) |
| `Summer 2026 R2 Finals V1.1.pdf` | schedule | 9 | Summer 2026 round-2 finals schedule |
| `manual:Test Information` | manual note | 1 | A single hand-added development/test note |

## Domain coverage

| Domain | Status | Notes |
|---|---|---|
| **Specific course info (MATH 301)** | **COVERED** | Full syllabus indexed — content, grading, attendance, prerequisites. |
| **Specific course info (CSEN 202)** | **PARTIAL** | Only one practice assignment + solution. No syllabus, no grading/attendance policy. |
| **Any other course** | **MISSING** | No other course has any document. A question about CSEN 301, PHYS 101, etc. will honestly return no information. |
| **Exam schedules (make-up / Spring / Summer finals)** | **PARTIAL** | Three specific schedules are indexed. Other terms, midterms, and regular finals are not. |
| **Remarking / re-correction** | **COVERED** | The remarking regulation document is indexed. |
| **Other academic regulations** (probation, GPA rules, credit-hour rules, graduation requirements, course withdrawal, transfer) | **MISSING** | No regulation document beyond remarking. Graduation-conditional questions will plan correctly but find no evidence. |
| **Administrative procedures** (registration, add/drop, fee payment, ID cards, transcripts, petitions) | **MISSING** | No document. |
| **Campus / facilities** (library hours, labs, clinics, transportation, dining, buildings) | **MISSING** | No document. |
| **Admissions** (application, entry requirements, tuition, scholarships) | **MISSING** | No document. |
| **Faculty / department / program structure** | **MISSING** | The knowledge model supports a faculty→department→program hierarchy; the corpus populates none of it. |
| **Events / announcements / academic calendar** | **MISSING** | No document (the three schedules are the closest thing, and they are narrow). |
| **Historical / superseded policy** ("what was the rule last year") | **MISSING** | The supersession mechanism is real and tested, but the current corpus has zero superseding pairs. |
| **Personalised answers** (your major, your preferences, your stated goals) | **COVERED (per-user, opt-in)** | Advanced Memory remembers facts a user states about themselves and uses them to personalise phrasing/relevance. It never invents facts and never overrides GUC documents. |
| **Calculations** (percentages, GPA-style arithmetic, unit conversions) | **COVERED** | Deterministic calculator, no knowledge base needed. |
| **Greetings / small talk** | **COVERED** | Handled without retrieval. |
| **Non-GUC general knowledge** ("who won the World Cup") | **OUT OF SCOPE (by design)** | Routed as a knowledge question, finds nothing, and honestly declines rather than answering from the model's general knowledge. |

## What this means for launch

GUC Friend is **safe to use** with this corpus: it will not fabricate
policy, and it declines cleanly when it lacks evidence. But it is **not
broadly useful** yet — a student asking about registration, graduation
rules, library hours, or most courses will get "I couldn't find enough
official GUC information."

The single highest-leverage pre-launch action is **ingesting more real
GUC documents** (academic regulations, the student handbook, the
academic calendar, more course syllabi). No code change is required for
any of it.
