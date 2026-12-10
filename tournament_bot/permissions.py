"""Bot administrator authorization, scoped to one Discord server."""
import discord

from .models import DomainError
from .owner import is_owner


async def is_bot_admin(client, server_id, member, channel_permissions=None):
    """Check verified membership and optionally permissions in the current channel."""
    if channel_permissions and (channel_permissions.administrator or channel_permissions.manage_channels):
        return True
    if channel_permissions is None and member.guild_permissions.administrator:
        return True
    with client.repo.read() as db:
        row = db.execute('SELECT role_id FROM bot_admin_roles WHERE server_id=?', (server_id,)).fetchone()
    if row and any(role.id == row['role_id'] for role in member.roles):
        return True
    return await is_owner(client, member)


async def can_manage_settings(interaction, *, guild=None, member=None):
    if interaction.guild_id:
        if guild is not None or member is not None or getattr(interaction, 'permissions', None) is None:
            return False
        return await is_bot_admin(interaction.client, interaction.guild_id, interaction.user, interaction.permissions)
    if (guild is None or member is None or getattr(member, 'guild', None) is None
            or not getattr(interaction, 'channel', None)
            or interaction.channel.type != discord.ChannelType.private
            or member.id != interaction.user.id or member.guild.id != guild.id):
        return False
    return await is_bot_admin(interaction.client, guild.id, member)


async def require_settings_manager(interaction, *, guild=None, member=None):
    if not await can_manage_settings(interaction, guild=guild, member=member):
        raise DomainError('You need bot admin access in this server.')
