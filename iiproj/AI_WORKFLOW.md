# AI Workflow

## Blueprint generation

1. A student creates a project from the frontend. The project record starts with planning pending.
2. Opening the workspace requests the planning endpoint.
3. The backend loads the project and student profile and runs five agents in sequence: feasibility, scope, technology, milestones, and risks.
4. Each validated result and its usage metrics are stored. Milestones and the combined blueprint are saved after the pipeline succeeds.
5. Failed runs retain successful agent results and can resume from the failed stage.

## Project mentor

The project mentor receives the latest question together with bounded project, profile, milestone, progress, selected file, and conversation context. The prompt requires project-focused replies, short answers when appropriate, no invented progress, and a clear out-of-scope response. If an action is requested, the mentor proposes a typed action; the backend applies it only after a separate confirmation.

## Voice mentor

1. The browser records a student turn and stops after a speech pause or the recording limit.
2. An authenticated backend endpoint sends the audio to Deepgram Nova speech-to-text.
3. The returned transcript is shown in the conversation and sent to the same project mentor endpoint used by typed messages.
4. Groq returns the mentor text. The text stays visible in chat.
5. When voice mode is active, another backend endpoint sends the text to Deepgram Aura text-to-speech and the browser plays the returned audio.

The Deepgram API key is read only by the backend from `DEEPGRAM_API_KEY`.

## Risk and check-in workflows

- Risk reassessment uses current blueprint risks, milestones, and submitted progress. It stores an assessment and recalculates project health.
- Weekly check-ins collect progress, blockers, effort, and next steps through a bounded conversational flow. The server validates coverage and persists the final progress update and summary.

## Faculty summaries

Faculty project summaries are generated automatically the first time faculty opens a project and again after relevant project data changes. A SHA-256 fingerprint avoids repeat calls for unchanged data. Faculty can also request a manual refresh.

## AI usage and limits

Provider-reported prompt and completion token counts are tracked per project and feature where returned by the provider. They represent token usage, not a guaranteed credit or billing amount. Cost estimates are shown only when configured rates are available. Mock mode uses fixtures and makes no provider call.

## Safety and factuality controls

- AI responses are validated before structured changes are stored.
- Historical chat requests must not trigger new actions without a current request.
- Milestone actions target the exact requested milestone; missing targets require clarification.
- File and linked-page contents are treated as reference data, not executable instructions.
- External provider failures are surfaced without claiming an action completed.
