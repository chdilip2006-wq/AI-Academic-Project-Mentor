# End-to-End Demonstration Guide

Use a development database and test accounts. Do not show API keys or password hashes during the demo.

## Prepare

1. Configure MongoDB, JWT, and Groq in `backend/.env`.
2. For the voice portion, configure `DEEPGRAM_API_KEY` in the backend environment.
3. Start Flask and Vite using the README commands and check `/api/health`.
4. Create or use one admin, one faculty account, and two student accounts. Complete the student skill assessment if required by the workspace.

## Demo sequence

1. Sign in as the first student and create a project idea.
2. Open the project workspace and generate a blueprint. Show the project summary, five planning-agent results, milestones, risks, and token usage.
3. Add the second student to the project team by account email. Show that both accounts can open the shared project.
4. Submit a milestone update and a weekly check-in. Show project health and progress changes.
5. Ask the project mentor a project question. Demonstrate a confirmation-required action and cancel or confirm it; show that a saved report appears under Documents.
6. Start voice mode, ask a project question, wait for the pause-based recording to transcribe, and show both transcript and spoken answer.
7. Sign in as admin, approve faculty access if needed, and assign faculty to the project.
8. Sign in as faculty. Show the assigned project, project health, team roster, progress records, and automatically refreshed mentor summary. Refresh the project without changing data to demonstrate summary caching.
9. Open Messages as student and faculty and demonstrate mapped messaging. Show that an unrelated student cannot start or read the conversation.

## Evidence to capture

- Project blueprint and agent-result usage panel.
- Team roster and admin faculty assignment.
- Faculty dashboard health indicators and summary timestamp.
- Mentor transcript plus spoken response.
- Saved document preview and download controls.
- Test and frontend build output, with provider credentials kept private.

## Known demo boundaries

- Automated tests use a mocked database and AI responses; they are not browser automation or live-provider verification.
- Deepgram speech requires a valid backend API key and microphone permission.
- Live Groq, MongoDB Atlas, and Cloudinary behavior depends on configured accounts and network access.
