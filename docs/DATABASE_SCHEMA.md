# Database Schema

MongoDB database name defaults to `ai_academic_project_mentor`. MongoDB `_id` values are ObjectIds; relationship IDs stored in application fields are strings.

| Collection | Purpose | Key fields |
| --- | --- | --- |
| `users` | Accounts and roles | `uid`, `email`, `name`, `role`, `passwordHash` |
| `studentProfiles` | Academic and skill context | `uid`, department/program/year, skills and assessment |
| `projects` | Project root and team | `ownerId`, `memberIds`, title, idea, blueprint, health, progress |
| `facultyAssignments` | Faculty-to-project mapping | `facultyId`, `projectId`, `studentId`, `studentIds`, `assignedBy` |
| `milestones` | Planned work and progress | `projectId`, `ownerId`, `order`, title, status, progress, due date |
| `progressUpdates` | Student progress reports | `projectId`, `ownerId`, summary, completed tasks, challenges, week |
| `riskAssessments` | Reassessed project risks | `projectId`, `ownerId`, summary, risks, created time |
| `agentResults` | Individual planning agent outputs and run state | `projectId`, `runId`, agent, status, result, usage metrics |
| `aiUsage` | Per-call token and model records | `projectId`, agent, model, input/output/total tokens |
| `mentorSessions` | Saved mentor conversation sessions | `projectId`, `ownerId`, title, timestamps |
| `mentorChats` | Mentor messages and action proposals | `projectId`, `ownerId`, `sessionId`, role, content, action status |
| `messageConversations` | Direct mapped user conversations | `participantIds`, optional `projectId`, last message |
| `messages` | Individual direct messages | `conversationId`, `senderId`, `recipientId`, text |
| `generatedDocuments` | Saved generated and uploaded project files | `projectId`, `ownerId`, title/type and storage metadata |
| `blueprintHistory` | Archived project plans | `projectId`, blueprint, milestones, archived time |
| `weeklyCheckIns` | Structured weekly check-in workflow | `projectId`, `ownerId`, week, messages, coverage, summary |
| `facultyAccessRequests` | Admin-reviewed faculty access | `userId`, status, reviewer and timestamps |
| `platformSettings` | Platform-wide options | `key`, maintenance mode, display name |

## Relationship notes

- `projects.ownerId` identifies the team lead. `projects.memberIds` contains student UIDs and includes the owner for newly created projects.
- A faculty assignment is project-scoped. The assignment's student ID list is kept in sync when the team changes; project membership is the source of truth for the roster.
- Faculty project access is read-only and requires a matching `facultyAssignments` row. Admin access is global.
- `messageConversations.participantIds` contains the two direct-message participants. A project-linked conversation is only allowed while both accounts share the mapped project relationship.
- Passwords are stored only as bcrypt hashes. API responses must never expose `passwordHash`.

## Indexes

Startup creates a unique index on `users.email` and supporting indexes for project IDs, owners, faculty assignments, milestones, progress, mentor sessions, check-ins, and AI usage. See `backend/app/extensions.py` for the definitive list.
