"""Publish command definitions and retire server copies after global verification."""
import hashlib
import json
import logging

import discord
from discord import app_commands

from .audit import AuditService

log = logging.getLogger(__name__)


def command_signature(payload):
    """Compare the callable interface, ignoring IDs, localization and API defaults."""
    result = {key: payload[key] for key in ('name', 'type')}
    if result['type'] not in (1, 2):
        result['required'] = payload.get('required', False)
        result['autocomplete'] = payload.get('autocomplete', False)
        result['choices'] = sorted(
            [(choice['name'], choice['value']) for choice in payload.get('choices', [])],
            key=lambda choice: choice[0],
        )
    result['options'] = sorted(
        [command_signature(option) for option in payload.get('options', [])],
        key=lambda option: option['name'],
    )
    return result


def manifest(commands):
    return sorted([command_signature(command) for command in commands], key=lambda c: (c['name'], c['type']))


async def sync_and_verify(tree, guild=None):
    scope = f'server {guild.id}' if guild else 'global'
    expected = manifest([command.to_dict(tree) for command in tree.get_commands(guild=guild)])
    fingerprint = hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest()[:12]
    log.info('Publishing %d commands scope=%s schema=%s', len(expected), scope, fingerprint)
    log.debug('Expected command interfaces: %s', json.dumps(expected, sort_keys=True))
    await tree.sync(guild=guild)
    published = await tree.fetch_commands(guild=guild)
    actual = manifest([command.to_dict() for command in published])
    if actual != expected:
        log.error('Published command interfaces differ: %s', json.dumps(actual, sort_keys=True))
        raise RuntimeError(f'Command verification failed for {scope}; server command cleanup skipped.')
    log.info('Verified %d commands scope=%s schema=%s', len(published), scope, fingerprint)
    for command in published:
        log.debug('Published command /%s id=%s scope=%s', command.name, command.id, scope)
    return published


async def remove_duplicates(tree, guild, global_commands):
    """Delete only this app's server commands with a verified global replacement."""
    keys = {(command.name, command.type) for command in global_commands}
    if not keys:
        raise RuntimeError('No verified global commands; refusing to clean server commands.')
    local = await tree.fetch_commands(guild=guild)
    duplicates = [command for command in local if (command.name, command.type) in keys]
    for command in duplicates:
        log.info('Removing duplicate server command /%s id=%s server_id=%s', command.name, command.id, guild.id)
        try:
            await command.delete()
        except discord.NotFound:
            pass  # Another cleanup may have already removed it.
    remaining = await tree.fetch_commands(guild=guild)
    if any((command.name, command.type) in keys for command in remaining):
        raise RuntimeError(f'Duplicate command verification failed for server {guild.id}')
    log.info('Server command audit server_id=%s removed=%d retained=%d', guild.id, len(duplicates), len(remaining))


@app_commands.command(name='sync', description='Synchronize global application commands (owner only)')
@app_commands.allowed_installs(guilds=False, users=True)
@app_commands.allowed_contexts(guilds=False, dms=True, private_channels=False)
async def sync_command(interaction: discord.Interaction):
    bot = interaction.client
    if (interaction.guild_id is not None or interaction.channel is None
            or interaction.channel.type != discord.ChannelType.private
            or not interaction.is_user_integration()):
        return await interaction.response.send_message('Use this command in a private bot DM through your user installation.', ephemeral=True)
    try:
        authorized = await bot.is_owner(interaction.user)
    except Exception:
        log.exception('Owner check for command sync failed')
        return await interaction.response.send_message('Could not verify the application owner.', ephemeral=True)
    if not authorized:
        return await interaction.response.send_message('Only the bot owner can synchronize commands.', ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        synced = await bot.tree.sync()
    except Exception as error:
        log.exception('Global command sync failed')
        detail = discord.utils.escape_mentions(str(error))[:1500]
        return await interaction.followup.send(f'Command sync failed: {detail or type(error).__name__}', ephemeral=True)
    try:
        AuditService(bot.repo).record('command_sync', actor_id=interaction.user.id)
    except Exception:
        log.exception('Could not record command sync audit event')
        return await interaction.followup.send(f'Synchronized {len(synced)} global commands, but could not record the audit event.', ephemeral=True)
    await interaction.followup.send(f'Synchronized {len(synced)} global commands.', ephemeral=True)
