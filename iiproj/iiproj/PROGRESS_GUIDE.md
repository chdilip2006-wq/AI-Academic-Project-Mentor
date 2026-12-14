# Progress tracking and plan adjustment (Milestone 3, item 3)

> "Build progress tracking: student updates trigger plan adjustments via the agent pipeline."

## 1. What it does

A new **Progress roadmap** page (`/projects/:id/progress`) shows the plan as a week-by-week roadmap:

- **Pace bars**: your progress vs the planned pace, plus the project health label.
- **Milestone cards** with a task checklist. Ticking a task saves instantly and recalculates the milestone percentage and overall progress.
  "Mark milestone done" and "Mark as delayed" are one click.
- **Plan tune-up banner**: when the rules decide the plan may be unrealistic, it lists the reasons in plain language and offers **Adjust my plan**.
- **Review panel**: the plan-adjustment agent proposes changes. Each change shows the reason, the week move (Week 3 → Week 5) and a before/after diff of tasks and deliverables.
  The student ticks the changes they want and presses **Apply**. Nothing changes without that confirmation.

## 2. How an update "triggers" a plan adjustment

```
student ticks a task / saves a progress update / finishes a weekly check-in
        │
        ▼
 refresh_project_health()  +  build_overview()           (services/tracking.py, plain rules)
        │   signals: milestone past its planned week, pace gap >= 20 points,
        │            check-in asked for a review, blocker reported while behind
        ▼
 response contains  planAdjustment: { recommended, reasons[] }
        │
        ▼
 UI shows "Your plan may need a tune-up"  ──►  student presses "Adjust my plan"
        │
        ▼
 POST /plan-adjustments  → adjustment agent (sees live plan state, signals, updates, check-in)
        │                 → normalize_adjustment() validates the proposal
        ▼
 student reviews, ticks changes, presses Apply  →  POST /plan-adjustments/<id>/apply  (selected milestones only)
```

The **rules decide when** to recommend a review. The **agent only proposes**. The **student confirms**. The agent never runs silently and never writes to the plan.

## 3. Files

| File | Role |
|---|---|
| `backend/app/services/tracking.py` | Rules: milestone state, expected pace, overview + signals, agent prompt, proposal validation, safe update fields, mock agent |
| `backend/app/routes/tracking.py` | `GET /projects/<id>/progress-overview` and the loader `overview_for()` |
| `backend/app/routes/planning.py` | Upgraded `POST /plan-adjustments` and `.../apply` (now supports choosing milestones and moving weeks) |
| `backend/app/routes/progress.py`, `checkins.py` | Responses now include `planAdjustment` |
| `backend/app/services/health.py` | New rule: unfinished milestone planned for an earlier week ⇒ **Needs Attention** (documented in `PROJECT_HEALTH.md`) |
| `frontend/src/pages/Progress.jsx` | Roadmap UI |
| `frontend/src/App.jsx` | Route; the old `/adjust-plan` URL redirects to `/progress?adjust=1` (the old `PlanAdjustments.jsx` is no longer used) |
| `backend/tests/test_tracking.py` | 11 tests |

## 4. What was improved over the old plan-adjustment feature

| Before | Now |
|---|---|
| Agent saw only the raw blueprint and progress notes | Sees live milestone status, which tasks are done, why a review was triggered, recent updates and the last check-in |
| Could only rewrite tasks/deliverables | Can also **move a milestone to a later week** (its due date moves with it) |
| Output barely checked | Validated: only unfinished milestones, real milestone numbers, a reason required, no weeks in the past, no duplicates, size limits |
| Apply was all-or-nothing | Student picks which changes to apply; an applied suggestion cannot be applied twice |
| Student had to know to ask | Rules detect when a review is needed and explain why |
| Mock mode returned nothing | Deterministic mock proposal so the feature can be demoed without a Groq key |

## 5. Questions your mentor may ask

**How do progress updates trigger the agent pipeline?** Every progress write (task tick, manual update, check-in) recomputes health and the overview. If the rules find a signal, the response says a review is recommended and the UI offers to run the adjustment agent, one click.
Running it silently would spend AI tokens and surprise the student, so a human makes the final call.

**Why rules plus AI, not AI alone?** "Is the student behind?" is arithmetic (planned week vs today, % done vs % expected), so it is deterministic, explainable and free. The AI is used for the judgement call: *what* to change.

**What stops the AI breaking the plan?** `normalize_adjustment` filters its output, `adjustment_updates` limits writes to tasks, deliverables and week (never progress or status), completed milestones are skipped, and the student confirms every change.

**How is "expected pace" defined?** Milestones planned before the current week count fully; this week's count half. Current week = weeks since the blueprint was generated.

**Faculty?** Faculty can read the same overview (read-only). The health label they see on the dashboard now also reflects milestones that are behind the planned weeks.

**Accessibility choices?** Larger text and tap targets, every state has an icon and a word (not just colour), a progress-bar role with a label, visible keyboard focus, screen-reader text for added/removed items in the diff, and a layout that works at phone width.

**Limitations (be upfront):** the real Groq model's proposals are untested by automated tests (mock and scripted-fake models only);
moving one milestone does not automatically re-check dependencies on others; the roadmap lets students tick tasks but not add or edit tasks themselves.


## 6. Fixes (December 2026)

- **Stale health label**: the overview now recalculates health first, because weeks pass without any write.
- **Ticking tasks quickly**: saves for one milestone are queued in order and other milestones stay usable; a small "Saving…" shows per card. The server works out the percentage from the ticked tasks.
- **Delayed stayed hidden**: ticking a task no longer replaces "Delayed" with "In Progress".
- **Reopen**: untick a task on a finished milestone to reopen it.
- **Review panel kept coming back**: a review with no changes is stored as `no_changes`, and **Not now** calls `POST /plan-adjustments/<id>/dismiss`, so neither reappears on the next visit.
- **At Risk** health shows in red.
- `PATCH /milestones/<id>` now also returns the updated roadmap row and `planAdjustment`.
