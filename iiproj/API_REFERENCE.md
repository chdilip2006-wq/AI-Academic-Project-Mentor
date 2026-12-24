# API Reference

Base URL in local development: `http://localhost:5000/api`. Protected routes require `Authorization: Bearer <JWT>`. The route decorators are the definitive source for role requirements and response schemas.

## Authentication and profile

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/auth/register` | Create a student account |
| POST | `/auth/login` | Sign in and receive a JWT |
| GET | `/auth/me` | Read the current account |
| GET/PUT | `/profile` | Read or update student profile |

## Projects and planning

| Method | Path | Purpose |
| --- | --- | --- |
| GET/POST | `/projects` | List accessible projects or create one |
| GET/PATCH | `/projects/<project_id>` | Read project or update owner-managed details |
| GET/POST/DELETE | `/projects/<project_id>/members[.../<uid>]` | Read roster, add student, or remove student |
| POST | `/projects/<project_id>/plan` | Generate/replace blueprint |
| POST | `/projects/<project_id>/plan/retry` | Resume a partial planning run |
| GET | `/projects/<project_id>/milestones` | Read project milestones |
| PATCH | `/projects/<project_id>/milestones/<milestone_id>` | Update milestone progress |
| GET/POST | `/projects/<project_id>/progress` | Read or submit progress updates |
| GET | `/projects/<project_id>/risks` | Read risks and prior assessments |
| POST | `/projects/<project_id>/risks/assess` | Request a risk reassessment |
| GET | `/projects/<project_id>/ai-usage` | Read project-scoped AI usage |

## Mentor and documents

| Method | Path | Purpose |
| --- | --- | --- |
| GET/POST | `/projects/<project_id>/chat/sessions` | List or create mentor sessions |
| GET/POST | `/projects/<project_id>/chat` | Read or send a mentor message |
| POST | `/projects/<project_id>/chat/<message_id>/confirm` | Confirm a proposed action |
| POST | `/projects/<project_id>/chat/<message_id>/cancel` | Cancel a proposed action |
| POST | `/projects/<project_id>/voice/transcribe` | Transcribe uploaded audio with Deepgram |
| POST | `/projects/<project_id>/voice/speak` | Return generated MP3 speech from Deepgram |
| GET | `/projects/<project_id>/documents` | List project documents |
| POST | `/projects/<project_id>/documents` | Generate and save a project document |
| POST | `/projects/<project_id>/files` | Upload a supporting file |
| DELETE | `/projects/<project_id>/documents/<document_id>` | Delete an owned student upload/document |
| GET | `/projects/<project_id>/documents/<document_id>/download` | Download an accessible document |
| GET | `/projects/<project_id>/documents/<document_id>/preview` | Read a document preview |
| GET | `/projects/<project_id>/documents/<document_id>/export` | Export a document to a supported format |

## Faculty, admin, and messages

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/faculty/dashboard` | Assigned project overview |
| GET | `/faculty/projects/<project_id>` | Team, milestones, progress, and automatic summary |
| POST | `/faculty/projects/<project_id>/summary` | Force a summary refresh |
| GET | `/admin/overview`, `/admin/users`, `/admin/assignments` | Admin workspace data |
| POST/DELETE | `/admin/assignments[.../<assignment_id>]` | Assign or unassign faculty from a project |
| GET | `/messages/contacts` | List role-mapped contacts |
| GET/POST | `/messages` | List conversations or start one |
| GET/POST | `/messages/<conversation_id>` | Read or reply to a mapped conversation |

## Health

`GET /health` reports API and database availability. A degraded response means MongoDB connectivity is unavailable; it does not verify third-party AI credentials.
