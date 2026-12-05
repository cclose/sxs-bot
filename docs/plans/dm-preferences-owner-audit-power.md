# DM Preferences, Owner Tools, Audit Log, and Power Balancing

## Summary

Add a DM interface for player profiles and team views, plus private bot-owner text commands for status and audit access. Keep player profiles scoped to Discord servers and store the selected DM server separately. Introduce SQLite migrations that preserve existing data.

## Command tree

```text
Server commands                          Direct messages
──────────────────────────────────       ──────────────────────────────────
/profile set|show|roles|delete            /guide
/team create|add|remove|leave|list        /preferences show
/queue join|leave|list                    /preferences server
/tournament list                          /profiles list
/roulette preview|confirm                 /profile set|show|roles
/settings …                               /team list
/guide
                                         Owner-only text commands:
                                         !owner status
                                         !owner servers
                                         !owner stats
                                         !owner audit [limit]
                                         !owner audit archive
```

`/preferences server` presents shared Discord servers to select from; `/preferences show` reports the current selection. `/profiles list` summarizes the caller's profiles across shared servers. The owner archive command prompts for a cutoff date and confirms the operation before archiving.

Owner text commands are DM-only and checked against the **application owner account** from Discord on every invocation. They are not registered as slash commands, so they won't appear in other users' command pickers. Unrecognized or unauthorized owner commands receive no sensitive output.

## Implementation changes

- Add a user preferences table keyed by Discord user ID, with an optional selected Discord server ID. Preserve the existing player profile per Discord server.
- Resolve DM commands through a shared context service. Verify current membership in the selected server before reading or changing server-scoped data. If the bot or player no longer belongs to it, prompt for another server. If membership cannot be verified, fail closed and report that verification failed.
- Reuse the existing profile and team services for DM `/profile set|show|roles` and `/team list`; DM profile operations apply to the caller. Add a DM-capable guide and server selector. Keep queue and team mutations in server channels for this update.
- Add an owner authorization service using Discord application ownership. The current client does not expose `bot.is_owner`, so implement the equivalent check for the application's single owner without granting access to other team members.
- Add an audit table containing timestamp, event type, actor ID when available, Discord server ID when relevant, and a small event-specific reference. Record successful new-profile creation, profile updates, server joins, command syncs, team creation/deletion, and settings updates. Do not store profile contents or command arguments. Profile/team/settings events are written transactionally with their changes.
- Retain audit events indefinitely until the owner uses `!owner audit archive`. Export events older than the chosen cutoff to a dated file, verify the file was written, then remove only those exported rows in a transaction. Report the archive path and count privately.
- Add versioned, ordered SQLite migrations. Detect and baseline the current schema, apply new migrations transactionally, preserve existing rows, and stop startup on migration failure. Document backing up the database before upgrading.
- Extend balanced roulette through a replaceable balancing strategy. Parse power as a decimal with optional `k`, `M`, `B`, `T`, `Q`, or `Qi` suffix, representing 10³ through 10¹⁸ respectively; accept suffixes case-insensitively and store a canonical representation. Preserve legacy values; treat unparseable or missing values as unknown until updated.
- In balanced mode, first minimize differences in total known team power; use role coverage and class variety to break ties. Place players with unknown power after known-power players, spreading them by roles and classes into remaining slots. Warn in the preview that power balance is incomplete. Random mode remains available.
- Bump the project version and add startup version logging as required by the project instructions. Update the spec, command tree, migration and DM setup documentation.

## Tests and acceptance

- Migrate a copy of the current database without losing profiles, teams, queues, settings, or previews; verify repeat startup and migration rollback.
- Verify DM server selection, persistence, membership checks, cross-server profile isolation, profile edits, role selection, and team listing.
- Verify only the application owner can execute owner commands, including in shared or group contexts; ensure audit output is accessible only through the owner's DM.
- Verify audit events for the requested actions, failed operations producing no success event, cutoff handling, archive verification, and safe failure without deleting events.
- Test power suffixes and decimals, legacy invalid values, power-first distribution, unknown-power warnings and placement, and roulette preview/confirmation behavior.
- Verify Discord registration for server and DM contexts and manually test the DM flow and owner commands with a live bot.

## Assumptions

- The bot owner is the individual application owner shown in the Discord Developer Portal.
- “New user” means a player's first profile created in a Discord server.
- Settings managers can change their server's definitions as before; bot-owner commands are a separate, higher-level interface.
