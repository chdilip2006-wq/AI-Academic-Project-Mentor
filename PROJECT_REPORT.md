# AI Academic Project Mentor

## Application Design and Implementation Report

| Document detail | Description |
| --- | --- |
| Report date | 27 December 2026 |
| Report scope | Current application design, implemented workflows, and verification evidence |
| Application type | Role-based academic project planning and mentoring web application |
| Source repository | [AI Academic Project Mentor on GitHub](https://github.com/chdilip2006-wq/AI-Academic-Project-Mentor) |
| Review status | Draft for project review; suitable for PDF formatting after approval |

---

## Abstract

AI Academic Project Mentor is a web application that supports students through the lifecycle of an academic software or research project. It captures a student’s academic profile and skills, turns a project idea into an AI-assisted blueprint, tracks milestones and weekly progress, and provides a project-grounded mentor for questions and requested project actions. Student teams can collaborate around one project, administrators can assign faculty to projects, and faculty can monitor project health, team membership, milestones, risks, and progress. The application also supports saved project documents, direct messaging constrained by account and project relationships, and voice interaction using Deepgram for speech recognition and speech generation while Groq remains responsible for the mentor’s written answer.

This report describes the application’s purpose, roles, architecture, workflows, data model, AI design, security controls, testing evidence, operational requirements, and known limitations. It distinguishes implemented and tested behavior from functionality that still depends on live provider credentials or browser-level verification.

## 1. Executive Summary

The application combines a React and Vite frontend, a Flask REST API, MongoDB persistence, and external AI services. Students can create projects, generate a five-agent blueprint, update progress, complete weekly check-ins, discuss project work with the AI mentor, and create professional project documents. The mentor accepts attached project files and can respond through both text and speech.

Project ownership and team membership are represented directly on the project record. Administrators assign faculty at the project level, so an assigned faculty member can review the entire student team and its shared project progress. The faculty workspace includes project-health indicators and an AI summary that is generated when a faculty member opens a project and refreshed when relevant source data changes. Summary results are cached while the source data remains unchanged.

The backend suite currently reports **21 passing tests**. The frontend production build completes successfully. Automated tests use an isolated MongoDB-compatible fixture and mocked AI-provider responses; they do not establish live-provider behavior or browser-driven end-to-end coverage.

## 2. Project Context and Problem Statement

Academic projects commonly require students to move between planning, implementation, progress reporting, documentation, and faculty review. When those activities are handled in separate tools, project requirements and status can become fragmented. Students may also need help translating a broad idea into an achievable plan, while faculty need a reliable way to review project progress and identify work that needs attention.

The application addresses this workflow by connecting project planning and execution records to one project workspace. It stores the project idea, generated blueprint, milestones, student progress, risks, mentor conversations, documents, team membership, and faculty assignment in a shared application data model. The AI features use that project context to provide tailored assistance, while normal role and relationship checks remain enforced by the backend.

## 3. Objectives and Scope

### 3.1 Objectives

The application is designed to:

1. Collect student profile, academic, and skill information for project planning.
2. Convert a student’s project description into a structured and reviewable blueprint.
3. Track project milestones, weekly updates, risks, and overall health over time.
4. Provide a mentor that uses the active project’s records and attached reference files.
5. Require a separate user confirmation before the mentor applies a proposed project change.
6. Support student teams and project-level faculty supervision.
7. Provide saved project documents with preview and export/download workflows.
8. Provide direct messaging to users connected through the application’s project and role mappings.

### 3.2 In-scope capabilities

- Account registration and sign-in with role-aware authorization.
- Student profiles and a multiple-choice skill assessment.
- Project creation, blueprint generation, and resumable planning runs.
- Student project teams with an owner/team lead.
- Faculty project assignment and read-oriented project monitoring.
- Milestone updates, check-ins, risk reassessment, and project-health calculation.
- Project mentor text chat, saved chat sessions, file context, action proposals, and confirmation.
- Voice input and output through Deepgram with Groq-generated mentor content.
- AI document generation and saved project files.
- Per-project AI usage records when the provider supplies token usage.

### 3.3 Boundaries

The application is an academic project planning and mentoring workspace. It does not independently verify that a student’s reported work is complete, guarantee the correctness of AI recommendations, or replace faculty judgment. AI-generated plans, summaries, and documents should be reviewed by their users.

## 4. Users and Access Model

| Role | Main responsibilities and access |
| --- | --- |
| Student | Maintains a profile, creates and joins project teams, generates plans, updates project progress, uses the mentor, and creates project documents. A student may access projects they own or belong to. |
| Faculty | Views projects assigned by an administrator, including student rosters, milestones, risks, progress, project health, and generated summaries. Faculty access is project-scoped. |
| Administrator | Reviews faculty-access requests, manages account roles and settings, assigns faculty to projects, and can access platform and project administration screens. |

### 4.1 Project team mapping

Each project has an `ownerId` identifying the team lead and a `memberIds` list containing student account IDs. New projects include the owner in the member list. The application currently limits a team to 20 students. The owner or an administrator may add or remove student members; the owner cannot be removed through the current membership endpoint.

Faculty assignments are stored separately in `facultyAssignments` and point to a project. The project team roster is the source of truth for team membership. Adding or removing a student updates the assignment’s denormalized student ID list as well. A faculty member assigned to a project can therefore see all current students on that project.

### 4.2 Messaging mapping

Messaging contacts are derived from existing relationships rather than a public user directory:

- Students can message their project teammates, faculty assigned to their projects, and administrators.
- Faculty can message students on projects assigned to them and administrators.
- Administrators can message any account.

Messages are direct, one-to-one conversations. A project-linked conversation is authorized against the current project relationship when it is read or continued. Group chat is not currently implemented.

## 5. Functional Capabilities

### 5.1 Student profile and skills

Registration creates student accounts and stores a password hash rather than a plaintext password. Students provide required academic details and named skills with self-reported levels. A separate multiple-choice assessment records additional domain-level skill signals. Profile and assessment context can be used to tailor feasibility and technology recommendations; the assessment is treated as an imperfect signal, not a certification.

### 5.2 Project planning and blueprint generation

The planning pipeline contains five agents:

1. **Feasibility** — evaluates the idea, expected complexity, resources, time, difficulty, challenges, and assumptions.
2. **Scope** — proposes objectives, functional and non-functional requirements, core features, boundaries, and expected outcomes.
3. **Technology** — recommends technologies and explains their fit with the project requirements and student experience.
4. **Milestones** — creates a week-based execution plan with tasks, deliverables, dependencies, completion criteria, and estimated hours.
5. **Risks** — identifies project risks and proposes mitigations.

Agent output is validated before it is used. Individual agent results are persisted as they complete. When a later agent fails, successful upstream outputs remain available and the retry flow resumes from the failed stage and its dependents rather than restarting all completed work.

### 5.3 Progress and project health

Students can update milestone status and completion percentage, submit progress reports, and complete structured weekly check-ins. A check-in collects reported work, blockers, effort/confidence, and next steps. Finishing a check-in stores a progress update and recalculates project health.

Project health is calculated by backend rules using milestone completion, due dates, reported challenges, and recorded risks. The project screen and faculty dashboard show progress and health indicators derived from these records.

### 5.4 Project mentor

The mentor receives the latest message together with bounded project, profile, milestone, progress, file, and conversation context. It is instructed to stay focused on the active project, answer concisely, avoid inventing project facts, and decline unrelated questions with a brief project-focused redirect.

The mentor can propose typed actions such as updating project details, updating a milestone, recording progress, creating a project, or generating/saving a document. A proposed write is presented to the user and is not applied until the user confirms it through the UI or supported chat confirmation flow. A historical action proposal is not sufficient to trigger a new operation.

### 5.5 File-assisted mentoring and documents

Students can upload project supporting files and attach saved files to mentor messages. The application extracts text from supported document and source formats and supplies extracted content as reference context. Common raster images can be sent to a vision-capable Groq model. Unsupported binary files may be stored as attachments without readable mentor context. Executable and script file extensions are rejected by upload validation.

The document workflow supports AI-generated project documents, saved-document listing, previews, and exports/downloads. Generated document content is professionalized before storage. Students should verify project facts and academic requirements before submitting generated content.

### 5.6 Voice interaction

The frontend records a spoken turn and detects a pause to determine when the student has finished. Audio is sent to an authenticated Flask endpoint and transcribed by Deepgram Nova. The transcript is submitted to the same project mentor workflow as typed text and is displayed in the conversation. Groq produces the answer text. When voice mode is active, a second backend endpoint asks Deepgram Aura to generate speech, and the browser plays that audio.

The Deepgram API key is read by the backend from `DEEPGRAM_API_KEY`; it is not sent to the browser. Voice functionality depends on a configured key, microphone permission, browser media recording support, and network access.

### 5.7 Faculty monitoring and summaries

Faculty dashboard measures include assigned projects, assigned students, in-progress, completed, delayed, and at-risk counts. A faculty project page provides team details, milestone status, progress reports, health, and a concise AI-generated summary.

The summary is generated on the first faculty project view and refreshed on a later view when a fingerprint of relevant project details, milestones, progress, or risk records has changed. Unchanged source data reuses the saved summary. A manual refresh is available. If the AI service is unavailable, the previous summary is retained and shown as stale when one exists.

## 6. Application Architecture

```mermaid
flowchart LR
  Student[Student browser] --> UI[React and Vite frontend]
  Faculty[Faculty browser] --> UI
  Admin[Administrator browser] --> UI
  UI -->|HTTPS/JSON + JWT| API[Flask REST API]
  UI -->|Recorded audio and playback| API
  API --> DB[(MongoDB Atlas)]
  API --> Groq[Groq AI models]
  API --> Deepgram[Deepgram STT and TTS]
  API --> Files[Cloudinary or local development storage]
```

### 6.1 Frontend

The frontend is a React single-page application built with Vite and React Router. It provides role-protected routes, a shared application layout, project and faculty pages, mentor chat, document workflows, and messaging. `frontend/src/services/api.js` centralizes authenticated HTTP requests and response parsing.

### 6.2 Backend

The backend is a Flask REST API. Route modules handle authentication, profile, project, planning, progress, mentor, documents, faculty, admin, risk, check-in, tracking, and messaging workflows. JWT middleware loads the account from MongoDB and enforces role access. Project-level authorization is checked in backend services and routes.

### 6.3 Persistence and storage

MongoDB stores user and project records, team membership, faculty assignments, AI results, milestones, progress updates, check-ins, conversations, documents, and usage data. File content uses Cloudinary when configured; local development storage is available when Cloudinary credentials are absent. Local file storage is not durable storage for a multi-instance production deployment.

### 6.4 External AI services

- **Groq** provides blueprint-agent, mentor, risk, document, check-in, and faculty-summary generation.
- **Deepgram** provides mentor voice transcription and speech generation.
- Neither provider key belongs in frontend environment variables. Keys are configured in the backend environment.

## 7. Key End-to-End Workflows

### 7.1 From project idea to blueprint

1. A signed-in student submits a title, idea, and optional domain.
2. The API validates the request and stores a project with the student as owner and initial team member.
3. The project workspace requests blueprint generation.
4. The backend loads the project and student profile, then runs the five planning agents sequentially.
5. Validated agent outputs and usage metrics are saved; the final blueprint and milestones are persisted.
6. The frontend presents the blueprint, milestones, risks, and project AI usage.

### 7.2 From progress update to faculty review

1. A student updates milestones or completes a weekly check-in.
2. The backend stores the progress update and recalculates project health.
3. Faculty accesses the project through an administrator-created project assignment.
4. The faculty page presents the team, milestones, progress reports, risks, and project-health status.
5. The AI summary is refreshed if its underlying project data changed since the last summary.

### 7.3 Mentor request and confirmed action

1. A student sends a typed or transcribed question, optionally with project files.
2. The mentor receives current project context and returns a concise answer and, when asked, a structured action proposal.
3. A project-changing proposal is saved as pending and shown with confirmation controls.
4. Only a separate confirmation request applies the validated action; cancellation leaves project data unchanged.

### 7.4 Voice request

1. The browser records the student’s turn and detects a pause or the recording limit.
2. The backend forwards audio to Deepgram for transcription.
3. The transcript appears in chat and is processed by the project mentor through Groq.
4. The text answer appears in chat and Deepgram creates an audio reply for playback.

## 8. Technology Stack

| Layer | Technologies | Responsibility |
| --- | --- | --- |
| Frontend | React, Vite, React Router, Lucide icons | User interface, navigation, and client interaction |
| Backend API | Python, Flask | Validation, authorization, workflow orchestration, and provider access |
| Database | MongoDB Atlas, PyMongo | Persistent application records and indexes |
| Authentication | bcrypt, signed JWT bearer tokens | Password hashing and authenticated API access |
| Text AI | Groq API and configured models | Planning agents, mentor answers, risks, summaries, and documents |
| Voice AI | Deepgram Nova STT and Aura TTS | Speech transcription and spoken mentor response |
| File storage | Cloudinary or local development storage | Uploaded and generated file content |
| Testing | pytest, mongomock, Flask test client | Isolated backend API and workflow verification |

## 9. Data Model Summary

| Collection | Main purpose |
| --- | --- |
| `users` | Identity, email, account role, password hash, and account timestamps |
| `studentProfiles` | Academic details, skills, experience, and assessment results |
| `projects` | Project details, owner, member IDs, blueprint, health, and summary cache |
| `facultyAssignments` | Faculty-to-project mapping and denormalized student ID list |
| `agentResults` | Individual planning-agent outputs, run state, and metrics |
| `milestones` | Week-based project tasks, progress, status, and criteria |
| `progressUpdates` | Student-submitted project progress and reported challenges |
| `riskAssessments` | Stored project risk reviews |
| `weeklyCheckIns` | Check-in transcript, collected data, coverage, and completion summary |
| `mentorSessions`, `mentorChats` | Saved mentor sessions, messages, and pending/completed actions |
| `messageConversations`, `messages` | Direct messages and mapped participant relationships |
| `generatedDocuments` | Generated documents and supporting-file metadata/storage references |
| `aiUsage` | Per-project provider request, model, and token-usage records |
| `blueprintHistory` | Archived previous blueprint and milestone versions |

MongoDB document `_id` values are ObjectIds. Application relationships use string account and project identifiers in fields such as `ownerId`, `memberIds`, `projectId`, and `facultyId`. The unique account email index and supporting project relationship indexes are initialized by the backend.

## 10. AI Design, Factuality, and Usage

### 10.1 Structured output and validation

Planning agents return structured JSON. The backend parses and validates required fields and value types before persisting agent output. Technology recommendations and milestone data have normalization and validation paths. Invalid or failed provider results do not get treated as successfully completed agent outputs.

### 10.2 Grounding and prompt controls

Planning prompts are given the project and profile context relevant to each agent. Shared agent rules instruct models to treat submitted project/profile text as data, avoid inventing facts, label assumptions, and keep recommendations proportionate to the student’s experience. The mentor receives bounded current project records and is instructed not to invent progress or revive historical action requests.

### 10.3 Token accounting

When a provider returns token usage, the backend records input, output, and total tokens by project and feature. Those token figures represent provider-reported usage. They do not by themselves establish account credits or an exact invoice amount. Cost estimates are only displayed when applicable cost rates are configured. Earlier provider calls without stored usage cannot be reconstructed.

### 10.4 Mock mode

`AI_MOCK_MODE=true` uses deterministic fixtures for supported AI workflows and makes no Groq provider call. It is useful for local development and automated tests, but mock results are not evidence of live model quality.

## 11. Security and Privacy Controls

- Passwords are hashed with bcrypt; password hashes must not be returned by API endpoints.
- Protected requests use bearer JWTs, and the backend loads the current role from the database.
- Role checks and project relationship checks are enforced server-side.
- Faculty access is limited to projects assigned to that faculty member; faculty project operations are read-oriented.
- Mentor actions are proposals and require separate user confirmation before writes occur.
- Deepgram and Groq API keys are held by the backend environment and are not embedded in the frontend.
- File uploads are size-limited and executable/script extensions are rejected. File extraction and storage behavior depends on supported formats and configured storage.
- Uploaded file and linked-page contents are treated as reference data, not trusted control instructions for the AI.
- `.env` files and provider secrets are excluded from Git commits.

This is an implementation summary, not a formal security audit. Production deployment still requires environment-specific review of network access, storage permissions, rate limits, backups, and monitoring.

## 12. Testing and Verification

### 12.1 Automated results

At the time of this report, the following checks completed successfully:

- **Backend:** `21 passed` using pytest.
- **Frontend:** Vite production build completed successfully.

The backend tests use an isolated `mongomock` database and mocked AI-provider responses. Coverage includes authentication and roles, the five-agent planning pipeline and retry behavior, project teams, mapped messaging permissions, weekly check-in persistence, mentor scope and action confirmation, faculty summary caching, document storage, and mocked Deepgram transcription/speech endpoints.

### 12.2 Verification limits

- The test suite uses Flask’s test client; it is not browser-driven UI automation.
- Groq, Deepgram, MongoDB Atlas, and Cloudinary are mocked or isolated in automated tests. The successful test run does not certify live credentials, billing, network availability, or provider behavior.
- Browser microphone permissions and actual audio quality require a manual browser check with a configured Deepgram key.
- Faculty summary latency and provider cost should be measured against representative project sizes and the target model/account.

### 12.3 Recommended manual acceptance flow

Use a development database and test accounts to create a student project, generate its plan, add a teammate, submit progress, complete a check-in, request and confirm a mentor action, generate and open a document, assign faculty, inspect faculty health and summary, and exercise mapped messaging from student and faculty accounts. Then test voice with the browser microphone and a valid Deepgram backend key. See [DEMO_GUIDE.md](DEMO_GUIDE.md) for the sequence.

## 13. Configuration and Deployment Considerations

The repository describes a Vercel frontend and Render backend deployment path. Local setup uses the backend `.env` file and the frontend Vite development server. Important backend settings include:

- `MONGODB_URI`, `MONGODB_DATABASE`, and `JWT_SECRET_KEY`.
- `GROQ_API_KEY` and model settings for text AI.
- `DEEPGRAM_API_KEY`, `DEEPGRAM_STT_MODEL`, and `DEEPGRAM_TTS_MODEL` for voice.
- Optional Cloudinary credentials for durable external file storage.
- Per-project request/token caps and provider timeout/output configuration.

Environment secrets must be configured in the deployment environment and must not be committed. Production should use a durable shared file store when multiple backend instances are used. The current rate limiter is in-process memory; multi-instance deployments need a shared rate-limit store for consistent enforcement.

## 14. Limitations and Future Work

1. **Browser end-to-end automation:** Add Playwright or equivalent coverage for student, faculty, and administrator journeys, including voice and document interactions.
2. **Provider-backed acceptance:** Add a controlled staging smoke test for Groq and Deepgram with usage limits and no production student data.
3. **Messaging scale:** Add pagination, unread counts, delivery/read states, and durable notification behavior if usage grows. Current message conversations are direct, not group chats.
4. **Team administration:** Add ownership transfer and potentially invitations/acceptance if team lifecycle requires more than owner-managed membership by account email.
5. **Operational visibility:** Add centralized structured logs and shared rate limiting for multi-worker production deployments.
6. **AI quality evaluation:** Maintain representative project fixtures and review rubric-based outputs for feasibility, scope, technology, milestones, risks, check-ins, summaries, and documents.
7. **Cost and latency evaluation:** Measure actual provider usage and summary-generation latency under the intended model configuration.
8. **Academic review:** Establish review expectations for citations, references, and institution-specific document requirements; generated documents must not invent sources.

## 15. Conclusion

AI Academic Project Mentor brings project planning, execution tracking, AI-assisted guidance, team/faculty relationships, documents, and voice interaction into one application. Its key design principle is that AI supports the project workflow while the backend remains responsible for access control, validation, persistence, and confirmation of consequential actions.

The current repository has a broad implemented feature set, a passing mocked backend workflow suite, a successful frontend production build, and supporting architecture and demo documentation. A review of the report and manual acceptance of the configured staging application are the appropriate next steps before producing a final PDF or presenting the application as live-provider verified.

## Appendix A. Key Implementation Files

| Area | Primary source locations |
| --- | --- |
| Flask app and settings | `backend/app/__init__.py`, `backend/app/config.py`, `backend/run.py` |
| MongoDB adapter and indexes | `backend/app/extensions.py`, `backend/app/services/store.py` |
| Authentication and roles | `backend/app/middleware/auth.py`, `backend/app/routes/auth.py`, `backend/app/routes/admin.py` |
| Projects and teams | `backend/app/routes/projects.py`, `backend/app/services/store.py` |
| Five-agent planner and token tracking | `backend/app/agents/groq.py`, `backend/app/routes/planning.py` |
| Progress, health, and check-ins | `backend/app/routes/progress.py`, `backend/app/services/health.py`, `backend/app/routes/checkins.py` |
| Mentor, actions, and voice endpoints | `backend/app/routes/mentor.py`, `frontend/src/pages/Mentor.jsx` |
| Faculty dashboard and summary | `backend/app/routes/faculty.py`, `frontend/src/pages/Faculty.jsx`, `frontend/src/pages/FacultyProject.jsx` |
| Messaging | `backend/app/routes/messages.py`, `frontend/src/pages/Messages.jsx` |
| Documents and file handling | `backend/app/routes/documents.py`, `backend/app/services/file_extraction.py`, `backend/app/services/storage.py` |
| Frontend routes and API client | `frontend/src/App.jsx`, `frontend/src/services/api.js` |
| Automated backend suite | `backend/tests/test_api.py` |

## Appendix B. Related Project Documents

- [High-Level Architecture](HIGH_LEVEL_ARCHITECTURE.md)
- [Low-Level Architecture](LOW_LEVEL_ARCHITECTURE.md)
- [Database Schema](DATABASE_SCHEMA.md)
- [API Reference](API_REFERENCE.md)
- [AI Workflow](AI_WORKFLOW.md)
- [Testing Guide](TESTING.md)
- [Demonstration Guide](DEMO_GUIDE.md)
- [Project Health Rules](PROJECT_HEALTH.md)
