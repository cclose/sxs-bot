"""Private, application-owner-only operational commands."""
import asyncio
import logging
import time
from datetime import date, timedelta

import discord

from .audit import AuditService
from .services import SettingsService

log = logging.getLogger(__name__)


async def is_owner(client, user):
    try:
        app = await client.application_info()
        return app.team is None and app.owner is not None and app.owner.id == user.id
    except discord.HTTPException:
        return False


async def handle_owner(client, message):
    if not isinstance(message.channel, discord.DMChannel) or message.author.bot:
        return
    parts = message.content.strip().split()
    if len(parts) < 2 or parts[0] != '!owner' or not await is_owner(client, message.author):
        return
    service = AuditService(client.repo)
    command = parts[1:]
    if command == ['list']:
        await message.channel.send('Owner commands:\n!owner list — show commands\n!owner status — version, uptime, and server count\n!owner servers — list server IDs\n!owner settings <server_id> — show server settings\n!owner stats — database counts\n!owner sync — sync global commands\n!owner audit [limit] — recent events (1–100)\n!owner audit archive — archive older events')
    elif command[0] == 'settings':
        if len(command) != 2 or not command[1].isascii() or not command[1].isdigit():
            return await message.channel.send('Use !owner settings <server_id>. Find IDs with !owner servers.')
        server_id = int(command[1])
        guild = next((g for g in client.guilds if g.id == server_id), None)
        if guild is None:
            return await message.channel.send('The bot is not in that server. Use !owner servers to see available IDs.')
        settings = SettingsService(client.repo)
        definitions, icons, tournaments, role = settings.snapshot(server_id)
        class_roles = settings.class_roles(server_id)
        lines = [f'Settings for {guild.name} ({server_id})', f'Bot admin role ID: {role or "None"}']
        for kind in ('class', 'role', 'guild', 'server'):
            names = (f'{name} ({class_roles.get(name) or "unassigned"})' if kind == 'class' else name for k, name in definitions if k == kind)
            label = 'Classes' if kind == 'class' else f'{kind.title()}s'
            lines.append(f'{label}: ' + (', '.join(names) or 'None'))
        lines.append('Class icons: ' + (', '.join(f'{name}: {emoji}' for name, emoji in icons) or 'None'))
        lines.append('Tournaments: ' + (', '.join(f'{name} (size {size}, {status})' for name, size, status in tournaments) or 'None'))
        content = discord.utils.escape_mentions('\n'.join(lines))
        for start in range(0, len(content), 1900):
            await message.channel.send(content[start:start + 1900], allowed_mentions=discord.AllowedMentions.none())
    elif command == ['sync']:
        try:
            synced = await client.tree.sync()
        except Exception as error:
            log.exception('Global command sync failed')
            detail = discord.utils.escape_mentions(str(error))[:1500]
            return await message.channel.send(f'Command sync failed: {detail or type(error).__name__}')
        try:
            service.record('command_sync', actor_id=message.author.id)
        except Exception:
            log.exception('Could not record command sync audit event')
            return await message.channel.send(f'Synchronized {len(synced)} global commands, but could not record the audit event.')
        await message.channel.send(f'Synchronized {len(synced)} global commands.')
    elif command == ['status']:
        uptime = timedelta(seconds=max(0, int(time.monotonic() - client.started_monotonic)))
        await message.channel.send(f'Connected; {len(client.guilds)} servers.\nVersion: {client.build_version}\nUptime: {uptime}')
    elif command == ['servers']:
        await message.channel.send('\n'.join(f'{g.name} ({g.id})' for g in client.guilds)[:1900] or 'No servers.')
    elif command == ['stats']:
        with client.repo.read() as db:
            counts = {table: db.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in ('players', 'teams', 'tournaments', 'audit_events')}  # nosec B608: fixed table names
        await message.channel.send(', '.join(f'{k}: {v}' for k, v in counts.items()))
    elif command == ['audit', 'archive']:
        await message.channel.send('Enter a UTC cutoff date (YYYY-MM-DD); events before that date will be archived.')
        def check(reply):
            return reply.author.id == message.author.id and reply.channel.id == message.channel.id
        try:
            reply = await client.wait_for('message', check=check, timeout=120)
            cutoff = date.fromisoformat(reply.content.strip()).isoformat()
            if not await is_owner(client, reply.author):
                return
            await message.channel.send(f'Archive events before {cutoff} UTC? Reply YES to confirm.')
            confirmation = await client.wait_for('message', check=check, timeout=120)
            if confirmation.content.strip() != 'YES' or not await is_owner(client, confirmation.author):
                return
            path, count = service.archive(cutoff)
            await message.channel.send(f'Archived {count} events to {path}.')
        except (ValueError, asyncio.TimeoutError):
            await message.channel.send('Archive cancelled: invalid date or timed out.')
        except Exception:
            log.exception('Audit archive failed')
            await message.channel.send('Archive failed; events were not deleted.')
    elif command[0] == 'audit' and len(command) <= 2:
        try:
            limit = int(command[1]) if len(command) == 2 else 20
            if not 1 <= limit <= 100:
                raise ValueError
        except ValueError:
            return await message.channel.send('Limit must be between 1 and 100.')
        rows = service.recent(limit)
        lines = [f"{r['timestamp']} {r['event_type']} actor={r['actor_id']} server={r['server_id']} ref={r['reference']}" for r in rows]
        # Keep every message within Discord's message size limit.
        chunks = []
        for line in lines:
            if not chunks or len(chunks[-1]) + len(line) + 1 > 1900:
                chunks.append(line)
            else:
                chunks[-1] += '\n' + line
        for chunk in chunks or ['No audit events.']:
            await message.channel.send(chunk, allowed_mentions=discord.AllowedMentions.none())
