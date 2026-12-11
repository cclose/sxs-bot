import logging
import re
from typing import Literal

import discord
from discord import app_commands

from .models import DomainError, Player
from .balancing import player_power
from .changelog import changelog_entry, load_changelog, matching_versions, message_chunks
from .permissions import can_manage_settings, require_settings_manager
from .services import SettingsService, FixtureService, FIXTURES, PlayerService, TeamService

log = logging.getLogger(__name__)


async def context_server_id(interaction):
    if interaction.guild_id:
        return interaction.guild_id
    from .dm import selected_server
    return (await selected_server(interaction)).id

@app_commands.command(name='guide', description='Get a private guide to using the bot')
async def guide(interaction: discord.Interaction):
    if not interaction.guild_id:
        message = (
            '**SxS Bot — DM guide**\n'
            '**Choose a server**\n'
            '`/preferences server` — select a server you share with the bot.\n'
            '`/preferences show` — check your selection.\n'
            '`/profiles list` — see your profiles across shared servers.\n\n'
            '`/changelog` — read the latest changes or choose a version.\n\n'
            '**Your selected server**\n'
            '`/profile set` — update your game name, class, power, game guild, and game server.\n'
            'Bot admins may set another member’s profile with the `player` option.\n'
            '`/profile roles` — choose your roles.\n'
            '`/profile show` — view your own profile.\n'
            '`/team list` — see a tournament’s teams.\n\n'
            'Profiles are separate for each Discord server. The bot checks your membership in the selected server. '
            'Use a server channel for tournament and queue commands, team changes, and profile deletion.'
        )
    else:
        message = (
            '**SxS Bot — server guide**\n'
            '**Get started**\n'
            '`/profile set` — set your game name, class, power (like `2.5M`), guild, and server.\n'
            '`/profile roles` — pick your roles.\n'
            '`/profile show` — view a profile; `/profile delete` removes yours.\n'
            '`/tournament list` — see the available tournaments.\n\n'
            '`/changelog` — read the latest changes or choose a version; bot admins can publish it.\n\n'
            '**Looking for a team?**\n'
            '`/queue join` — join a tournament queue.\n'
            '`/queue list` — see who is looking.\n'
            '`/queue leave` — leave the queue.\n\n'
            '**Building a team?**\n'
            '`/team create` — create a team and become its captain.\n'
            '`/team add` — add a player to your team.\n'
            '`/team list` — see teams and open spots.\n'
            '`/team remove` — remove a player; `/team leave` — leave your team.\n\n'
            '**Settings managers**\n'
            'Bot admins can manage definitions with `/settings`, assign captains with `/team captain`, '
            'edit another member’s profile with `/profile set player`, and use `/roulette preview` '
            'and `/roulette confirm` to form random or balanced teams.\n\n'
            'In a DM with the bot, use `/guide` for profile and server-selection commands.'
        )
    await interaction.response.send_message(message, ephemeral=True)


@app_commands.command(name='changelog', description='Read changes in the latest or a selected version')
@app_commands.describe(version='Choose a version, or leave empty for the latest', publish='Post to this server channel (bot admins only)')
async def changelog(interaction: discord.Interaction, version: str = None, publish: bool = False):
    try:
        if publish:
            if not interaction.guild_id:
                raise DomainError('Publishing the changelog is only available in a server channel.')
            await require_settings_manager(interaction)
        entry = changelog_entry(load_changelog(), version)
    except DomainError as exc:
        return await interaction.response.send_message(str(exc), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
    chunks = message_chunks(entry)
    await interaction.response.send_message(chunks[0], ephemeral=not publish, allowed_mentions=discord.AllowedMentions.none())
    for chunk in chunks[1:]:
        await interaction.followup.send(chunk, ephemeral=not publish, allowed_mentions=discord.AllowedMentions.none())


@changelog.autocomplete('version')
async def changelog_versions(interaction: discord.Interaction, current: str):
    try:
        return [app_commands.Choice(name=version, value=version) for version in matching_versions(load_changelog(), current)]
    except DomainError:
        return []


async def admin(interaction):
    return await can_manage_settings(interaction)


async def require_admin(interaction):
    if not await admin(interaction):
        raise DomainError('You need the bot admin role, Manage Channel here, or server Administrator permission.')


def player_name(player_id, guild, game_name=None):
    if game_name:
        name = game_name
    else:
        member = guild.get_member(player_id) if guild and player_id > 0 else None
        name = member.display_name if member else (f'Player {player_id}' if player_id > 0 else 'Unknown player')
    return discord.utils.escape_markdown(discord.utils.escape_mentions(name))


def class_icon(character_class, icons, guild):
    emoji_name = icons.get((character_class or '').casefold(), '')
    emoji = discord.utils.get(guild.emojis, name=emoji_name) if guild and emoji_name else None
    return f'{emoji} ' if emoji else ''


def resolve_class_icon(interaction, value):
    value = value.strip()
    custom = re.fullmatch(r'<a?:[A-Za-z0-9_]{2,32}:(\d{1,20})>', value)
    name = re.fullmatch(r':?([A-Za-z0-9_]{2,32}):?', value)
    if custom:
        input_type = 'custom_emoji'
        matched = discord.utils.get(interaction.guild.emojis, id=int(custom.group(1)))
    elif name:
        input_type = 'name'
        matched = discord.utils.get(interaction.guild.emojis, name=name.group(1))
    else:
        input_type = 'other'
        matched = None
    log.info('Class icon lookup server_id=%s user_id=%s input_type=%s matched=%s',
             interaction.guild_id, interaction.user.id, input_type, bool(matched))
    if not matched:
        raise DomainError('Use a custom emoji from this Discord server or its name (for example, SxS_Healz).')
    return matched.name


def team_lines(teams, players, icons, guild):
    def format_player(player_id):
        p = players.get(player_id)
        if not p:
            return player_name(player_id, guild)
        prefix = class_icon(p.character_class, icons, guild)
        name = player_name(player_id, guild, p.game_name)
        return f'{prefix}{name}' + (f' {p.power}' if p.power else '')
    return '\n\n'.join(f'**{discord.utils.escape_markdown(t.name)}**\n' + ('\n'.join(format_player(p) for p in t.players) or 'No players') for t in teams) or 'No teams yet.'


def render_teams(service, interaction, teams):
    players = PlayerService(service.repo)
    roster = {pid: players.get_player(interaction.guild_id, pid) for team in teams for pid in team.players}
    return team_lines(teams, roster, SettingsService(service.repo).icons(interaction.guild_id), interaction.guild)


class Group(app_commands.Group):
    async def interaction_check(self, interaction):
        log.debug('Checking command %s server_id=%s user_id=%s',
                  interaction.command.qualified_name, interaction.guild_id, interaction.user.id)
        if not interaction.guild_id and self.name == 'team' and interaction.command.name != 'list':
            raise DomainError('Use this command in a server.')
        if interaction.guild_id:
            self.settings.seed(interaction.guild_id)
        return True

    async def on_error(self, interaction, error):
        original = getattr(error, 'original', error)
        if isinstance(original, DomainError):
            log.info('Command rejected: %s server_id=%s user_id=%s error_type=%s',
                     interaction.command.qualified_name, interaction.guild_id,
                     interaction.user.id, type(original).__name__)
            message = str(original)
        else:
            log.error('Command failed', exc_info=(type(original), original, original.__traceback__))
            message = 'Something went wrong. Please try again or contact an administrator.'
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)


class ProfileCommands(Group):
    def __init__(self, service):
        super().__init__(name='profile', description='Manage player profiles')
        self.service = service
        self.settings = SettingsService(service.repo)

    @app_commands.command(name='set', description='Set or update your profile')
    @app_commands.describe(player='Another player (bot admins only)')
    async def set_profile(self, interaction: discord.Interaction, game_name: str = None, character_class: str = None, power: str = None, game_guild: str = None, game_server: str = None, player: discord.User = None):
        if interaction.guild_id:
            guild = interaction.guild
            actor_member = None
        else:
            from .dm import selected_server_context
            guild, actor_member = await selected_server_context(interaction)
        target = player or interaction.user
        is_admin = False
        if target.id != interaction.user.id:
            if interaction.guild_id:
                await require_settings_manager(interaction)
            else:
                await require_settings_manager(interaction, guild=guild, member=actor_member)
            target_id = target.id
            try:
                target = await guild.fetch_member(target_id)
            except discord.NotFound as exc:
                raise DomainError('That player is not a member of the selected server.') from exc
            except discord.HTTPException as exc:
                raise DomainError('Could not verify the player’s server membership. Please try again.') from exc
            if target.id != target_id or getattr(target, 'guild', None) is None or target.guild.id != guild.id:
                raise DomainError('Could not verify the player’s server membership. Please try again.')
            if target.bot:
                raise DomainError('Bots cannot have player profiles.')
            is_admin = True
        self.service.update_profile(guild.id, target.id, interaction.user.id, is_admin=is_admin, game_name=game_name,
                                    character_class=character_class, power=power, guild=game_guild, server=game_server)
        await interaction.response.send_message('Profile saved.', ephemeral=True)

    @app_commands.command(name='roles', description='Choose your roles')
    async def roles(self, interaction: discord.Interaction):
        server_id = await context_server_id(interaction)
        names = self.settings.names(server_id, 'role')
        if not names:
            raise DomainError('No roles have been configured.')
        if len(names) > 25:
            raise DomainError('Too many roles configured for the selection menu (maximum 25).')
        await interaction.response.send_message('Select your roles; submit no selections to clear them.', view=RoleView(self, interaction.user.id, names, server_id), ephemeral=True)

    @app_commands.command(name='delete', description='Delete your profile and leave all teams and queues')
    async def delete(self, interaction: discord.Interaction):
        if not interaction.guild_id:
            raise DomainError('Use this command in a server.')
        await interaction.response.send_message('Delete your profile and leave all teams and queues in this server?', view=ConfirmView(interaction.user.id, lambda: self.settings.delete_profile(interaction.guild_id, interaction.user.id)), ephemeral=True)

    @app_commands.command(name='show', description='Show a player profile')
    async def show(self, interaction: discord.Interaction, player: discord.Member = None):
        if interaction.guild_id:
            guild = interaction.guild
        else:
            from .dm import selected_server
            guild = await selected_server(interaction)
        server_id = guild.id
        if not interaction.guild_id and player and player.id != interaction.user.id:
            raise DomainError('In DMs you can only view your own profile.')
        player = player or interaction.user
        p = self.service.get_player(server_id, player.id)
        if not p:
            raise DomainError('That player has not created a profile yet.')
        icon = class_icon(p.character_class, self.settings.icons(server_id), guild)
        await interaction.response.send_message(f'**{p.game_name or player.display_name}** — Class: {icon}{p.character_class or "—"}; Roles: {p.roles or "—"}; Power: {p.power if p.power is not None else "—"}; Guild: {p.guild or "—"}; Server: {p.server or "—"}', allowed_mentions=discord.AllowedMentions.none())


class TournamentCommands(Group):
    def __init__(self, service):
        super().__init__(name='tournament', description='Manage tournaments')
        self.service = service
        self.settings = SettingsService(service.repo)

    @app_commands.command(name='list', description='List tournaments')
    async def list_tournaments(self, interaction: discord.Interaction):
        tournaments = self.service.list(interaction.guild_id)
        await interaction.response.send_message('\n'.join(f'**{t.name}** — {t.team_size} players, {t.status}' + (f', deadline {t.deadline}' if t.deadline else '') for t in tournaments) or 'No tournaments yet.')


class QueueCommands(Group):
    def __init__(self, service):
        super().__init__(name='queue', description='Find a team')
        self.service = service
        self.settings = SettingsService(service.repo)

    @app_commands.command(name='join', description='Join a tournament queue')
    @app_commands.describe(player='Another player (bot admins only)')
    async def join(self, interaction: discord.Interaction, tournament: str, player: discord.Member = None):
        target = player or interaction.user
        is_admin = target.id != interaction.user.id and await admin(interaction)
        if getattr(target, 'bot', False):
            raise DomainError('Bots cannot join queues.')
        self.service.join_queue(interaction.guild_id, tournament, target.id, actor_id=interaction.user.id, is_admin=is_admin)
        await interaction.response.send_message(f'{target.mention} joined the queue.')

    @app_commands.command(name='leave', description='Leave a tournament queue')
    @app_commands.describe(player='Another player (bot admins only)')
    async def leave(self, interaction: discord.Interaction, tournament: str, player: discord.Member = None):
        target = player or interaction.user
        is_admin = target.id != interaction.user.id and await admin(interaction)
        self.service.leave_queue(interaction.guild_id, tournament, target.id, actor_id=interaction.user.id, is_admin=is_admin)
        message = 'You left the queue.' if target.id == interaction.user.id else f'{target.mention} was removed from the queue.'
        await interaction.response.send_message(message, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name='list', description='List queued players')
    async def list_queue(self, interaction: discord.Interaction, tournament: str):
        players = self.service.list_queue(interaction.guild_id, tournament)
        icons = self.settings.icons(interaction.guild_id)
        lines = [f'{player_name(p["player_id"], interaction.guild, p["game_name"])}; {class_icon(p["character_class"], icons, interaction.guild)}{p["character_class"] or "—"}; {p["roles"] or "—"}; power {p["power"] if p["power"] is not None else "—"}; guild {p["guild"] or "—"}; server {p["server"] or "—"}' for p in players]
        await interaction.response.send_message('\n'.join(lines) or 'The queue is empty.', allowed_mentions=discord.AllowedMentions.none())


class TeamCommands(Group):
    def __init__(self, service):
        super().__init__(name='team', description='Manage tournament teams')
        self.service = service
        self.settings = SettingsService(service.repo)

    @app_commands.command(name='create', description='Create a team')
    @app_commands.describe(player='Team captain (bot admins only when another player)')
    async def create(self, interaction: discord.Interaction, tournament: str, name: str, player: discord.Member = None):
        target = player or interaction.user
        is_admin = target.id != interaction.user.id and await admin(interaction)
        if getattr(target, 'bot', False):
            raise DomainError('Bots cannot join teams.')
        self.service.create_team(interaction.guild_id, tournament, name, target.id, actor_id=interaction.user.id, is_admin=is_admin)
        if target.id == interaction.user.id:
            message = f'{target.mention} created team **{discord.utils.escape_markdown(name)}**.'
        else:
            message = f'Team **{discord.utils.escape_markdown(name)}** was created with {target.mention} as captain.'
        await interaction.response.send_message(message)

    @app_commands.command(name='add', description='Add a player to your team')
    async def add(self, interaction: discord.Interaction, tournament: str, player: discord.Member, team: str = None):
        is_admin = await admin(interaction)
        if team and not is_admin:
            raise DomainError('Only bot admins can specify a team.')
        if player.bot:
            raise DomainError('Bots cannot join teams.')
        result = self.service.add_player(interaction.guild_id, tournament, interaction.user.id, player.id, is_admin, team)
        await interaction.response.send_message(f'{player.mention} was added to **{discord.utils.escape_markdown(result.name)}**. Use `/team leave` to leave.')

    @app_commands.command(name='remove', description='Remove a player from a team')
    async def remove(self, interaction: discord.Interaction, tournament: str, player: discord.Member, team: str = None):
        is_admin = await admin(interaction)
        if team and not is_admin:
            raise DomainError('Only bot admins can specify a team.')
        self.service.remove_player(interaction.guild_id, tournament, interaction.user.id, player.id, is_admin, team)
        await interaction.response.send_message(f'{player.mention} was removed from the team.')

    @app_commands.command(name='leave', description='Leave your team')
    async def leave(self, interaction: discord.Interaction, tournament: str):
        self.service.remove_player(interaction.guild_id, tournament, interaction.user.id, interaction.user.id, leave=True)
        await interaction.response.send_message('You left your team.', ephemeral=True)

    @app_commands.command(name='list', description='List teams and rosters')
    async def list_teams(self, interaction: discord.Interaction, tournament: str):
        server_id = await context_server_id(interaction)
        guild = interaction.guild or interaction.client.get_guild(server_id)
        teams = self.service.list_teams(server_id, tournament)
        players = PlayerService(self.service.repo)
        roster = {pid: players.get_player(server_id, pid) for team in teams for pid in team.players}
        await interaction.response.send_message(team_lines(teams, roster, self.settings.icons(server_id), guild), allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name='captain', description='Assign a team captain (bot admin only)')
    async def captain(self, interaction: discord.Interaction, tournament: str, team: str, player: discord.Member):
        await require_admin(interaction)
        self.service.set_captain(interaction.guild_id, tournament, team, player.id)
        await interaction.response.send_message(f'{player.mention} is now captain of **{discord.utils.escape_markdown(team)}**.')

    @app_commands.command(name='disband', description='Disband a team (bot admin only)')
    async def disband(self, interaction: discord.Interaction, tournament: str, team: str):
        await require_admin(interaction)
        self.service.disband(interaction.guild_id, tournament, team, actor_id=interaction.user.id)
        await interaction.response.send_message(f'Team **{discord.utils.escape_markdown(team)}** disbanded. Former members may join the queue.')


class RouletteCommands(Group):
    def __init__(self, service):
        super().__init__(name='roulette', description='Create random teams')
        self.service = service
        self.settings = SettingsService(service.repo)

    @app_commands.command(name='preview', description='Preview random or balanced teams (bot admin only)')
    async def preview(self, interaction: discord.Interaction, tournament: str, mode: Literal['random', 'balanced'] = 'random'):
        await require_admin(interaction)
        groups, remaining = self.service.preview(interaction.guild_id, tournament, mode)
        queued = {p['player_id']: p for p in self.service.list_queue(interaction.guild_id, tournament)}
        def name(player_id):
            return player_name(player_id, interaction.guild, queued.get(player_id, {}).get('game_name'))
        lines = [f'Team {i}: {", ".join(name(p) for p in group)} (captain: {name(group[0])})' for i, group in enumerate(groups, 1)]
        if mode == 'balanced':
            if any(player_power(queued[p]['power']) is None for group in groups for p in group):
                lines.append('Warning: some players have missing or invalid power, so power balance is incomplete.')
            if any(not queued[p]['class_role'] for group in groups for p in group):
                lines.append('Warning: some players have an unknown class role; assign their class with /settings class-role.')
        await interaction.response.send_message(f'**{mode.title()} preview**\n' + '\n'.join(lines) + f'\nRemaining in queue: {", ".join(name(p) for p in remaining) or "None"}', ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name='confirm', description='Create the previewed teams (bot admin only)')
    async def confirm(self, interaction: discord.Interaction, tournament: str):
        await require_admin(interaction)
        self.service.confirm(interaction.guild_id, tournament)
        await interaction.response.send_message('Roulette teams created!\n' + render_teams(self.service, interaction, self.service.list_teams(interaction.guild_id, tournament)), allowed_mentions=discord.AllowedMentions.none())


class ConfirmView(discord.ui.View):
    def __init__(self, user_id, action, admin_required=False, settings_manager_required=False):
        super().__init__(timeout=120)
        self.user_id, self.action = user_id, action
        self.admin_required = admin_required
        self.settings_manager_required = settings_manager_required

    @discord.ui.button(label='Confirm', style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message('This confirmation belongs to someone else.', ephemeral=True)
        if self.admin_required and not await admin(interaction):
            return await interaction.response.edit_message(content="Bot admin permission is required.", view=None)
        if self.settings_manager_required and not await can_manage_settings(interaction):
            return await interaction.response.edit_message(content='Manage Channel or Bot admin permission is required.', view=None)
        try:
            self.action()
        except (DomainError, ValueError) as error:
            return await interaction.response.edit_message(content=str(error), view=None)
        except Exception:
            log.exception('Confirmation failed')
            return await interaction.response.edit_message(content='Action failed.', view=None)
        self.stop()
        await interaction.response.edit_message(content='Done.', view=None)


class RoleView(discord.ui.View):
    def __init__(self, group, user_id, names, server_id):
        super().__init__(timeout=120)
        self.group, self.user_id, self.server_id = group, user_id, server_id
        select = discord.ui.Select(placeholder='Choose roles', min_values=0, max_values=len(names), options=[discord.SelectOption(label=n, value=n) for n in names])
        select.callback = self.save
        self.add_item(select)

    async def save(self, interaction):
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message('This menu belongs to someone else.', ephemeral=True)
        try:
            server_id = await context_server_id(interaction)
            if server_id != self.server_id:
                raise DomainError('Selected server changed. Open the menu again.')
        except DomainError as error:
            return await interaction.response.edit_message(content=str(error), view=None)
        names = self.group.settings.names(server_id, 'role')
        selected = self.children[0].values
        if any(v not in names for v in selected):
            return await interaction.response.edit_message(content='Roles changed. Open the menu again.', view=None)
        player = self.group.service.get_player(server_id, self.user_id) or Player(self.user_id)
        player.roles = ', '.join(selected)
        self.group.service.set_player(server_id, player)
        self.stop()
        await interaction.response.edit_message(content='Roles saved.', view=None)


class SettingsCommands(Group):
    def __init__(self, service):
        super().__init__(name='settings', description='Manage bot settings')
        self.service = service
        self.settings = service

    @app_commands.command(name='list', description='List configured definitions')
    async def list_definitions(self, interaction: discord.Interaction, kind: str):
        await require_settings_manager(interaction)
        if kind == 'class':
            classes = self.settings.class_roles(interaction.guild_id)
            icons = self.settings.icons(interaction.guild_id)
            lines = []
            for name, role in classes.items():
                icon_name = icons.get(name.casefold())
                icon = class_icon(name, icons, interaction.guild)
                display_icon = icon.strip() if icon else (f'[icon unavailable: {icon_name}]' if icon_name else '[no icon]')
                lines.append(f'{display_icon} {name} ({role or "unassigned"})')
            result = '\n'.join(lines)
        else:
            result = ', '.join(self.settings.names(interaction.guild_id, kind))
        await interaction.response.send_message(result or 'No definitions.', ephemeral=True)

    @app_commands.command(name='add', description='Add a definition or tournament pool')
    async def add(self, interaction: discord.Interaction, kind: str, name: str, team_size: int = None, class_role: Literal['Healer', 'Fighter', 'Tank', 'Mage'] = None, class_icon: str = None):
        await require_settings_manager(interaction)
        if class_icon is not None and kind != 'class':
            raise DomainError('Class icon is only used when adding a class.')
        icon_name = resolve_class_icon(interaction, class_icon) if class_icon is not None else None
        self.settings.add(interaction.guild_id, kind, name, team_size, actor_id=interaction.user.id, class_role_name=class_role, class_icon_name=icon_name)
        await interaction.response.send_message('Definition added.', ephemeral=True)

    @app_commands.command(name='class-role', description='Assign a class role to an existing class')
    async def class_role(self, interaction: discord.Interaction, character_class: str, class_role: Literal['Healer', 'Fighter', 'Tank', 'Mage']):
        await require_settings_manager(interaction)
        self.settings.set_class_role(interaction.guild_id, character_class, class_role, actor_id=interaction.user.id)
        await interaction.response.send_message('Class role saved.', ephemeral=True)

    @app_commands.command(name='rename', description='Rename a definition')
    async def rename(self, interaction: discord.Interaction, kind: str, name: str, new_name: str):
        await require_settings_manager(interaction)
        if not new_name.strip() or len(new_name.strip()) > 100: raise DomainError('Provide a name of 1–100 characters.')
        try:
            self.settings.change(interaction.guild_id, kind, name, new_name.strip(), actor_id=interaction.user.id)
        except __import__('sqlite3').IntegrityError:
            raise DomainError('That definition already exists.')
        await interaction.response.send_message('Definition renamed.', ephemeral=True)

    @app_commands.command(name='remove', description='Remove an unused definition')
    async def remove(self, interaction: discord.Interaction, kind: str, name: str):
        await require_settings_manager(interaction)
        self.settings.change(interaction.guild_id, kind, name, actor_id=interaction.user.id)
        await interaction.response.send_message('Definition removed.', ephemeral=True)

    @app_commands.command(name='bot-admin-role', description='Set or clear the Discord role for bot admins')
    async def bot_admin_role(self, interaction: discord.Interaction, role: discord.Role = None):
        await require_settings_manager(interaction)
        if role and role.is_default():
            raise DomainError('The @everyone role cannot be the bot admin role.')
        with self.service.repo.transaction() as db:
            if role:
                db.execute('INSERT OR REPLACE INTO bot_admin_roles(server_id, role_id) VALUES(?,?)', (interaction.guild_id, role.id))
            else:
                db.execute('DELETE FROM bot_admin_roles WHERE server_id=?', (interaction.guild_id,))
            db.execute('INSERT INTO audit_events(event_type,actor_id,server_id) VALUES(?,?,?)', ('settings_update', interaction.user.id, interaction.guild_id))
        await interaction.response.send_message(f'Bot admin role set to {role.mention}.' if role else 'Bot admin role cleared.', ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name='class-icon', description='Set a class icon using a server emoji or its name')
    async def class_icon(self, interaction: discord.Interaction, character_class: str, emoji: str):
        await require_settings_manager(interaction)
        icon_name = resolve_class_icon(interaction, emoji)
        self.settings.set_icon(interaction.guild_id, character_class, icon_name, actor_id=interaction.user.id)
        await interaction.response.send_message('Class icon saved.', ephemeral=True)

    @app_commands.command(name='team-size', description='Change a tournament pool team size')
    async def team_size(self, interaction: discord.Interaction, tournament: str, size: int):
        await require_settings_manager(interaction)
        self.settings.set_team_size(interaction.guild_id, tournament, size, actor_id=interaction.user.id)
        await interaction.response.send_message('Team size updated.', ephemeral=True)

    @app_commands.command(name='nuke', description='Remove a definition and its references')
    async def nuke(self, interaction: discord.Interaction, kind: str, name: str):
        await require_settings_manager(interaction)
        await interaction.response.send_message(f'Permanently remove {kind} {discord.utils.escape_mentions(name)} and its references? Tournament teams and queues will be deleted.', view=ConfirmView(interaction.user.id, lambda: self.settings.change(interaction.guild_id, kind, name, nuke=True, actor_id=interaction.user.id), settings_manager_required=True), ephemeral=True)


async def definition_choices(interaction, kind, current):
    if kind not in SettingsService.KINDS:
        return []
    try:
        server_id = await context_server_id(interaction)
        names = SettingsService(interaction.client.repo).names(server_id, kind)
        choices = [app_commands.Choice(name=n, value=n) for n in names if current.casefold() in n.casefold()][:25]
    except Exception:
        log.exception('Autocomplete failed kind=%s server_id=%s', kind, interaction.guild_id)
        return []
    log.debug('Autocomplete kind=%s server_id=%s definitions=%d returned=%d', kind, interaction.guild_id, len(names), len(choices))
    return choices


async def tournament_autocomplete(interaction: discord.Interaction, current: str):
    return await definition_choices(interaction, 'tournament', current)


async def kind_autocomplete(interaction: discord.Interaction, current: str):
    return [app_commands.Choice(name=n, value=n) for n in SettingsService.KINDS if current.casefold() in n][:25]


async def definition_autocomplete(interaction: discord.Interaction, current: str):
    return await definition_choices(interaction, getattr(interaction.namespace, 'kind', None), current)


def profile_choices(kind):
    async def choices(interaction: discord.Interaction, current: str):
        return await definition_choices(interaction, kind, current)
    return choices


for command in (QueueCommands.join, QueueCommands.leave, QueueCommands.list_queue, TeamCommands.create, TeamCommands.add, TeamCommands.remove, TeamCommands.leave, TeamCommands.list_teams, TeamCommands.captain, TeamCommands.disband, RouletteCommands.preview, RouletteCommands.confirm):
    command.autocomplete('tournament')(tournament_autocomplete)
for param, kind in [('character_class', 'class'), ('game_guild', 'guild'), ('game_server', 'server')]:
    ProfileCommands.set_profile.autocomplete(param)(profile_choices(kind))
for command in (SettingsCommands.list_definitions, SettingsCommands.add, SettingsCommands.rename, SettingsCommands.remove, SettingsCommands.nuke):
    command.autocomplete('kind')(kind_autocomplete)
for command in (SettingsCommands.rename, SettingsCommands.remove, SettingsCommands.nuke):
    command.autocomplete('name')(definition_autocomplete)

SettingsCommands.team_size.autocomplete('tournament')(tournament_autocomplete)


class TestCommands(Group):
    def __init__(self, service):
        super().__init__(name='test', description='Load test fixtures (bot admin only)')
        self.service = service
        self.settings = SettingsService(service.repo)

    @app_commands.command(name='load_fixtures', description='Load sample player profiles')
    async def load_fixtures(self, interaction: discord.Interaction):
        await require_admin(interaction)
        self.service.load(interaction.guild_id)
        await interaction.response.send_message('Sample profiles loaded. Use /test add_player to add them to your team.', ephemeral=True)

    @app_commands.command(name='load_team_fixtures', description='Load sample profiles and teams')
    async def load_team_fixtures(self, interaction: discord.Interaction):
        await require_admin(interaction)
        self.service.load(interaction.guild_id, teams=True)
        await interaction.response.send_message('Loaded teams into Fixture Pool. Use /team list to view them.', ephemeral=True)

    @app_commands.command(name='add_player', description='Add a sample player to a team')
    async def add_player(self, interaction: discord.Interaction, tournament: str, player: str, team: str):
        await require_admin(interaction)
        index = next((i for i, entry in enumerate(FIXTURES) if entry[0].casefold() == player.casefold()), None)
        if index is None: raise DomainError('Unknown fixture player.')
        if not PlayerService(self.service.repo).get_player(interaction.guild_id, -10001-index): raise DomainError('Load fixtures first.')
        TeamService(self.service.repo).add_player(interaction.guild_id, tournament, interaction.user.id, -10001-index, True, team)
        await interaction.response.send_message('Fixture player added.', ephemeral=True)

    @app_commands.command(name='test_read_out', description='Preview hardcoded sample teams without saving')
    async def test_read_out(self, interaction: discord.Interaction):
        await require_admin(interaction)
        from .models import Team
        roster = {-10001-i: Player(-10001-i, name, cls, power=power) for i, (name, cls, power) in enumerate(FIXTURES)}
        teams = [Team(i, 0, f'Team {chr(65+i)}', None, 4, [-10001-j for j in range(i*4, i*4+4)]) for i in range(3)]
        await interaction.response.send_message(team_lines(teams, roster, self.settings.icons(interaction.guild_id), interaction.guild), allowed_mentions=discord.AllowedMentions.none())

TestCommands.add_player.autocomplete('tournament')(tournament_autocomplete)
SettingsCommands.class_icon.autocomplete('character_class')(profile_choices('class'))
SettingsCommands.class_role.autocomplete('character_class')(profile_choices('class'))
