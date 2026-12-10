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
