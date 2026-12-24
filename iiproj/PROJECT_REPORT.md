# Project Report: AI Academic Project Mentor

## Executive summary

AI Academic Project Mentor is a React and Flask application that helps students convert project ideas into structured plans, track progress, ask a project-grounded AI mentor for help, and produce saved documentation. Faculty monitor projects assigned by administrators, while administrators manage account roles, project-team relationships, and faculty assignments.

## Implemented capabilities

- Student registration, profile and skill assessment, authentication, and role-aware access.
- AI blueprint pipeline for feasibility, scope, technology, milestones, and risks.
- Milestone progress, weekly check-ins, project health indicators, and risk reassessment.
- Project mentor with saved chat sessions, project file context, proposed actions, and explicit confirmation before writes.
- Deepgram speech-to-text and text-to-speech endpoints with text transcripts preserved in mentor chat; Groq remains the answer model.
- Project teams with an owner/team lead and multiple student members; faculty assignment applies to the project team.
- Direct messaging contacts derived from project, faculty, and admin relationships.
- Faculty dashboard with assigned-project health and a summary cached by relevant project data fingerprint and refreshed when that data changes.
- Saved project documents with preview and download workflows.
- Project-scoped AI token usage records where provider usage is returned.

## Architecture and data

The browser is a React/Vite client. Flask exposes authenticated REST endpoints. MongoDB stores identity, project, team, planning, progress, chat, message, document, and usage records. Groq handles text generation. Deepgram handles audio transcription and speech generation. File storage uses Cloudinary when configured or local development storage otherwise.

The project team is represented by `projects.ownerId` and `projects.memberIds`. Faculty-to-project relationships are stored in `facultyAssignments`. Access checks use those relationships instead of trusting client-supplied role or project data.

## Verification status

The repository includes backend API/integration tests built around an isolated MongoDB-compatible fixture and mocked AI responses. Coverage includes registration, role checks, planning persistence and retries, project teams and messaging boundaries, mentor and document workflows, faculty assignment, and voice provider request handling via mocks. These tests do not establish browser-based end-to-end behavior or live Groq, Deepgram, Atlas, or Cloudinary availability. Run the backend test suite and frontend production build before a release demonstration.

## Constraints and next work

- Configure provider credentials in the backend environment; credentials are not committed.
- Use shared external storage and a shared rate limiter for multi-instance production deployment.
- Add browser automation for critical cross-role workflows if release-level UI evidence is required.
- Confirm faculty summary refresh cost and latency with the target Groq account/model under representative project sizes.

## Demo plan

Follow [DEMO_GUIDE.md](DEMO_GUIDE.md) to demonstrate project creation through planning, team membership, student updates, mentor actions, saved documents, voice interaction, faculty monitoring, and mapped messaging.
