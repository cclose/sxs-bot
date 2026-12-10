# SxS Tournament Bot project guidelines

SxS helps Discord communities find players and organize Sword x Staff tournament teams. Keep it easy to run as one Python process with discord.py and SQLite on persistent storage. Add dependencies or infrastructure only when they solve a concrete project need.

Read [the product spec](docs/spec.md) for workflows, [the architecture notes](docs/architecture.md) for design intent, and the relevant [implementation plan](docs/plans/) before changing a feature. The MVP spec includes early command sketches. Check the current command tree and use the plan for the release in scope to distinguish current behavior from planned work.

## Architecture

- Keep Discord handlers thin. Use discord.py command groups, decorators, and views for registration and presentation. Handlers resolve the actor and context, parse input, call services, and format responses. Keep tournament rules, matchmaking, and SQL out of callbacks and autocomplete. Keep `main.py` focused on wiring and lifecycle.
- Use domain models such as `Player`, `Team`, and `Tournament` to express data and rules local to an object. Services coordinate authorization decisions, cross-object rules, and transactions. Pass plain IDs and domain values into services so they can run without Discord. Put persistence and row mapping behind repository methods. Move existing SQL or business logic out of handlers when changing those paths.
- Reuse a service when server commands and DMs perform the same action. Inject dependencies where that lets tests exercise a real boundary or lets developers replace an algorithm. Prefer small modules and descriptive names to a custom framework or speculative abstractions.
- Raise `DomainError` for expected failures and show the caller a useful message. Log unexpected failures with diagnostic context and show a generic error. Keep tokens, raw interaction payloads, and private user content out of logs.

## Data and authorization

- Scope profiles, tournaments, settings, teams, and queues to the Discord server. A player's game guild and game server are profile fields. Use Discord IDs for identity and never use display names to resolve access.
- For DM work, store the selected Discord server as a user preference keyed by Discord user ID. Keep the existing per-server player rows. Resolve and verify shared membership before accessing server data from a DM. Check again when a delayed interaction applies a change, and fail closed if access cannot be verified. DM profile commands act on the caller, except bot admins may use `/profile set` for another verified member of the selected server. Keep queue and team mutations in server channels.
- Keep server bot-admin checks centralized. Server administrators, members with effective Manage Channel permission in the current channel, members with the configured Discord role, and the verified single application owner qualify. In DMs, do not grant access based on Manage Channel permission. Team captains retain permission to manage their own teams. Application-owner tools must check the single Discord application owner on every invocation and run only as text commands in a one-to-one DM with the bot. Keep owner tools and audit output out of server commands, group DMs, and public command discovery.
- Keep audit events sparse. Record successful changes using a timestamp, event type, applicable actor/server IDs, and a minimal reference. Write database change events in the same transaction as the change. Keep audit history until the owner archives it, and verify the archive before deleting exactly the exported rows.

## Tournament integrity and persistence

- Enforce one team per player per tournament and check team capacity inside the write transaction. Adding a player to a team and removing them from that tournament's queue must succeed or roll back together. Use database constraints for invariants SQLite can enforce.
- Confirm the exact roulette preview the organizer reviewed. Invalidate stale previews when roster inputs change, including queue membership or team size. Form complete teams and leave unmatched players queued. Preserve random mode when changing balanced mode.
- Keep the planned power balancing strategy replaceable in code. Use the shared power validator and exact decimal arithmetic. Prioritize even known team power, then role coverage and class variety. Fill remaining slots by role and class and flag unknown power in the preview.
- Preserve existing SQLite data during upgrades. The current startup schema bootstrap predates versioned migrations. Introduce ordered, transactional migrations when implementing the migration plan and use them for subsequent schema changes. Test upgrades against a copy or representative old database. A failed upgrade should stop startup and leave the database recoverable. Keep backups and runtime data out of source control.

## Development and release

- Before making changes, create a feature branch if the current branch is `main`. Add exactly one new JSON manifest under `changes/` for each feature PR. Use `type` set to `patch`, `minor`, or `major` with a `date` and release-note lists such as `added`, `changed`, `fixed`, and `upgrade`. Use `{"type": "skip"}` when no release is needed. Generate and verify release files against the current `origin/main` before a squash merge.

- Run `python -m unittest discover -s tests -v` from the project root. Add focused regression coverage for changed rules, permissions, migrations, and transaction failures where existing tests do not cover them. Use temporary databases and mock Discord at the boundary. Keep test fixtures separate from real players and pools.
- For command changes, verify the published command names, options, choices, and contexts. Keep global registration for multi-server use and guild registration for testing. Retire duplicate guild commands only after verifying their global replacements. Document live Discord checks when local tests cannot verify client behavior.
- Generate the version, changelog, and release notes from the PR manifest and current base. Include upgrade, migration, and command-sync instructions when relevant. Preserve `tournament_bot/CHANGELOG.md` as a link to the root file and keep `release_notes.md` identical to the latest release entry.
- Update the guide, README, or spec when workflows or operations change. Document any migration or deployment steps. Keep Discord credentials in environment configuration and out of Git.
