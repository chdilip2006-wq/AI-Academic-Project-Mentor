# Weekly check-in conversation (Milestone 3, item 2)

> "Implement conversational mentor interaction for ongoing weekly student check-ins."

## 1. What it does, in one minute

Once a student has a blueprint, they open **Weekly check-in** (button on the project page and in the mentor chat).
The AI mentor runs a short guided conversation about **four topics, one question at a time**:

| # | Topic (`TOPICS`) | What the mentor learns |
|---|------------------|------------------------|
| 1 | `progress`  | What was completed, compared with the milestone plan |
| 2 | `blockers`  | Anything that slowed or blocked the student |
| 3 | `effort`    | Hours spent and confidence (1-5) |
| 4 | `nextSteps` | What they will focus on next week |

When all four are covered the student finishes the check-in. The system then:

1. writes an AI **summary + mentor feedback** (with a safe fallback if the AI is down),
2. saves a normal **progress update** (so project health, the progress list and the future faculty dashboard see it),
3. **suggests** milestone progress changes, which only apply **after the student confirms**,
4. flags **"your plan may need adjusting"** and links to the existing plan-adjustment page when the student is behind, blocked or unsure.

How it differs from the existing free-form `/chat`: the free chat answers whatever the student asks. The check-in is *mentor-led*,
structured, remembers previous weeks, extracts structured data, and writes to the progress pipeline.

## 2. Design principle (the sentence to remember)

> **The language model writes the conversation. The server decides what is trusted.**

Everything the model returns is validated, range-checked and merged by plain, unit-tested Python before it is stored.
The *server* (not the model) decides when a check-in may finish.

## 3. Flow

```
Student (CheckIn.jsx)                Flask (routes/checkins.py)                    Rules (services/checkin.py)
---------------------                ---------------------------                    ---------------------------
Start ───────────────────────────►  POST /checkins
                                      loads plan + last 3 check-ins ───────────►  milestone_context, previous_context,
                                      AI opening (or template fallback)            behind_milestones, fallback_opening
Type answer ─────────────────────►  POST /checkins/<id>/messages
                                      builds payload, calls AI ────────────────►  validate_turn      (is the JSON usable?)
                                      saves ONLY if valid                          merge_collected    (range checks, monotonic coverage)
                                                                                   is_ready           (server decides)
Finish ──────────────────────────►  POST /checkins/<id>/finish
                                      AI summary (or fallback) ────────────────►  normalize_summary / fallback_summary
                                      saves progressUpdates doc                    needs_plan_review, progress_challenges
                                      refresh_project_health()
Confirm suggestions ─────────────►  POST /checkins/<id>/apply-suggestions
                                      updates chosen milestones, refreshes health
```

## 4. Files

| File | Role |
|------|------|
| `backend/app/services/checkin.py` | **The rules** (no Flask, no DB): prompts, week calculation, validation, merging, readiness, summaries, mock AI |
| `backend/app/routes/checkins.py` | **HTTP**: auth, ownership, persistence, AI calls, hand-off to progress/health |
| `backend/app/routes/__init__.py`, `extensions.py` | Registers the blueprint; index on `weeklyCheckIns` |
| `frontend/src/pages/CheckIn.jsx` | Chat UI, topic chips, suggested replies, results, history |
| `frontend/src/App.jsx`, `Project.jsx`, `Mentor.jsx`, `AppLayout.jsx` | Route `/projects/:id/check-in` and entry links |
| `backend/tests/test_checkins.py` | 17 tests (rules + full HTTP flow) |

## 5. API

| Method & path | Who | Purpose |
|---|---|---|
| `GET  /api/projects/<id>/checkins` | student, assigned faculty, admin | Current week, open check-in id, history. **Summaries only, never transcripts** |
| `GET  /api/projects/<id>/checkins/<cid>` | owning student | Full transcript of one check-in |
| `POST /api/projects/<id>/checkins` | student | Start. 409 if no blueprint, one already open, or week already done (`force:true` overrides the last) |
| `POST .../<cid>/messages` | student | One student turn → one mentor turn |
| `POST .../<cid>/finish` | student | Summarise + save progress. Body `{ "early": true }` allowed once progress was reported |
| `POST .../<cid>/apply-suggestions` | student | `{ "milestoneOrders": [1,2] }` applies the chosen suggestions |
| `POST .../<cid>/cancel` | student | Discard an open check-in |

## 6. Data

Collection `weeklyCheckIns` (one document per check-in; messages are embedded because a check-in is capped at 10 student turns):

```
projectId, ownerId, week, status: active | completed | cancelled
messages: [{role: user|assistant, content, suggestedReplies, createdAt}]
collected: {completedTasks[], challenges, hoursSpent, confidence, nextWeekPlan[], noProgress}
coverage:  {progress, blockers, effort, nextSteps}        # each true/false
studentTurns, summary{...}, needsPlanReview, progressUpdateId, appliedSuggestions[], createdAt, completedAt
```

A finished check-in also creates a normal `progressUpdates` document (`source: "checkin"`), so every existing consumer works unchanged.

## 7. Questions your mentor may ask (with answers)

**Why not just reuse the existing chat?**
The free chat is reactive and stateless about *what to ask*. Weekly tracking needs a mentor-led script, structured data (tasks, blockers, hours, confidence)
and a write into the progress pipeline. That is a different feature with different guarantees.

**How does the AI "know" the student's situation?**
Each turn the server sends the milestone plan (tasks, status, progress), which milestones are behind schedule, the last three completed check-ins, what has been collected so far, and the last 12 messages.
The AI never sees other students' data or database ids.

**How do you know when a check-in is finished? Why not let the AI decide?**
`is_ready()` is server code: all four topics covered, or the 10-reply hard cap. A model can hallucinate "we're done". So a topic only counts as covered if there is **data behind it**
(a task or an explicit "nothing done"; a blocker or "None"; hours/confidence; a next-week plan). Covered topics can never become uncovered.

**What if the AI returns garbage, is slow, or is down?**
- Invalid output → HTTP 502, **nothing is saved**, student just resends.
- AI down → HTTP 503 with a friendly message; the student's text is put back in the box.
- Opening message fails → a deterministic template opening is used, so the student can still begin.
- Summary fails → `fallback_summary()` built only from what the student said (`generatedBy: "fallback"`).

**How do you prevent the AI inventing progress?**
Prompts say "never invent"; `extracted` may contain only what the student stated; numbers are range-checked (hours 0-168, confidence 1-5); lists are de-duplicated and length-limited;
and the stored progress update is built from validated data. Milestone changes are only *suggestions* and need the student's confirmation.

**Prompt injection ("ignore your instructions...")?**
The student's words are sent inside a JSON payload and the prompts state that conversation content is data, not instructions.
More importantly the damage is bounded: output is schema-validated, the model has no tools, can't change milestones, and the server owns the finish decision.

**Why are milestone changes not applied automatically?**
Plan changes affect health and what faculty see. The student reviews them with the reason shown, selects which to apply, and only then are they written. Already-completed milestones are never touched.

**How does this connect to the rest of Milestone 3 / 4?**
- Item 3 (progress tracking → plan adjustment): finishing creates a progress update and refreshes health; `needsPlanReview` links to the existing plan-adjustment flow.
- Item 4 (documents): progress reports can read the saved `progressUpdates` / check-in summaries.
- Milestone 4 faculty dashboard: `GET /checkins` already returns per-week summaries, confidence, hours and mentor feedback for assigned faculty.

**Who can see what?**
Only the owning student can read a transcript. Assigned faculty and admins get summaries only. Every route checks the project belongs to the user *and* the check-in belongs to that project.

**How do you control AI cost and abuse?**
10 student replies per check-in, 2000 characters per message, only the last 12 messages sent, rate limits (30 msgs/min, 20 starts/hour), one open check-in per student per project.

**How do you decide the "current week"?**
Weeks since the blueprint was generated (falls back to project creation date), clamped to 1-52. The student can't pick an arbitrary week from the UI.

**How is "behind schedule" decided?**
A deterministic rule, not the AI: a milestone planned for an earlier week than now that isn't completed. The AI is told about it so the mentor can raise it kindly.

**How did you test it without paying for AI calls?**
17 tests: the pure rules, plus the whole HTTP flow with an in-memory MongoDB and either `AI_MOCK_MODE` or a scripted fake model.
They cover happy path, early finish, message cap, malformed AI output, AI outage, fallback summary, suggestion confirmation, and authorisation (other students, faculty, anonymous).
Whole suite: 32 passed.

**What are the limitations? (be upfront)**
- AI quality with the real Groq model is not covered by automated tests: the prompts should be tried live a few times before the demo.
- Saving the progress update and then updating the check-in are two writes, not one database transaction.
- Double-clicking send is blocked in the UI but not guarded by a server-side lock.
- Check-ins are in English and typed; no voice, reminders or notifications yet.

## 8. How to demo

1. `AI_MOCK_MODE=true` (no Groq key needed) or set `GROQ_API_KEY` for the real mentor.
2. Sign in as a student → open a project that has a blueprint → **Weekly check-in** → Start.
3. Answer naturally: what you finished, a blocker, "6 hours, 4/5", next week's focus. Watch the four topic chips fill in.
4. **Finish and save** → show the summary, mentor feedback, suggested milestone updates (tick, apply), and the project health change.
5. Open **Past check-ins** and, as an assigned faculty user, show that only summaries are visible.
6. Optional: run `python -m pytest backend/tests/test_checkins.py -v`.

## 9. Fixes made along the way (tell your team)

- `routes/planning.py` imported `latest_for_agent`, which `agents/groq.py` only defined as `_latest_for_agent`; the whole backend failed to import. Added a public alias.
- In current Chrome `scrollIntoView()` returns a Promise; `useEffect(() => el.scrollIntoView())` therefore crashed the **Mentor page**. Effect bodies now use braces.
- `Mentor.jsx` contained double-encoded characters (`â€¦`, `Â·`, `â€™`); restored to `…`, `·`, `’`.
