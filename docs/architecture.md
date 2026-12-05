# Architecture

Keep Discord interaction handling separate from the tournament rules. The initial deployment is one Python process using discord.py and a SQLite database on persistent storage.

```text
Discord slash commands
        ↓
Command handlers
        ↓
Services
        ↓
Models and repositories
        ↓
SQLite
```

## Responsibilities

- **Command handlers** use discord.py's built-in command groups and decorators. They parse Discord input, call services, and translate results and expected errors into Discord responses. Do not build a custom command framework.
- **Services** coordinate use cases, authorization, cross-object rules, and persistence. They do not depend on Discord interaction objects.
- **Models** include `Player`, `Team`, and `Tournament` classes. They represent domain data and can enforce rules local to an object, such as whether a team is full.
- **Repositories** load and persist domain data. Keep SQL and storage details out of command handlers and models.
- **Database transactions** group related changes, such as adding a player to a team and removing them from the queue. Enforce uniqueness in the database and protect capacity checks against concurrent updates.

Use domain-specific exceptions for expected failures, such as a full team or an already-assigned player. Handlers turn these into useful messages. Unexpected errors should be logged and produce a generic user-facing error.

The intended API can read like:

```python
player = player_service.get_player(discord_id)
team = team_service.get_team(tournament_id, "Team A")
team_service.add_player(tournament_id, actor_id, player.discord_id)
```

The team model may expose `team.add_player(player)` for local roster rules. The service performs the full operation, including authorization, cross-team checks, and persistence. Exact signatures and transaction boundaries will be settled during implementation.

## Suggested layout

```text
tournament_bot/
├── main.py              # Configure dependencies and start the bot
├── commands/
├── models/
├── services/
├── repositories/
├── database/
└── errors.py
```

Keep `main.py` focused on wiring and startup. Tests should exercise service rules and persistence independently of Discord, including transaction and concurrency behavior where needed.

## Operations

Store the bot token in an environment variable, never in source control. Persist and back up the SQLite database. Reminders and cron jobs are deferred until the core flow works; any future scheduler must account for bot restarts.
