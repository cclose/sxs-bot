# MVP specification

## Goal

Give a Discord server one place to see who is looking for a Sword x Staff tournament team, which teams have openings, and who is on each roster.

## Concepts

- **Player profile:** Discord user, in-game name, class, preferred role or roles, power level, game guild, and game server. Profiles can be updated and reused across tournaments.
- **Tournament:** A named event with a configurable team size, optional signup deadline, and status.
- **Queue:** Players looking for a team for a particular tournament.
- **Team:** A roster belonging to one tournament, with a captain and a maximum size.

Data is scoped to a Discord server. A game guild or game server is profile information, distinct from the Discord server.

## Commands

These names illustrate the intended slash-command hierarchy; exact arguments and interaction design can change during implementation.

| Command | Purpose |
| --- | --- |
| `/profile set` | Create or update your profile. |
| `/profile show [player]` | View your profile or another player's profile. |
| `/tournament create` | Admin creates a tournament with a name, team size, and optional deadline. |
| `/tournament list` | Show tournaments and their status. |
| `/queue join tournament [player]` | Join the queue; bot admins may select another player. |
| `/queue leave tournament [player]` | Leave the queue; bot admins may select another player. |
| `/queue list tournament` | Show queued players and relevant profile details. |
| `/team create tournament name [player]` | Create a team as captain; bot admins may select another member as captain. |
| `/team add tournament player` | Captain adds a player to their team; admins can manage any team. |
| `/team remove tournament player` | Captain or admin removes a player. |
| `/team leave tournament` | Leave your team. |
| `/team list tournament` | Show teams, captains, members, and open spots. |
| `/team captain tournament team player` | Admin assigns a captain. |
| `/team disband tournament team` | Admin disbands a team. |
| `/roulette preview tournament` | Admin previews random teams from the queue. |
| `/roulette confirm tournament` | Admin creates and posts the previewed teams. |

Admin commands must allow an admin to identify the team being managed; captain commands can resolve the actor's own team.

## Rules

- A player can belong to one team per tournament, and can participate in multiple tournaments.
- A player cannot be both queued and on a team for the same tournament. Creating a team or being added to one removes them from that tournament's queue.
- Captains can add a queued player or another Discord server member who is not already on a team for that tournament. The added player is notified and can leave.
- Teams cannot exceed the tournament's configured size. Removed players can join the queue themselves.
- If a captain leaves, an admin must assign a replacement before further captain actions.
- Bot admins can manage any team, assign captains, manage queue entries for other members, run roulette, manage server definitions, and create or update profiles for members of the server. Bot admins are the verified single application owner, server administrators, members with Manage Channel permission in the current channel, or members with the configured bot admin role. In DMs there is no current channel, so Manage Channel alone does not grant bot-admin access. Bot admins can set or clear the bot-admin role. Settings remain scoped to the Discord server. Players manage their own profiles and queue status; captains manage their own teams.
- Roulette shuffles queued players into complete teams; leftovers remain queued. Each generated team gets a randomly selected captain.
- Roulette requires a preview and confirmation. A queue change invalidates the preview and requires a new one.

## MVP acceptance

A server admin can create a four-person tournament; players can create profiles and join its queue; a captain can create a team and add players; and an admin can preview and confirm random teams from the remaining queue. Profiles, tournaments, queues, and teams survive a bot restart. Concurrent operations preserve the one-team-per-tournament and team-size rules.

## Later

- Reusable teams across tournaments.
- Open teams that players can join or request to join.
- Scheduled reminders and recurring tournaments.
- Matchmaking based on power, role, class, or preferences.

## Open questions

- Which profile fields are required before a player can queue or be added to a team?
- How should the bot notify a player when they are added, especially if a direct message cannot be delivered?
- What effect, if any, should a signup deadline have on commands? How are tournaments closed?
- What happens to remaining team members when an admin disbands a team?
- Can an admin be delegated without Discord administrator permission?

## Direct messages and power balance

Players select a shared Discord server with `/preferences server` and can inspect it with `/preferences show`. `/profiles list` summarizes profiles across shared servers. Profile set, show, and role selection, team listing, and the guide work in DMs after membership verification. Bot admins can also set another member's profile in a DM after verifying both memberships in the selected server. Server profiles remain separate, and queue and team mutations stay in server channels.

Balanced roulette uses the server's class-role assignments to form teams with one Tank, one Healer, and Fighter or Mage players in remaining slots when available. Within those formations it favors even known power totals, then preferred-role coverage. Missing power or class roles are reported in the preview. The application owner has private DM-only text commands for status, servers, statistics, and audit access, including confirmed archival.
