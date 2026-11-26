# MTG Website Redesign: Requirements and Copilot Planning Brief

**Historical discovery brief · scope updated November 24, 2026.** Use the [current feature design](https://chatgpt.com/library?file_id=libfile_5826951157248191bdced65f8dd8253b&account_id=personal) and [original-site audit](https://chatgpt.com/library?file_id=libfile_82625e2d8bb4819194471a7d9154ced3&account_id=personal) for approved behavior and delivery order. The original MTGSite and its populated database are the implementation baseline.
**Audience:** Nicholas and GitHub Copilot  
**Purpose:** Define the product, behaviors, constraints, and things to avoid before design or implementation. This is a starting specification, not a verified inventory of every existing feature.

## 1. Instructions to Copilot

Read this entire document before proposing a plan. Inspect the actual repository, applicable AGENTS.md files, configuration, routes, templates, services, schema migrations, and tests. Produce a feature inventory with file references, then compare it to this brief. Report existing capabilities that are absent here, conflicting requirements, and unverified assumptions. Do not silently remove functionality, reset data, add production seed data, or implement changes during the planning pass.

Produce: (1) current-state inventory and gaps; (2) user journeys and information architecture; (3) recommended design system and screen descriptions; (4) domain model and migration approach if applicable; (5) prioritized, dependency-ordered milestones; (6) acceptance criteria and test strategy; (7) resource and integration risks; and (8) decisions requiring Nicholas. Identify current behavior with source references; label proposed changes separately. Propose the smallest reviewable first implementation slice.

**Important:** This document describes a website. A separate November 2026 desktop-app plan deliberately excludes pricing, accounts, hosted operation, trades, and several collection tools. Those exclusions apply to that separate desktop proposal, not automatically to this website. Confirm the relationship between the projects before implementation.

## 2. Evidence and certainty

- **Current direction.** Extend the original site, retain its collection and integrate DeckSystem and the 32 Deck Challenge website. Prioritize gaps found in real workflows.
- **Attached source:** A repository URL and one `db_manager.py` snapshot. The snapshot defines tables for card identities, printings, individual inventory, locations, price history, wishlist, users, sets, trades, deck lists, planeswalkers, and price overrides. Table presence establishes data structures, not working pages or complete behavior. Its version and relationship to the current branch are unverified.
- **Prior website planning brief:** A ground-up website proposal covered inventory, collection goals, deck building, shared staples, and longer-term buying/events workflows. Treat proposed features there as desired candidates, not proof of implemented functionality or automatic first-release commitments.
- **Earlier project context:** Flask, SQLite, Jinja, Render, `/var/data`, limited memory, TCGCSV/Scryfall, and existing design conventions have been used. Verify the current repository and deployment before relying on them.
- **Decisions below:** Items marked **Confirm** are not settled requirements. **Proposed** means a sensible design direction pending review. Historical deck statuses, prices, physical counts, and marker assignments are not current production data.

## 3. Product vision and success

A practical MTG collection and Commander workspace that answers: What do I own? Where is it? What is a deck or goal missing? Which copies can be used together? What needs scanning, sorting, marking, or returning?

Success means quicker card retrieval and deck assembly, fewer duplicate purchases, trustworthy ownership and location data, easier collection intake, and a clear overview of goals. Frequent tasks should be fast on desktop and usable beside boxes and binders on mobile. The application should help rather than require logging every game or every possible attribute.

## 4. Scope and product decisions to resolve

1. **Site scope.** Improve the existing app, routes and screens where the acceptance checks show a gap.
2. **Relationship to portable desktop project — Confirm:** replacement, companion, or separate experiment? Decide whether website and desktop share data; never assume synchronization exists.
3. **Data policy.** Upgrade the populated database in place and preserve copy IDs, quantities, locations, deck links, trades and history. Normal setup on a genuinely empty database accommodates a separate owner-selected fresh start.
4. **Audience and hosting — Confirm:** private owner, public read-only collection/trade views, public challenge tracker, or a mix; online host, local install, or both. Define who can view sensitive details.
5. **First release — Confirm:** prioritize a narrow end-to-end workflow before later features. Recommended first slice: secure access, inventory and locations, safe import, search/card detail, and backup; then deck matching and checklist export. Validate against the owner's priorities.
6. **Appearance — Confirm:** maintain the established dark, compact, card-first identity or choose a new visual direction; obtain references and specific preferences before finalizing mockups.
7. **Price/market and trades — Confirm:** retain, redesign, defer, or remove. Do not infer exclusions from the desktop brief.

## 5. Primary workflows and requirements

Priority labels: **Core candidate** = strong first-release candidate; **Later candidate** = valuable but not approved first-release scope; **Existing to audit** = capability reported or indicated by schema, requiring code verification. No label authorizes deletion.

### 5.1 Home and navigation — Core candidate

- Action-focused home for current tasks: intake/unplaced cards, unfinished imports, active builds, deck needs, and returns when these systems exist. Provide quick access to inventory, add/import, locations, decks, collection goals, and settings.
- Show useful collection and challenge summaries without making market value the focal point. Explicitly label stale data and incomplete scans. Avoid empty panels for disabled/unavailable capabilities.
- Navigation must remain consistent on desktop and mobile, preserve filter state where useful, and make the common next action obvious.

### 5.2 Collection, card detail, and locations — Core candidate

- Browse owned cards in image grid and compact table views. Search names and relevant card text; filter by set, collector number, colors/color identity, type, rarity, finish, condition, location, deck use, and availability as supported by real data. Explain active filters and provide clear/reset controls.
- Card detail links card identity, individual printings, physical quantities, finish, condition, locations, deck relationships, and dated price where enabled. Distinguish owned copies from catalog results and never present an unowned printing as owned.
- Support manual additions, adjustments, partial quantity moves, and bulk operations. Preview affected records; record changes and report errors. A move cannot change total owned quantity. Deletion/removal requires explicit action and confirmation with context.
- Model practical storage: boxes, binders, intake, shared pool, and decks; support useful sublocations where desired. Whether sections are mandatory is a decision, but whole-container intake must be possible. Locations can be marked not yet fully scanned so absence of a record does not falsely imply nonownership.
- Group visually identical copies for efficient browsing while retaining distinctions needed for printing, finish, condition, location, and allocation. No barcode should be required on every physical card.

### 5.3 Intake and imports — Core candidate

- Support the physical process: sort → box → scan a box → import; new acquisitions can enter Intake until processed. Manual entry and ManaBox CSV imports are expected. Audit existing bulk add, set/collector matching, and other import formats; do not claim formats are supported until verified.
- Distinguish a collection import from a decklist import. Provide source/operation, destination, field mapping, preview, ambiguity and error resolution, confirmation, and batch results. Accept quantities and preserve known printing, finish, and condition; missing information is explicit.
- Support at least adding inventory; location reconciliation is proposed and requires explicit semantics. Detect likely duplicate imports and require an intentional decision. A failed or canceled batch must not silently leave partial changes or duplicate on retry. Report unresolved rows and allow correction.
- Handle API timeouts, rate limits, missing card/printing data, unknown sets, and special finishes gracefully. Large imports must not exhaust memory or run indefinitely inside an ordinary web request.

### 5.4 Decks and decklists — Core candidate

- Create, view, rename, edit, archive, and manage decklists; support zero, one, or multiple commanders as applicable, including partner-style configurations. Validate against reliable card data when available and explain uncertainty. Allow decks outside the 32-deck challenge.
- Import/edit lists with quantities, distinguish commander, main list and optional side/maybeboard, and export a useful checklist. Decklists represent desired cards, not automatic ownership or physical movements.
- Show required quantity, owned quantity, accessible locations, and missing quantity. Match at card-identity level unless a printing/finish is explicitly required. Do not call an owned card in another deck unowned; explain where it is.
- Produce a printable PDF checklist with quantities, location(s), and missing/acquire indicators. Keep long names and multi-page output legible. Scope of checklist options and export formats is to be confirmed.
- Record optional role, theme, notes, constraints, and lifecycle. Deck changes must not silently alter inventory, physical locations, or allocations. Deck history/versioning is a later candidate unless explicitly prioritized.

### 5.5 Shared pool and physical marking · required DeckSystem integration

- One physical card may be referenced by many planned decks. A shared reference is not ownership of extra copies and does not imply the card has physically moved. Separate planned membership, actual pool storage, marked sleeves, and physical checkout.
- Prefer Pool cards when suggesting owned copies, then other owned copies, subject to location and real availability. Explain why a copy is unavailable. Support decks that stay self-contained.
- For simultaneous assembly, a physical copy can satisfy only one deck at a time. Compute conflicts across chosen decks; offer available extra copies or a deliberate user-selected change. Never silently substitute a different card or assume a proxy.
- Proposed marking convention from prior planning: independent positions 1–32 right edge and 33–64 left, bottom to top on an upright card; each deck has one unique position and a color (red, white, blue, or yellow); avoid adjacent identical colors where practical. Reserve future positions and never automatically reassign an existing physical mark. Confirm orientation and deck assignments before implementation; do not invent assignments.
- Show marking instructions/overlays and optional physical verification tasks. Changing a digital list must not claim a sleeve has been marked. Support pick and return checklists based on actual checkout when assembly tracking is added.

### 5.6 Challenge integration and collection goals

- 32 color-identity challenge, including colorless: show slots with assigned/unassigned state, deck name, commander(s), color identity, role, milestones, lifecycle, notes, and history. Challenge status must not imply a deck is physically built.
- Previous lifecycle descriptions conflict on whether Goldfishing or Building comes first. Make ordering configurable or obtain a decision. Allow goldfishing without requiring physical construction. Preserve the intended limit of no more than two commanders per set/supplemental only after clarifying how partners, reprints, and sets are counted.
- Planeswalker binder: distinguish missing, owned elsewhere, and physically in binder; offer Locate Copy and respect commitments. Existing binder location ID is historical, not a portable constant. Audit existing tracker behavior before replacing it.
- Playset/set mastery: configurable four-of targets by card and optionally set, color, rarity, printing, or finish. Clearly distinguish goal completion from spare inventory. Multiple goals can overlap when their rules allow; simultaneous physical commitments cannot double-count a copy. Confirm which goals have priority.

### 5.7 Wishlist, trades, pricing, and market — Existing to audit; future scope to confirm

- Audit exact and non-specific wishlist behavior, priorities, public trade views, trade lifecycle, and inbound/outbound items. Keep desired quantity, incoming inventory, and physically owned cards separate. Do not expose private data or enable public mutation without explicit authorization.
- Audit current Scryfall and TCGCSV workflows, price-history schema, snapshot freshness, special/etched/rainbow finish mapping, product overrides, and fallback behavior. Preserve valid existing behavior unless an approved change replaces it. Prices must show source, finish/product mapping, observation date, and missing/stale status; a missing price is not $0.
- TCGCSV daily snapshot and previous-day fallback, Scryfall fallback, existing multi-snapshot gating, and progress updates have been reported historically; confirm details against the current code before promising parity. Do not assume the sample database schema fully reflects production.
- Purchases are manual. Historical thresholds or completed watches must never be reactivated or hard-coded.

### 5.8 Administration, settings, history, and recovery — Core candidate

- Role-based permissions appropriate to the confirmed audience; protect all writes and admin operations server-side. Audit existing login, settings, data-integrity and price-quality tools, unassigned inventory, and administration features.
- Show import, update, and important inventory operation results with useful error messages. Keep histories sufficient to investigate or safely correct changes. If undo is implemented, detect later dependent changes rather than blindly overwriting them.
- Provide a tested consistent backup and restore process covering irreplaceable user data, including inventory, locations, decklists, settings, and other chosen modules. Confirm backup scope and recovery ownership. SQLite backup must account for concurrent use/WAL; do not rely on copying only a live DB file.
- Destructive actions require explicit confirmation and an appropriate recovery plan. Never run resets, migrations, imports, or restores against production as a side effect of design or planning.

### 5.9 Future purchasing, sealed products, and events — Later candidates

- Optionally track orders through arrival and scanning; distinguish incoming from owned/on-hand. Reconcile received quantities and link collection acquisitions.
- Optionally track sealed products, reservations, and event consumption; reserved stock remains owned until opened but is not freely available. Opening reports must distinguish estimated value from cash proceeds and avoid importing cards retained by other participants.
- These features are planning candidates, not silently included in the first release.

## 6. Design system and usability

- **Proposed direction:** dark, compact, card-first, information-rich without clutter; cards and their images are meaningful visual anchors. Confirm before implementation.
- Establish reusable tokens for typography, spacing, colors, surfaces, borders, focus states, status labels, buttons, filters, tables, forms, modals, loading/empty/error states, and responsive behavior.
- Provide a clear visual hierarchy, readable contrast, keyboard navigation, visible focus, labels for controls and status, and text equivalents for color-dependent meaning. Do not communicate ownership, availability, or sleeve marks through color alone.
- Desktop supports dense browsing and bulk work; mobile supports search, retrieval, scanning/import review, and short touch-friendly actions. Avoid horizontal page overflow; test representative long card names and small screens.
- Images use lazy loading, sensible sizing, and placeholders. Card data and critical actions remain usable if images fail. Do not make the design dependent on large animations or visual effects.
- Review representative pages as actual workflows: home, inventory grid/table, card detail, import preview, location, deck detail, and settings. Agree on layout before redesigning every screen.

## 7. Data integrity and technical constraints

- Keep card identity, printing, finish, owned copy/quantity, location, deck requirement, allocation, and goal separate even if implementation names differ. Preserve set and collector-number distinctions and special finishes.
- Quantity totals must stay correct across imports, moves, deck editing, and exports. Planned use and incoming cards must never create physical inventory. One copy cannot satisfy simultaneous physical allocations.
- Preserve existing information, identifiers, relationships and historical records through versioned, repeatable migrations. Design a mapping, backup, dry run, reconciliation counts, failure handling, rollback, and test fixtures before migration. No automatic wipe.
- Treat source catalog metadata as replaceable and ownership/physical state as user data. Catalog refreshes must not overwrite inventory attributes or break links.
- Verify deployment details. A historically constrained Render instance had approximately 512 MB RAM and four Gunicorn workers; treat this as an operational constraint to verify, and design for bounded memory rather than multiplying large in-memory catalogs by worker count. Use indexes, pagination, batched/streamed processing, and query profiling when justified.
- Long-running imports, price fetches, and image work need observable progress, bounded resource use, safe retry, and a durable or recoverable execution strategy appropriate to actual hosting. Avoid assuming in-process threads or memory are shared across workers.
- Keep secrets out of source control, validate CSV uploads and input, enforce authorization on the server, protect against CSRF on state-changing browser requests, and use parameterized database access. Provide useful error states without leaking sensitive information.
- Do not assume network availability, provider contracts, API freshness, or exact pricing mappings. Define expected behavior for missing integrations. Confirm APIs and their current usage requirements during implementation.
- Do not bind the site to hard-coded location IDs, physical paths, drive letters, dates, collection sizes, or historical deck statuses. Configuration must work in actual deployment environments.

## 8. Explicit avoidables

- Losing existing functionality or user data through an unreviewed redesign, migration, schema reset, or cleanup.
- Treating the attached snapshot, prior chat, or this document as a complete inventory of the current repository.
- Rebuilding everything at once, adding complexity without a user-facing need, or shipping a beautiful dashboard while essential tasks are unfinished.
- Confusing planned deck inclusion, physical ownership, storage location, simultaneous allocation, and verified sleeve marking.
- Treating absent scan records as proof a card is not owned, or incoming orders as on-hand stock.
- Silently merging different printings/finishes, duplicating imports, inventing prices, or hiding partial failures.
- Long, blocking requests or loading huge CSV/catalog datasets into every worker without measurement.
- Mandatory excessive bookkeeping, reliance on color alone, mobile-hostile dense controls, or inaccessible unlabeled actions.
- Importing the separate desktop plan's exclusions into the website without a decision; promising every future idea in version one.
- Hard-coding historical budgets, deck assignments, marker positions, binder IDs, live-site assumptions, or provider-specific internals.
- Automatic purchases, public data exposure, or destructive production operations without explicit authorization.

## 9. Acceptance scenarios for planning

1. Four copies of one printing are imported to Box A. Moving two to Box B leaves four owned, with two in each location.
2. A failed or canceled import does not silently duplicate or partially commit records; unresolved rows are visible. A repeated file is flagged before committing.
3. A decklist import and subsequent edit change neither owned totals nor physical locations. A card owned in another deck is shown as owned elsewhere.
4. One pooled physical copy can be listed in several planned decks but creates a conflict if two selected decks need it simultaneously and no second copy exists.
5. A missing price is displayed as unavailable, with available prices labeled by source, finish, and date. Finish mappings do not silently use the wrong product.
6. A planeswalker owned in a box appears as owned elsewhere, not physically present in the binder. A location marked unscanned does not prove absence.
7. A PDF checklist matches displayed quantities, locations, and missing cards; long names and page breaks remain readable.
8. A backup can be restored and reconciled with inventory, locations, and decklists; a simulated failed migration leaves a recoverable original.
9. Access restrictions hold for direct requests as well as navigation; public views show only approved data.
10. The primary collection and import workflows remain responsive with a documented, realistic synthetic data set and the confirmed deployment memory limits. Report measurements, not invented guarantees.

## 10. Review and implementation sequence

1. Start with the original MTGSite, the populated collection and the two required integrations. Use the current feature design for release priorities.
2. Copilot audits actual repository and running configuration, maps existing behaviors, and flags gaps against this document.
3. Review a navigation map and representative screen designs. Agree on what must be preserved, changed, deferred, and removed.
4. Approve architecture and a safe data/migration plan where needed. Establish baseline tests and backup/recovery before risky changes.
5. Build and review vertical slices, each usable and tested, instead of converting all templates before verifying workflows.
6. Validate responsive layouts, imports, collection counts, auth, relevant integrations, memory behavior, and backup/restore. Deploy only after a separate readiness review.

## 11. Questions for Nicholas

1. **Resolved.** Extend the original Flask site and retain its populated database. Empty installations use normal setup.
2. Is this website replacing your proposed portable desktop app, complementing it, or a separate project? Do you want them to share/synchronize data?
3. Who should see the site: only you, the public read-only, or a mixture? Which areas must stay private?
4. Which three workflows must work in the first release? Suggested starting point: inventory/locations, scanning and import, and deck lists with printable pull checklists.
5. Should market prices, wishlists, trades, and the planeswalker binder remain part of the redesigned site? Which are essential immediately versus later?
6. Do you want to keep the dark, compact card-first look, or explore a different aesthetic? Are there sites or screenshots to use as references?
7. **Resolved.** Integrate both existing projects. Inspect `C:\Users\Nicholas\Desktop\DeckSystem` and `C:\Users\Nicholas\Documents\MTG_32_Deck_Challenge` before choosing a data exchange mechanism.
