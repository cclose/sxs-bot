"""Private server selection and profile access."""
import discord
from discord import app_commands

from .models import DomainError, Player
from .services import PlayerService, SettingsService, TeamService
from .commands import render_teams


async def shared_servers(client, user_id):
    result = []
    for guild in client.guilds:
        try:
            await guild.fetch_member(user_id)
        except discord.NotFound:
            continue
        except discord.HTTPException as exc:
            raise DomainError('Could not verify server membership. Please try again.') from exc
        result.append(guild)
    return result


async def selected_server_context(interaction):
    with interaction.client.repo.read() as db:
        row = db.execute('SELECT server_id FROM user_preferences WHERE discord_id=?', (interaction.user.id,)).fetchone()
    if not row or not row[0]:
        raise DomainError('Select a server with /preferences server first.')
    guild = interaction.client.get_guild(row[0])
    if not guild:
        raise DomainError('The selected server is unavailable. Select another server.')
    try:
        member = await guild.fetch_member(interaction.user.id)
    except discord.NotFound as exc:
        raise DomainError('You are no longer in the selected server. Select another server.') from exc
    except discord.HTTPException as exc:
        raise DomainError('Could not verify server membership. Please try again.') from exc
    if member.id != interaction.user.id or getattr(member, 'guild', None) is None or member.guild.id != guild.id:
        raise DomainError('Could not verify server membership. Please try again.')
    return guild, member


async def selected_server(interaction):
    guild, _ = await selected_server_context(interaction)
    return guild


class ServerSelect(discord.ui.Select):
    def __init__(self, guilds, user_id):
        self.user_id = user_id
        super().__init__(placeholder='Select a server', options=[discord.SelectOption(label=g.name[:100], value=str(g.id)) for g in guilds[:25]])

    async def callback(self, interaction):
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message('This menu belongs to someone else.', ephemeral=True)
        guild = interaction.client.get_guild(int(self.values[0]))
        if not guild:
            return await interaction.response.send_message('That server is unavailable.', ephemeral=True)
        try:
            await guild.fetch_member(interaction.user.id)
        except discord.HTTPException:
            return await interaction.response.send_message('Could not verify membership in that server.', ephemeral=True)
        with interaction.client.repo.transaction() as db:
            db.execute('INSERT INTO user_preferences VALUES(?,?) ON CONFLICT(discord_id) DO UPDATE SET server_id=excluded.server_id', (interaction.user.id, guild.id))
        await interaction.response.edit_message(content=f'Selected {guild.name}.', view=None)


class Preferences(app_commands.Group):
    def __init__(self):
        super().__init__(name='preferences', description='Manage your DM preferences')

    @app_commands.command(name='server', description='Choose your active server for DMs')
    async def server(self, interaction: discord.Interaction):
        if interaction.guild_id:
            return await interaction.response.send_message('Use this command in a DM.', ephemeral=True)
        try:
            guilds = await shared_servers(interaction.client, interaction.user.id)
        except DomainError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)
        if not guilds:
            return await interaction.response.send_message('No shared servers found.', ephemeral=True)
        view = discord.ui.View(timeout=120)
        view.add_item(ServerSelect(guilds, interaction.user.id))
        await interaction.response.send_message('Choose a server.', view=view, ephemeral=True)

    @app_commands.command(name='show', description='Show your selected server')
    async def show(self, interaction: discord.Interaction):
        if interaction.guild_id:
            return await interaction.response.send_message('Use this command in a DM.', ephemeral=True)
        try:
            guild = await selected_server(interaction)
        except DomainError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)
        await interaction.response.send_message(f'Selected server: {guild.name}', ephemeral=True)


class Profiles(app_commands.Group):
    def __init__(self):
        super().__init__(name='profiles', description='View your profiles across servers')

    @app_commands.command(name='list', description='List your profiles in shared servers')
    async def list_profiles(self, interaction: discord.Interaction):
        if interaction.guild_id:
            return await interaction.response.send_message('Use this command in a DM.', ephemeral=True)
        try:
            guilds = await shared_servers(interaction.client, interaction.user.id)
        except DomainError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)
        service = PlayerService(interaction.client.repo)
        lines = []
        for guild in guilds:
            player = service.get_player(guild.id, interaction.user.id)
            if player:
                lines.append(f'{guild.name}: {player.game_name or "Unnamed"} — {player.character_class or "—"}, {player.roles or "—"}, {player.power or "—"}')
        await interaction.response.send_message('\n'.join(lines) or 'No profiles found in shared servers.', ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
