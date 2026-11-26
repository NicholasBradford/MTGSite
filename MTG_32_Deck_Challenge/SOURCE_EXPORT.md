# Source download — The 32 Deck Challenge

Exported November 24, 2026 from source commit `132c76e256b61920fd6d3ee05de8821736a6d0be`.

## Included

- Tracker interface and all 32 slot seed records.
- Editable deck details, lifecycle stages, notes, and change history.
- Archidekt links, decklist importing, and saved decklist snapshots.
- Game logging, results, opponents, summaries, editing, and restore support.
- API handlers, database schema and migrations, dependency lockfile, and validation scripts.

`README.md` describes the behavior and validation commands. The project requires Node.js 22.13 or later.

## Your saved data

This archive contains source code and initial seed data, not the live database. In the private tracker, use **Export tracker** to download your current decks, decklist snapshots, change history, and game records. Keep that JSON beside this source archive. The current app exports tracker backups but has no tracker-backup import screen.

## Moving to Render

This is the existing React/Vinext application using Cloudflare Workers and D1. It is not a completed Render port. The important application files are `app/page.tsx`, `app/decklist-editor.tsx`, `app/game-log.tsx`, `app/api/`, `lib/`, `db/schema.ts`, and `drizzle/`.

For integration into your Flask/SQLite MTGSite, adapt the interface and API handlers to that application and migrate the data from your tracker export. Existing hosting and database configuration is in `.openai/hosting.json` and `worker/index.ts`.

The current private access restriction is enforced by Sites hosting. External hosting needs its own authentication before serving the tracker or its APIs. Keep it private when moving it.

No live credentials, installed dependencies, generated build output, or local database files are included. Source files are unchanged; this note is added only to the download.
