# The 32 Deck Challenge

Private owner workspace for Nicholas Bradford's Commander challenge. Built with React/Vinext and Cloudflare D1 on Sites. Preserve owner-only access when deploying.

## Product behavior

- 32 permanent numbered slots cover each possible WUBRG color identity, plus colorless.
- Lifecycle: Assigned → Brewing → Designed → Building → Goldfishing → Playtest → Active. Open, Paused and Needs review are separate states.
- Only Active counts toward challenge completion. A stage never completes earlier milestones automatically.
- All deck fields, explicit milestone checks, review flags and notes are editable. Identity and slot number stay fixed.
- Card and compact list views, search, lifecycle/color-count filters, open/review shortcuts, lifecycle and color-group summaries, and a next-build shortlist.
- Each deck has a Decklist tab with an optional Archidekt link, on-demand public deck loading, TXT/CSV upload, paste import, preview-before-replace, card search and TXT export. Private Archidekt decks use file/paste exports without changing their sharing settings.
- Card snapshots preserve quantity, name and Commander/Main/Sideboard/Maybeboard sections. Commander-inclusive counts exclude sideboard and maybeboard. List imports never change the deck lifecycle or mark milestones.
- Archidekt snapshots record source URL/name and load time. Refresh is manual and only saves after preview approval and Save changes. Archidekt edits do not automatically update saved snapshots, and the tracker does not write back to Archidekt.
- Each changed save writes an audit event in the same database transaction. Revision checks prevent stale sessions from overwriting each other.
- Tracker JSON export includes the current 32 records and their change history. This version does not import tracker backups or manage card inventory.

## Data provenance

The original November 9 roster and permanent numbers are preserved. Existing server records take precedence over seed defaults. The five previously saved Active decks remain Active; the seven open slots remain open. The later Borg commander decision is Locutus; its lifecycle remains Needs review. Soraya's stage and the legacy Memnarch/colorless assignment remain flagged. Commander names and empty deck roles stay as recorded rather than being guessed. This app does not enforce card legality or the two-per-product rule automatically.

Data is held in D1, not browser local storage. Production access is controlled by the Sites owner-only policy. Browser clients supply no authentication token. Do not make the site public without the owner's approval.

## Validation

```sh
node scripts/check-roster.mjs
node scripts/check-api.mjs
node scripts/check-decklists.mjs
node scripts/check-import-responses.mjs
node scripts/check-games.mjs
node node_modules/typescript/bin/tsc --noEmit
```

The API check executes the actual route handlers against an in-memory SQLite database through a D1-compatible test binding. It checks exact multiline note persistence, audit records, invalid input, same-origin writes, and stale/simultaneous edits. It never contacts or modifies production. Browser checks additionally exercise saving, reloading, filters and history in the local Sites preview.

Build using the Sites build helper. The tracked hosting manifest owns Site identity and D1 binding configuration. Commit migration SQL and metadata unchanged; schema changes append new migrations. Seed data is inserted only for missing slots, so redeploys preserve existing edits and notes.

## Archidekt adapter

`lib/decklists.ts` accepts only HTTPS links on archidekt.com with numeric deck IDs and fetches the fixed /api/decks/<id>/ endpoint without cookies or credentials. Redirects are rejected, requests time out, and response size is bounded. This is an undocumented external API, so access or schema failures leave the saved snapshot intact and offer text/CSV import. Source: Archidekt's developer replies in https://archidekt.com/forum/thread/2832338 and https://archidekt.com/forum/thread/16962481.

Decklists are optional fields within the existing D1 deck JSON records. No schema migration or backfill is needed. Older clients that omit the new fields preserve saved links and cards. Imported lists and link changes join the same optimistic-revision update and audit transaction as other deck fields.

Import requests use a read-only GET on `/api/decklists?url=...`; the older POST route remains for backward compatibility. TXT/CSV preview parsing runs in the browser with the same validated parser used by the server. Authentication or hosting HTML responses are detected before JSON parsing and offer a top-level link to reopen the private tracker. No failed import replaces a saved list.

## Games and playtest history

Each deck's Games tab records real played games: date, win/loss/draw/unfinished, table size, optional seat, ending turn and duration, opponents and their commanders/decks, winning opponents, ending condition and playtest notes. Game records save independently of deck details. No games are seeded and no game action advances lifecycle or milestone checks.

The W-L-D summary and card record are derived from active game records. Win rate is wins divided by wins + losses + draws; unfinished and removed games are excluded. Game history supports editing and recoverable removal; Show removed games exposes Restore. Tracker JSON exports include active and removed games.

The games table is separate from deck JSON. Optimistic revisions protect edits and removals, stable client-created IDs make create retries idempotent, and changes are audited atomically. Each record keeps the deck/commander name used when it was created. New schema is appended in migration 0001; migration 0000 remains unchanged.
