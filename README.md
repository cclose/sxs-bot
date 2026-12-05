# Sword x Staff Tournament Bot

A Discord bot for organizing Sword x Staff tournament teams. Players can maintain profiles, join a looking-for-team queue, and form teams; organizers can create tournaments and generate random teams.

The bot uses Python, discord.py, and SQLite.

- [MVP specification](docs/spec.md)
- [Architecture](docs/architecture.md)

The configured GitHub remote is the intended repository address; the remote repository has not yet been created.

## Run locally

Requires Python 3.10 or newer. Create a Discord application and bot in the [Discord Developer Portal](https://discord.com/developers/applications), install it into your server with bot and application command access, and allow it to send messages in the channel you use.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
export DISCORD_TOKEN='your-bot-token'
export DATABASE_PATH='./sxs-bot.sqlite3'           # Optional
python -m tournament_bot.main --sync  # Initial global registration; exits after sync
python -m tournament_bot.main
```

Keep the token secret. Global registration is explicit; Discord may take time to make commands available. The SQLite file must live on persistent storage and should be backed up. To run the service tests: `python -m unittest discover -s tests -v`.

Profile fields are optional and may be updated individually. A player without a profile can still join a queue or team. Disbanding a team removes its roster; players can join the queue themselves. Players added to teams are mentioned in the command channel rather than sent a direct message.

## Definitions and profiles

Use `/guide` for a private quick guide to the bot's commands.

Databases from before the definitions feature require a reset; current databases are preserved. Each Discord server gets default classes and roles, plus 4v4 and Nexus pools with four-person teams. Guilds and game servers start empty.

Administrators and members with **Manage Channel** permission in the current channel can use `/settings list`, `/settings add`, `/settings rename`, and `/settings remove` with a definition kind. Settings still apply to the entire Discord server. Manage Roles alone does not grant this access. Adding a tournament requires `team_size`. `/settings nuke` explicitly confirms removal of in-use definitions and their references and rechecks permission; nuking a tournament deletes its teams and queue. `/tournament list` is available to players. The same bot admin access applies to roulette, test fixtures, and managing other teams. Configure a Discord role with `/settings bot-admin-role`; omit the role to clear it. Bot admins can change this setting. Manage Channel only applies in the channel where the command runs; the configured role applies across the server.

Use `/profile set` to update individual fields and `/profile roles` to choose multiple roles. Power accepts a decimal and an optional k, M, B, T, Q, or Qi suffix. `/profile delete` requires confirmation and removes your profile and participation in all pools in that Discord server. Deadlines are not used.

## Team display and test fixtures

`/roulette preview` accepts a mode: `random` (the default) or `balanced`. Balanced mode tries several arrangements, prioritizing close known power totals, then role coverage and class variety. Missing or invalid legacy power is treated as unknown and triggers a warning. Players without profiles can still participate. Leftover players are randomly selected and remain in the queue; review the preview before confirming.

Team lists show each player's game name, class emoji, and power. Default class emoji names are `SxS_Tank`, `SxS_Staff`, `SxS_Sword`, and `SxS_Healz`; upload those custom emoji to the Discord server for them to render. If an emoji is unavailable, the player is shown without one. Settings managers can change the mapping with `/settings class-icon`.

Admin-only `/test load_fixtures` loads sample profiles with reserved synthetic IDs, and `/test add_player` adds one by name to an existing team. `/test load_team_fixtures` creates those profiles and three teams in a separate `Fixture Pool`; remove that pool before loading it again. `/test test_read_out` displays hardcoded example teams without saving them. Sample players are not real Discord members and cannot be selected with the regular `/team add` member picker.

## Logging

`LOG_LEVEL` controls application logging and defaults to `DEBUG`. Set it in `.env` to `INFO`, `WARNING`, `ERROR`, or `CRITICAL` to reduce output. Startup logs include the installed version; connection logs list the servers the bot can see. Command logs include command names and Discord server, channel, and user IDs, but not command arguments. Discord library logs stay at INFO to avoid logging raw interaction payloads.

## Command registration

Enable User Install for the application in the Discord Developer Portal, configure its application command scope, and install the application to the owner's account. Run `python -m tournament_bot.main --sync` for initial registration or recovery. After that, the bot owner can use `/sync` in a one-to-one bot DM through their user installation to publish global commands. Authorization uses discord.py's `Bot.is_owner()`; for team-owned applications, discord.py's owner rules apply. Neither startup, reconnect nor joining a server triggers a sync. No privileged gateway intents are required.

Existing server-specific command copies can shadow global commands. After confirming the global commands, remove matching server copies for selected servers with `python -m tournament_bot.cleanup_commands SERVER_ID`. If Discord still shows old options, refresh the client and check the application's installation and command permissions. The local tests cannot verify Discord's live registration or client behavior.

## DMs and owner operations

Back up the SQLite database before upgrading, including any WAL and shared-memory files or use SQLite's backup API while the bot is running. Startup applies ordered schema migrations transactionally and stops if one fails.

Install the application with bot and application command scopes; keep bot DMs enabled. In a direct message, use `/preferences server` to select a shared server, `/preferences show` to check it, and `/profiles list` to list your profiles. `/profile set`, `/profile show`, `/profile roles`, `/team list`, and `/guide` also work in DMs. Profile and team data remain scoped to the selected server; membership is checked again when an action is applied. Queue and team changes remain in server channels.

The single application owner can send `!owner sync` to publish global commands without slash-command registration. They can also send `!owner status`, `!owner servers`, `!owner stats`, or `!owner audit [limit]` in a private DM. `!owner audit archive` asks for a UTC cutoff date and confirmation, then verifies a CSV file under `audit-archives` before deleting the exported rows. Back up that directory with the database. Team-owned applications do not grant owner access. The audit log records `bot_startup` on the first successful connection, `server_present` for each server visible at startup, and `server_join` when the bot joins a server. Reconnects do not produce another startup record.

After deployment, manually verify global command registration, server selection and profile editing in DMs, and owner commands in a private DM. Confirm that owner commands have no effect in a server or group DM. Discord-side behavior cannot be checked by the local test suite.
