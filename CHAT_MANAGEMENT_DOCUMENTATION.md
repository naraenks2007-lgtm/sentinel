# Project Sentinel — Chat Management Documentation

## Backend Conversation Endpoints (`backend/app/api/copilot.py`)

All endpoints enforce both `workspace_id == workspace.id` and `user_id == user.id`:
- `POST /api/copilot/chat` — Send message, recall Hindsight + PostgreSQL history, ground response in live telemetry, and retain durable notes.
- `POST /api/copilot/conversations` — Explicitly create a new conversation thread.
- `GET /api/copilot/conversations` — List user's conversations in the active workspace.
- `GET /api/copilot/conversations/{conversation_id}` — Fetch conversation metadata and ordered messages (`404` if missing or owned by another user).
- `PATCH /api/copilot/conversations/{conversation_id}` — Rename a conversation.
- `DELETE /api/copilot/conversations/{conversation_id}` — Permanently delete the conversation and cascade-delete its `ChatMessage` rows in PostgreSQL, recording an `audit_logs` entry (`copilot.conversation_deleted`).

## Frontend Copilot UX (`frontend/src/pages/CopilotPage.tsx`)

- **New Chat**: Creates a persisted conversation via `POST /api/copilot/conversations`.
- **Delete Chat**: Trash icon per conversation opens a confirmation modal (`Cancel` / `Confirm Delete`), refreshes the sidebar, clears the active chat pane if deleted, and displays an empty state when no conversations remain.
- **Error & Retry**: Displays request error banners with a **Retry** button for failed messages.
- **Responsive Layout**: Mobile-friendly message bubble widths (`max-w-[90%]` / `sm:max-w-[80%]`) and responsive grid stacking inside `AppLayout.tsx` mobile drawer navigation.
