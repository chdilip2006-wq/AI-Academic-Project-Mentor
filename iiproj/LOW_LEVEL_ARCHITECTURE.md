# Low-Level Architecture

## Backend layout

- `backend/run.py` starts the Flask development server.
- `backend/app/__init__.py` creates the Flask app, loads configuration, initializes MongoDB, and registers routes.
- `backend/app/routes/` contains HTTP handlers for authentication, projects, planning, progress, check-ins, mentor, faculty, admin, documents, risks, tracking, and messaging.
- `backend/app/middleware/auth.py` validates JWTs and applies role checks.
- `backend/app/services/store.py` supplies the MongoDB document adapter and project access checks.
- `backend/app/agents/groq.py` calls Groq, validates agent JSON, records per-project AI usage, and runs planning agents.
- `backend/app/services/health.py` calculates project progress and health from milestones, dates, and reported risks.
- `backend/app/services/file_extraction.py` extracts supported file content for mentor context.

## Frontend layout

- `frontend/src/main.jsx` mounts the React application.
- `frontend/src/App.jsx` declares routes and role-protected pages.
- `frontend/src/layouts/AppLayout.jsx` renders the shared shell and role-based navigation.
- `frontend/src/services/api.js` adds the current JWT, sends requests, and handles JSON and binary responses.
- `frontend/src/pages/` contains student, faculty, admin, project, mentor, and document workflows.
- `frontend/src/components/ProjectTeam.jsx` manages project roster display and owner/admin membership changes.

## Project planning sequence

`POST /api/projects/<id>/plan` loads project and profile context, then `run_planning()` runs feasibility, scope, technology, milestones, and risks in sequence. Each validated result is saved to `agentResults`. The final blueprint and milestone records are saved to the project and milestones collections. If a later agent fails, successful prior results remain and the retry path resumes from the failed stage.

## Mentor sequence

The mentor route validates project access, loads the active chat session, project/profile/milestone/progress context, and attached file context. It asks Groq for a structured answer and optional action proposal. Actions are persisted as pending proposals and execute only after the user confirms. Voice transcription and speech use separate authenticated Deepgram endpoints; neither exposes the Deepgram key to the browser.

## Faculty summary refresh

Opening a faculty project computes a fingerprint from project details, milestones, progress updates, and risk records. A matching saved summary is reused. If the data changed, the API asks Groq for a new factual summary and stores it with the fingerprint. If AI is unavailable, a prior summary remains visible and is marked stale in the response.

## Error and reliability behavior

- Request validation rejects missing or malformed fields before database writes.
- AI provider calls use configured timeouts and return a user-readable service error on failure.
- Planner results are validated before persistence and partial runs can be retried.
- Mentor actions require a separate confirmation request.
- External integrations are mocked in the automated suite; local tests do not need live provider credentials.
