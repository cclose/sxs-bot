# Sword x Staff Tournament Bot

A Discord bot for organizing Sword x Staff tournament teams. Players can maintain profiles, join a looking-for-team queue, and form teams; organizers can create tournaments and generate random teams.

The bot uses Python, discord.py, and SQLite.

- [MVP specification](docs/spec.md)
- [Architecture](docs/architecture.md)
- [Changelog](CHANGELOG.md)
- [Latest release notes](release_notes.md)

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

## Run on a remote host with containers

Clone the repository on the host and install a container engine with Compose support, such as Docker Compose or Podman with `podman-compose`. The examples below use `docker compose`; with Podman, use `podman-compose` instead. Run the commands from the repository directory.

Compose uses Docker's `local` logging driver, rotating logs at 10 MB and retaining three files. For Podman, replace the service's `logging` block with `logging: {driver: journald}` and configure journal retention on the host before starting it.

```bash
mkdir -p data
cp .env.example .env
chmod 600 .env
# Edit .env and set DISCORD_TOKEN.
docker compose build
docker compose run --rm bot python -m tournament_bot.main --sync
docker compose up -d
docker compose logs -f bot
```

The initial sync publishes global commands and exits; the regular service does not sync automatically. Alternatively, once running, the application owner can sync through a private DM as described below. The bot opens an outbound connection to Discord; it does not need a published inbound port.

The image runs Tini as PID 1 to forward signals and reap orphaned child processes, including for one-off commands. Container stops send SIGINT so Python's asyncio runner can cancel the bot and run its Discord client cleanup. Compose allows 30 seconds for shutdown before forcing termination. Use `docker compose stop` for a normal shutdown.

The `data/` directory holds the database, its SQLite sidecar files, and `audit-archives/`. Both `data/` and `.env` are ignored by Git. Ensure the container can write to `data/`. On SELinux hosts, change the volume in `compose.yaml` to `./data:/data:Z` if access is denied. Rootless Podman must remain enabled for the host user after logout (for example, enable user lingering on a systemd host); verify the service restarts after a host reboot. Restart policies depend on the container engine and its startup configuration.

To update, back up the database and audit archives first, pull the desired commit, then run `docker compose up -d --build` and inspect the logs. Startup runs database migrations, so keep a matching database backup if you need to roll back. Use SQLite's backup API for a consistent backup while the bot is running, and back up `data/audit-archives/` as well. Alternatively, stop the bot before copying the entire `data/` directory. Store backups outside the host and test restoring them. When moving an existing installation, stop it and copy its database and associated SQLite sidecar files into `data/` as `sxs-bot.sqlite3` and move its `audit-archives/` alongside it. Do not run two bot instances against the same data.

For Podman hosts, the optional [Task](https://taskfile.dev/) runner and the `sqlite3` command-line tool provide shortcuts from the project directory:

```bash
task backup   # Consistent database snapshot under data/backups/
git pull      # Update the checkout when desired
task deploy   # Stop, rebuild, start, and show recent startup logs
task logs     # Follow startup logs (Ctrl+C to stop following)
```

`task deploy` stops and removes the current Compose container before rebuilding, so the bot is offline during the build and remains stopped if the build fails. After starting, it waits five seconds and prints the latest 30 log lines; startup may still be in progress. The database remains in `data/`. `task restart` restarts the existing container without rebuilding or pulling, `task status` shows containers, and `task test` runs the Python tests. `task` lists the available commands. The backup task verifies its database snapshot and works while the bot is running; `data/`, including `data/backups/`, is already ignored by Git. Back up `data/audit-archives/` separately and copy both backups off the host. Deployment does not automatically pull or back up; on a first deployment there may be no database to back up.

Profile fields are optional and may be updated individually. A player without a profile can still join a queue or team. Disbanding a team removes its roster; players can join the queue themselves. Players added to teams are mentioned in the command channel rather than sent a direct message.

## Definitions and profiles

Use `/guide` for a private quick guide tailored to server channels or DMs.

Use `/changelog` to read the latest release notes privately, or select a version to read an older entry. This works in server channels and DMs. In a server channel, bot admins can set `publish` to post the selected entry for everyone to see.

Databases from before the definitions feature require a reset; current databases are preserved. Each Discord server gets default classes and roles, plus 4v4 and Nexus pools with four-person teams. Guilds and game servers start empty.

The verified single Discord application owner has bot-admin access in every server where the bot is installed. Server administrators and members with **Manage Channel** permission in the current channel can also use `/settings list`, `/settings add`, `/settings rename`, and `/settings remove` with a definition kind. Settings still apply to the entire Discord server. Manage Roles alone does not grant this access. Adding a tournament requires `team_size`. `/settings nuke` explicitly confirms removal of in-use definitions and their references and rechecks permission; nuking a tournament deletes its teams and queue. `/tournament list` is available to players. The same bot admin access applies to roulette, test fixtures, and managing other teams. Configure a Discord role with `/settings bot-admin-role`; omit the role to clear it. Bot admins can change this setting. Manage Channel only applies in the channel where the command runs; the configured role applies across the server.

Use `/profile set` to update individual fields and `/profile roles` to choose multiple roles. Power accepts a decimal and an optional k, M, B, T, Q, or Qi suffix. `/profile delete` requires confirmation and removes your profile and participation in all pools in that Discord server. Deadlines are not used.

Bot admins can use the optional `player` field on `/profile set` to create or update another server member's profile. Omitted fields and existing preferred roles are preserved. This also works in a DM using the selected server after verifying both memberships. In DMs, server Administrators, members with the configured bot-admin role, and the application owner qualify; Manage Channel permission alone applies only in the server channel where it is effective. The response is private to the caller.

## Contributing and releases

Create a feature branch and add exactly one new JSON file under `changes/`. For a release, set `type` to `patch`, `minor`, or `major`, set `date` to the current local date in `YYYY-MM-DD` format, and provide at least one list named `added`, `changed`, `fixed`, or `upgrade`. See the existing manifest for an example. For documentation or other work that needs no release, use `{"type": "skip"}`. Do not edit prior manifests. Fetch main and run `task release-generate` to prepare the version, changelog, and release notes. Run `task release-check` to validate them. When main advances, update your branch and regenerate.

Install the developer tools with `python -m pip install -e . ruff bandit pip-audit checkov pre-commit`, install Task and Gitleaks separately, and run `pre-commit install`. Run `task test lint security secrets release-check` before opening a PR. The dependency audit needs network access. Gitleaks scans Git history and the pre-commit hook scans staged changes. Rotate any real credential found in history.

Ruff checks syntax and critical correctness rules. Bandit suppressions cover SQL identifiers selected from fixed application constants. Checkov currently excludes the Docker healthcheck and non-root checks: this bot has no health endpoint and existing persistent volume permissions depend on the current container user. Revisit these exceptions when deployment changes.

Squash merge only after the branch is current with main and CI passes. The merge workflow creates an annotated version tag and starts image and GitHub Release publishing. For a failed publish, run the Publish workflow with the existing tag. Existing images are reused on retries. Cleanup starts in dry-run mode; after reviewing its output, set the repository variable `CLEANUP_IMAGES` to `true` to delete older versioned images. Git tags and releases remain available.

Configure a GitHub App installed on this repository with contents read/write permission, and set `RELEASE_APP_ID` and `RELEASE_APP_PRIVATE_KEY` as Actions secrets. The app prepares release files only for branches in this repository. The first PR that introduces the workflow must generate its release files locally because the trusted preparation workflow must first exist on main. Configure Actions to allow workflow PRs, enable squash merging, and require CI and an up-to-date branch where the GitHub plan supports branch protection. Set package access so the repository workflow has admin access to its GHCR package. Manually generate release files for fork PRs.

Bot admins may use the optional `player` field on `/queue join` and `/queue leave` to manage another server member's queue entry, and on `/team create` to create a team with that member as captain. To manage existing teams, admins can specify `team` on `/team add` and `/team remove`, and use `/team captain` to assign a team member as captain. Sync global commands after upgrading and verify the options in a server channel.

## Team display and test fixtures

`/roulette preview` accepts a mode: `random` (the default) or `balanced`. Balanced mode tries to place one Tank and one Healer class role on each team, then fills with Fighters and Mages interchangeably. It balances known power among candidate formations and uses preferred-role coverage as a tiebreaker. If a role is unavailable, teams are filled from the remaining players. Missing or invalid power and unassigned class roles trigger preview warnings; players without profiles can still participate. Unselected players remain in the queue; review the preview before confirming.

The fixed class roles are Healer, Fighter, Tank, and Mage. Adding a class with `/settings add` requires the `class_role` choice and accepts an optional `class_icon` from the current server; `/settings list` with kind `class` shows roles and icons, and `/settings class-role` updates an existing class. Class roles are distinct from a player's preferred roles. The upgrade maps known existing classes, including Arcanist if present, without adding missing classes. Custom or unrecognized existing classes remain unassigned until a settings manager assigns them. Changing a class role invalidates that server's roulette previews.

Team lists, queue lists, and profile views show each player's class emoji when available. Default class emoji names are `SxS_Tank`, `SxS_Staff`, `SxS_Sword`, and `SxS_Healz`; upload those custom emoji to the Discord server for them to render. If an emoji is unavailable, the player is shown without one. Settings managers can change the mapping with `/settings class-icon` by selecting a custom emoji from this server or entering its name, with or without colons. Unicode emoji and emojis from other servers are not supported. In DMs, profile views use the selected server's icons.

Queue lists, team lists, and roulette previews use player names without mentions. If no game name is available, the bot uses a cached server display name or the player's ID.

In a one-to-one DM with the bot, the application owner can use `!owner list` to see owner commands. Use `!owner servers` to find a server ID and `!owner settings <server_id>` to inspect its settings, including class icon mappings. This settings view is read-only.

Admin-only `/test load_fixtures` loads sample profiles with reserved synthetic IDs, and `/test add_player` adds one by name to an existing team. `/test load_team_fixtures` creates those profiles and three teams in a separate `Fixture Pool`; remove that pool before loading it again. `/test test_read_out` displays hardcoded example teams without saving them. Sample players are not real Discord members and cannot be selected with the regular `/team add` member picker.

## Logging

`LOG_LEVEL` controls application logging and defaults to `DEBUG`. Set it in `.env` to `INFO`, `WARNING`, `ERROR`, or `CRITICAL` to reduce output. Startup logs include the installed version; connection logs list the servers the bot can see. Command logs include command names and Discord server, channel, and user IDs, but not command arguments. Discord library logs stay at INFO to avoid logging raw interaction payloads.

## Command registration

Enable User Install for the application in the Discord Developer Portal, configure its application command scope, and install the application to the owner's account. Run `python -m tournament_bot.main --sync` for initial registration or recovery. After that, the bot owner can use `/sync` in a one-to-one bot DM through their user installation to publish global commands. Authorization uses discord.py's `Bot.is_owner()`; for team-owned applications, discord.py's owner rules apply. Neither startup, reconnect nor joining a server triggers a sync. No privileged gateway intents are required.

Existing server-specific command copies can shadow global commands. After confirming the global commands, remove matching server copies for selected servers with `python -m tournament_bot.cleanup_commands SERVER_ID`. If Discord still shows old options, refresh the client and check the application's installation and command permissions. The local tests cannot verify Discord's live registration or client behavior.

## DMs and owner operations

Back up the SQLite database before upgrading, including any WAL and shared-memory files or use SQLite's backup API while the bot is running. Startup applies ordered schema migrations transactionally and stops if one fails. The class-role migration preserves existing data, maps recognized classes, and invalidates existing roulette previews; run a new preview after upgrading.

Install the application with bot and application command scopes; keep bot DMs enabled. In a direct message, use `/preferences server` to select a shared server, `/preferences show` to check it, and `/profiles list` to list your profiles. `/profile set`, `/profile show`, `/profile roles`, `/team list`, and `/guide` also work in DMs. Profile and team data remain scoped to the selected server; membership is checked again when an action is applied. Queue and team changes remain in server channels.

The single application owner can send `!owner sync` to publish global commands without slash-command registration. They can also send `!owner status`, `!owner servers`, `!owner stats`, or `!owner audit [limit]` in a private DM. Status shows the running build version, process uptime, and server count; reconnects do not reset uptime. `!owner audit archive` asks for a UTC cutoff date and confirmation, then verifies a CSV file under `audit-archives` before deleting the exported rows. Back up that directory with the database. Team-owned applications do not grant owner access. The audit log records `bot_startup` on the first successful connection, `server_present` for each server visible at startup, and `server_join` when the bot joins a server. Reconnects do not produce another startup record.

After deployment, sync and verify global command registration, including `/changelog` and its `publish` option, the optional `/profile set player`, the `/settings add` class-role choices and optional class icon, and `/settings class-role`. Manually verify changelog version selection, private responses, and admin-only publishing in a server, the player picker and admin checks in a server and DM, adding a class with a selected emoji, the class-role requirement, selecting a custom emoji in `/settings class-icon`, server selection and profile editing in DMs, and owner commands in a private DM. Confirm that owner commands have no effect in a server or group DM. Discord-side behavior cannot be checked by the local test suite.
