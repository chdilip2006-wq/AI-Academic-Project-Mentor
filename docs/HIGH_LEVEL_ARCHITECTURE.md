# High-Level Architecture

## System overview

AI Academic Project Mentor is a role-based academic project workspace. Students plan and track projects, faculty monitor projects assigned by an administrator, and administrators manage accounts and relationships.

```mermaid
flowchart LR
  Browser[React + Vite browser app] -->|JWT REST requests| API[Flask API]
  API --> DB[(MongoDB Atlas)]
  API --> Groq[Groq language models]
  Browser -->|Recorded audio and playback requests| API
  API --> Deepgram[Deepgram STT and TTS]
  API --> Storage[Cloudinary or local development storage]
```

## Main responsibilities

- **Frontend:** React pages, role-aware navigation, project workspace, mentor chat, voice controls, documents, faculty dashboard, and admin screens.
- **Backend:** Flask routes validate requests, enforce JWT roles and project relationships, call AI providers, and persist domain records.
- **MongoDB:** Stores users, student profiles, projects, team membership, faculty assignments, milestone/progress records, conversations, generated documents, and AI usage.
- **Groq:** Produces project plans, mentor replies, risk reviews, check-in responses, faculty summaries, and documents.
- **Deepgram:** Transcribes mentor voice input and synthesizes spoken replies. Groq still writes the answer; its text is also shown in chat.
- **File storage:** Cloudinary is used when configured. Local development storage is used otherwise.

## Access relationships

- A project has one owner/team lead and a list of student member IDs.
- An administrator assigns faculty to a project. That assignment covers the project team.
- Students can access projects they own or belong to. Faculty can read assigned projects. Administrators can manage all projects.
- Messaging contacts are derived from team membership, project-level faculty assignments, and the admin role.

## Request lifecycle

1. The browser sends a request to the Flask API with its bearer token.
2. Authentication middleware loads the current account and checks its role.
3. Route-level relationship checks authorize access to the requested project.
4. The route reads or writes MongoDB and may call an AI provider.
5. The API returns validated JSON or an audio response; the frontend renders it.

## Runtime configuration

Secrets belong in backend environment variables, not Vite variables or Git. See `.env.example` and the README for setup. The mock AI mode is for deterministic development and tests; it does not call Groq.
