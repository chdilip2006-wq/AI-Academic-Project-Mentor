# Testing and verification

## Automated checks

Backend tests use `mongomock` with `TESTING=True`, so they never connect to a configured Atlas URI. Planner tests run the complete five-agent pipeline with deterministic fixtures; the mock-mode test asserts that no Groq request is made. Focused mocks verify per-agent key/model/timeout/output-token configuration and usage accounting. The provider error test verifies that a 403 is not retried. Integration tests cover project-team membership, mapped student/faculty messaging permissions, faculty summary refresh and cache reuse, and Deepgram STT/TTS request handling through mocked provider responses. No automated test spends Groq or Deepgram credits or mutates external data.

```powershell
cd D:\iiproj\backend
.\.venv\Scripts\python.exe -m pytest -q
cd D:\iiproj\frontend
npm run build
```

Coverage includes student-only registration, faculty request approval/rejection, one-time first-admin bootstrap, blocked self-role changes, JWT expiry/roles, profile updates, sequential planning and persistence for all five agents, schema validation, partial-run resume without repeating successful agents, project AI usage summaries, mock mode, per-agent model configuration, a full project-to-weekly-check-in progress flow, mentor scope and confirmation behavior, progress and risks, faculty assignment boundaries and automatic summary cache refresh, team membership and messaging access, mocked Deepgram voice routes, admin functions, documents, local file storage, and invalid upload rejection. These are API/integration tests using Flask's test client, not browser-driven end-to-end tests.

## Manual integration checks

After configuring private environment variables and starting both services, follow the manual acceptance flow in [the project report](PROJECT_REPORT.md#123-recommended-manual-acceptance-flow). Calls to Groq, Deepgram, Atlas, and Cloudinary during manual integration are live external operations; use a development database and trigger each AI action only once as needed. Confirm `/api/health` before the workflow.

## Limits

The rate limiter is in-process memory. A multi-worker or multi-instance deployment should use a shared limiter store. The mock suite verifies API behavior but does not claim live provider credentials, Atlas network access, or Cloudinary account configuration.
