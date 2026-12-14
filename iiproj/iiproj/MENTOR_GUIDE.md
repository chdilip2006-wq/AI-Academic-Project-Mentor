# AI mentor chat (Milestone 3, mentor interaction)

## 1. What it does

`/projects/:id/mentor` is a chat with an AI mentor that knows where the student is in the plan.

- **Context bar**: current week, progress against the planned pace, the milestone to focus on (behind / this week / coming up), and a link to the Progress roadmap when a plan review is suggested.
- **Starter questions** built from the student's real plan, e.g. *I'm behind on "Backend API". What should I do first?*
- **Answers** with simple formatting (paragraphs, bullet lists, bold) and **Possible next steps**; each step has an **Ask how** button.
- **Errors say what went wrong** (rate limit, request too large, wrong model, no key) and offer **Retry**. The typed question is kept.
- **Clear** removes the conversation (project data is not touched).

## 2. Why the old version failed ("The AI mentor is temporarily unavailable")

The old route sent the *whole* project document to Groq on every question: the full blueprint (feasibility, scope, technology with reasoning, all milestones, risks), every milestone again, every progress update, the profile and 12 raw chat messages. Together with `max_completion_tokens` this was often above the Groq plan's tokens-per-minute limit, so Groq returned HTTP 413/429. The error handler turned every such error into one generic sentence.

Fixes:

| Before | Now |
|---|---|
| Whole project document in the prompt | Compact context from `services/mentor.py` (about 3k tokens at most) |
| 4096 output tokens reserved | 1500 for the mentor |
| Any Groq error showed "temporarily unavailable" | The real reason: 413 too large, 429 rate limit with wait time, 404 model name, 401/403 key, timeout |
| No retry | One retry for 429/5xx/timeouts, honouring `Retry-After` |
| Strict JSON mode only | If Groq reports `json_validate_failed`, retries without JSON mode and parses leniently (code fences, text around the JSON) |
| gpt-oss could use all tokens on reasoning and return nothing | Detected (`finish_reason: length`) and retried once with more room |
| Question saved even if the answer failed | Question and answer are saved together only after a valid answer |

## 3. Files

| File | Role |
|---|---|
| `backend/app/services/mentor.py` | Prompt, compact context, focus milestone, starter questions, reply validation, mock reply |
| `backend/app/routes/mentor.py` | `GET/POST/DELETE /projects/<id>/chat` |
| `backend/app/agents/groq.py` | `generate_json`: clearer errors, retries, lenient parsing, `max_output_tokens` |
| `frontend/src/pages/Mentor.jsx`, `frontend/src/styles/mentor.css` | Chat UI |
| `backend/tests/test_mentor.py` | 14 tests (mentor rules, Groq error handling, HTTP, progress fixes) |

## 4. If you still see an error

The message now names the cause. Also check the backend terminal: each failure logs `Groq request failed (attempt N, HTTP xxx): ...` with Groq's own message.

- **HTTP 404 model**: check `GROQ_MODEL` in `backend/.env` (for example `openai/gpt-oss-20b`).
- **HTTP 401/403**: create a new key in GroqCloud, update `GROQ_API_KEY`, restart Flask.
- **HTTP 429**: free-tier limit; wait the seconds shown and retry.
- To demo without Groq, set `AI_MOCK_MODE=true`: the mock mentor still uses the real plan.
