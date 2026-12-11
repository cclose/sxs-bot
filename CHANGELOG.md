# Changelog

Entries before 0.3.2 were reconstructed from committed versions before release tags were added. Their dates are commit dates, not verified release dates.

## [0.3.4] - 2026-12-11

### Added

- Allow bot admins to join or leave the queue for another server member and create a team with another member as captain.

### Upgrade

- Sync global commands after deployment and verify the player options on queue join, queue leave, and team create in a server channel.

## [0.3.3] - 2026-12-10

### Added

- Allow bot admins to publish a selected `/changelog` entry to a server channel using the optional `publish` field. Changelog responses remain private by default.

### Upgrade

- Sync global commands after deployment to make the new `publish` option available. Verify private responses and admin-only publishing in a server channel.

## [0.3.2] - 2026-12-10

### Added

- Allow bot admins to create or update another server member's profile with the optional `/profile set player` field, including from DMs after verifying both memberships.
- Show the running version and uptime in `!owner status`.
- Add `/changelog` with an optional searchable version selector in servers and DMs.

### Changed

- Make `task deploy` stop the existing Compose container, rebuild and start the bot, then show recent logs after a short wait.
- Use a shared, context-aware bot-admin check. In DMs, server Administrators, the configured bot-admin role, and the application owner qualify; Manage Channel alone does not.
- Record the acting admin and target when an admin updates another player's profile.

### Upgrade

- Back up the database and audit archives before deployment. Deployment stops the bot during the build and does not pull changes automatically.
- Sync global commands after deploying so `/profile set` exposes the new `player` option and `/changelog` is available. Verify both commands in a server channel and DM.

## [0.3.1] - 2026-12-10

- Add optional class icons when creating classes and show icons or missing-icon indicators in class settings.
- Replace player mentions in queue lists, team lists, and roulette previews with names or IDs.
- Add Task commands for database backups, Podman deployment, restart, logs, status, and tests.
- Fix the class label in owner settings.

## [0.3.0] - 2026-12-10

- Add fixed Healer, Fighter, Tank, and Mage class roles, along with settings for class-role assignments.
- Migrate recognized existing class definitions and use class roles when forming balanced roulette teams.
- Accept a server custom emoji or its name when setting class icons.
- Back up the database before upgrading. The migration invalidates existing roulette previews; create new previews afterward and sync global commands.

## [0.2.8] - 2026-12-10

- Add an owner command list and a server-scoped owner settings view.
- Grant the verified application owner bot-admin access in servers.
- Show class icons in queue and profile displays and tailor `/guide` to server or DM use.

## [0.2.4] - 2026-12-10

- Add container and Compose deployment configuration with persistent data storage.

## [0.2.3] - 2026-12-05

- Add server-scoped profiles, tournaments, queues, teams, and roulette.
- Add DM preferences and profile access, private owner operations, audit history, and database migrations.
- Add command registration tools, balanced roulette, and deployment documentation.
