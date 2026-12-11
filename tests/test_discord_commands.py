import copy
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
from discord import app_commands

from tournament_bot.commands import ConfirmView, admin
from tournament_bot.main import TournamentBot
from tournament_bot.models import DomainError
from tournament_bot.permissions import can_manage_settings, require_settings_manager
from tournament_bot.registration import remove_duplicates, sync_and_verify
from tournament_bot.services import SettingsService


def interaction(server_id=1, manager=False, administrator=False, manage_roles=False):
    return SimpleNamespace(
        client=None, guild_id=server_id, user=SimpleNamespace(id=10, roles=[], guild_permissions=discord.Permissions(administrator=administrator)),
        permissions=discord.Permissions(manage_channels=manager, administrator=administrator, manage_roles=manage_roles),
        response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock(), autocomplete=AsyncMock(), is_done=lambda: False),
    )


class CommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bot = TournamentBot(self.tmp.name + '/db')
        self.bot.application_info = AsyncMock(return_value=SimpleNamespace(team=None, owner=SimpleNamespace(id=999)))

    async def test_admin_can_manage_queue_and_create_team_for_player(self):
        from tournament_bot.services import TeamService
        SettingsService(self.bot.repo).seed(1)
        queue = self.bot.tree.get_command('queue')
        team = self.bot.tree.get_command('team')
        player = SimpleNamespace(id=11, mention='<@11>', bot=False)
        ctx = interaction(manager=True)
        ctx.client = self.bot
        for command in (queue.get_command('join'), queue.get_command('leave'), team.get_command('create')):
            option = next(p for p in command.to_dict(self.bot.tree)['options'] if p['name'] == 'player')
            self.assertFalse(option.get('required', False))
        join = queue.get_command('join')
        leave = queue.get_command('leave')
        create = team.get_command('create')
        denied = interaction()
        denied.client = self.bot
        with self.assertRaisesRegex(DomainError, 'bot admin'):
            await join.callback(join.binding, denied, '4v4', player)
        await join.callback(join.binding, ctx, '4v4', player)
        with self.assertRaisesRegex(DomainError, 'bot admin'):
            await leave.callback(leave.binding, denied, '4v4', player)
        await leave.callback(leave.binding, ctx, '4v4', player)
        await join.callback(join.binding, ctx, '4v4', player)
        with self.assertRaisesRegex(DomainError, 'bot admin'):
            await create.callback(create.binding, denied, '4v4', 'Example', player)
        await create.callback(create.binding, ctx, '4v4', 'Example', player)
        teams = TeamService(self.bot.repo)
        self.assertEqual(teams.list_teams(1, '4v4')[0].captain_id, 11)
        self.assertEqual(teams.list_queue(1, '4v4'), [])
        add = team.get_command('add')
        remove = team.get_command('remove')
        captain = team.get_command('captain')
        other = SimpleNamespace(id=12, mention='<@12>', bot=False)
        with self.assertRaisesRegex(DomainError, 'Only bot admins'):
            await add.callback(add.binding, denied, '4v4', other, 'Example')
        await add.callback(add.binding, ctx, '4v4', other, 'Example')
        with self.assertRaisesRegex(DomainError, 'bot admin'):
            await captain.callback(captain.binding, denied, '4v4', 'Example', other)
        await captain.callback(captain.binding, ctx, '4v4', 'Example', other)
        await remove.callback(remove.binding, ctx, '4v4', player, 'Example')
        self.assertEqual(teams.list_teams(1, '4v4')[0].captain_id, 12)
        self.assertEqual(teams.list_teams(1, '4v4')[0].players, [12])
        with self.assertRaisesRegex(DomainError, 'Bots'):
            await join.callback(join.binding, ctx, '4v4', SimpleNamespace(id=12, bot=True))

    async def test_guide_matches_server_and_dm_contexts(self):
        guide = self.bot.tree.get_command('guide')
        server = interaction()
        await guide.callback(server)
        server_text = server.response.send_message.await_args.args[0]
        self.assertIn('/queue join', server_text)
        self.assertIn('/roulette preview', server_text)
        self.assertNotIn('/preferences server', server_text)
        self.assertTrue(server.response.send_message.await_args.kwargs['ephemeral'])
        dm = interaction(server_id=None)
        await guide.callback(dm)
        dm_text = dm.response.send_message.await_args.args[0]
        self.assertIn('/preferences server', dm_text)
        self.assertIn('/profiles list', dm_text)
        self.assertIn('/team list', dm_text)
        self.assertNotIn('/queue join', dm_text)
        self.assertTrue(dm.response.send_message.await_args.kwargs['ephemeral'])

    async def test_class_icons_in_queue_and_profile_including_dm(self):
        from tournament_bot.models import Player
        from tournament_bot.services import PlayerService, TeamService
        settings = SettingsService(self.bot.repo)
        settings.seed(1)
        PlayerService(self.bot.repo).set_player(1, Player(10, game_name='Hero', character_class='Knight'))
        TeamService(self.bot.repo).join_queue(1, '4v4', 10)
        class Emoji:
            name = 'SxS_Tank'
            def __str__(self): return '<:SxS_Tank:123>'
        guild = SimpleNamespace(id=1, emojis=[Emoji()])
        ctx = interaction()
        ctx.guild = guild
        ctx.user.display_name = 'Hero'
        queue = self.bot.tree.get_command('queue').get_command('list')
        await queue.callback(queue.binding, ctx, '4v4')
        self.assertIn('<:SxS_Tank:123> Knight', ctx.response.send_message.await_args.args[0])
        show = self.bot.tree.get_command('profile').get_command('show')
        await show.callback(show.binding, ctx)
        self.assertIn('<:SxS_Tank:123> Knight', ctx.response.send_message.await_args.args[0])
        ctx.guild_id = None
        with patch('tournament_bot.dm.selected_server', new=AsyncMock(return_value=guild)):
            await show.callback(show.binding, ctx)
        self.assertIn('<:SxS_Tank:123> Knight', ctx.response.send_message.await_args.args[0])
        guild.emojis = []
        ctx.guild_id = 1
        await show.callback(show.binding, ctx)
        self.assertIn('Class: Knight', ctx.response.send_message.await_args.args[0])
        await queue.callback(queue.binding, ctx, '4v4')
        self.assertIn('; Knight;', ctx.response.send_message.await_args.args[0])

    async def test_publish_all_subcommands_and_autocomplete(self):
        # Parse an API-shaped response through discord.py, to test both ends of
        # verification rather than comparing the same hand-built dictionaries.
        remote = []
        for i, command in enumerate(self.bot.tree.get_commands()):
            data = command.to_dict(self.bot.tree)
            data.update(id=str(i+1), application_id='123', version='1')
            remote.append(app_commands.AppCommand(data=data, state=self.bot._connection))
        self.bot.tree.sync = AsyncMock()
        self.bot.tree.fetch_commands = AsyncMock(return_value=remote)
        await sync_and_verify(self.bot.tree)
        self.bot.tree.sync.assert_awaited_once_with(guild=None)
        self.assertIn('guide', [c.name for c in remote])
        roulette = next(c for c in remote if c.name == 'roulette')
        preview = next(c for c in roulette.options if c.name == 'preview')
        mode = next(p for p in preview.options if p.name == 'mode')
        self.assertEqual([c.value for c in mode.choices], ['random', 'balanced'])
        settings = next(c for c in remote if c.name == 'settings')
        add = next(c for c in settings.options if c.name == 'add')
        class_role = next(p for p in add.options if p.name == 'class_role')
        self.assertEqual([c.value for c in class_role.choices], ['Healer', 'Fighter', 'Tank', 'Mage'])
        icon = next(p for p in add.options if p.name == 'class_icon')
        self.assertFalse(icon.required)
        assign = next(c for c in settings.options if c.name == 'class-role')
        role_option = next(p for p in assign.options if p.name == 'class_role')
        self.assertTrue(role_option.required)
        self.assertEqual([c.value for c in role_option.choices], ['Healer', 'Fighter', 'Tank', 'Mage'])

    async def test_add_class_requires_role_and_offers_existing_class_assignment(self):
        ctx = interaction(manager=True)
        add = self.bot.tree.get_command('settings').get_command('add')
        with self.assertRaisesRegex(DomainError, 'Choose a class role'):
            await add.callback(add.binding, ctx, 'class', 'Custom')
        await add.callback(add.binding, ctx, 'class', 'Custom', class_role='Mage')
        self.assertEqual(SettingsService(self.bot.repo).class_roles(1)['Custom'], 'Mage')
        assign = self.bot.tree.get_command('settings').get_command('class-role')
        await assign.callback(assign.binding, ctx, 'Custom', 'Healer')
        self.assertEqual(SettingsService(self.bot.repo).class_roles(1)['Custom'], 'Healer')

    async def test_class_icon_accepts_server_emoji_and_names(self):
        ctx = interaction(manager=True)
        ctx.guild = SimpleNamespace(emojis=[SimpleNamespace(id=123, name='SxS_Healz'),
                                            SimpleNamespace(id=456, name='Animated')])
        command = self.bot.tree.get_command('settings').get_command('class-icon')
        for value, expected in [('SxS_Healz', 'SxS_Healz'), (':SxS_Healz:', 'SxS_Healz'),
                                ('<:old_name:123>', 'SxS_Healz'), ('<a:Animated:456>', 'Animated')]:
            with self.subTest(value=value):
                await command.callback(command.binding, ctx, 'Sage', value)
                self.assertEqual(SettingsService(self.bot.repo).icons(1)['sage'], expected)
        for value in ('<:SxS_Healz:999>', '🩹', 'missing'):
            with self.subTest(value=value):
                with self.assertLogs('tournament_bot.commands', level='INFO') as logs:
                    with self.assertRaisesRegex(DomainError, 'custom emoji from this Discord server'):
                        await command.callback(command.binding, ctx, 'Sage', value)
                self.assertNotIn(value, '\n'.join(logs.output))
        self.assertEqual(SettingsService(self.bot.repo).icons(1)['sage'], 'Animated')

    async def test_add_class_with_optional_server_icon(self):
        ctx = interaction(manager=True)
        ctx.guild = SimpleNamespace(emojis=[SimpleNamespace(id=123, name='SxS_Healz')])
        command = self.bot.tree.get_command('settings').get_command('add')
        await command.callback(command.binding, ctx, 'class', 'Prophet', class_role='Healer', class_icon='<:SxS_Healz:123>')
        settings = SettingsService(self.bot.repo)
        self.assertEqual(settings.class_roles(1)['Prophet'], 'Healer')
        self.assertEqual(settings.icons(1)['prophet'], 'SxS_Healz')
        with self.assertRaises(DomainError):
            await command.callback(command.binding, ctx, 'class', 'Invalid', class_role='Mage', class_icon='<:SxS_Healz:999>')
        self.assertNotIn('Invalid', settings.class_roles(1))
        with self.assertRaises(DomainError):
            await command.callback(command.binding, ctx, 'guild', 'Invalid', class_icon='SxS_Healz')

    async def test_class_settings_list_shows_icons_and_missing_icons(self):
        class Emoji:
            name = 'SxS_Healz'
            def __str__(self): return '<:SxS_Healz:123>'
        ctx = interaction(manager=True)
        ctx.guild = SimpleNamespace(emojis=[Emoji()])
        cmd = self.bot.tree.get_command('settings').get_command('list')
        await cmd.callback(cmd.binding, ctx, 'class')
        output = ctx.response.send_message.await_args.args[0]
        self.assertIn('<:SxS_Healz:123> Sage (Healer)', output)
        self.assertIn('[no icon] Paladin (Tank)', output)
        self.assertIn('[icon unavailable: SxS_Tank] Knight (Tank)', output)

    async def test_queue_team_and_roulette_displays_do_not_mention_players(self):
        from tournament_bot.models import Player
        from tournament_bot.services import PlayerService, TeamService
        settings = SettingsService(self.bot.repo)
        settings.seed(1)
        players = PlayerService(self.bot.repo)
        players.set_player(1, Player(10, game_name='Hero', character_class='Knight'))
        teams = TeamService(self.bot.repo)
        for player_id in (10, 11, 12, 13, 14):
            teams.join_queue(1, '4v4', player_id)
        ctx = interaction(manager=True)
        ctx.guild = SimpleNamespace(emojis=[], get_member=lambda pid: SimpleNamespace(display_name='Friend') if pid == 11 else None)
        queue = self.bot.tree.get_command('queue').get_command('list')
        await queue.callback(queue.binding, ctx, '4v4')
        output = ctx.response.send_message.await_args.args[0]
        self.assertIn('Hero;', output)
        self.assertIn('Friend;', output)
        self.assertIn('Player 12;', output)
        self.assertNotIn('<@', output)
        self.assertFalse(ctx.response.send_message.await_args.kwargs['allowed_mentions'].users)
        preview = self.bot.tree.get_command('roulette').get_command('preview')
        await preview.callback(preview.binding, ctx, '4v4', 'random')
        output = ctx.response.send_message.await_args.args[0]
        self.assertIn('Hero', output)
        self.assertNotIn('<@', output)
        self.assertIn('captain:', output)
        teams.confirm(1, '4v4')
        team_list = self.bot.tree.get_command('team').get_command('list')
        await team_list.callback(team_list.binding, ctx, '4v4')
        self.assertNotIn('<@', ctx.response.send_message.await_args.args[0])

    async def test_old_remote_signature_is_rejected(self):
        # All command names match, but the mode option is stale/missing.
        payloads = []
        for i, command in enumerate(self.bot.tree.get_commands()):
            data = copy.deepcopy(command.to_dict(self.bot.tree))
            if data['name'] == 'roulette':
                preview = next(o for o in data['options'] if o['name'] == 'preview')
                preview['options'] = [o for o in preview['options'] if o['name'] != 'mode']
            data.update(id=str(i+1), application_id='123', version='1')
            payloads.append(app_commands.AppCommand(data=data, state=self.bot._connection))
        self.bot.tree.sync = AsyncMock()
        self.bot.tree.fetch_commands = AsyncMock(return_value=payloads)
        with self.assertLogs('tournament_bot.registration', level='ERROR'):
            with self.assertRaisesRegex(RuntimeError, 'verification failed'):
                await sync_and_verify(self.bot.tree)

    async def test_cleanup_only_removes_matching_server_copies(self):
        duplicate = SimpleNamespace(id=100, name='profile', type=discord.AppCommandType.chat_input, delete=AsyncMock())
        other = SimpleNamespace(id=200, name='unrelated', type=discord.AppCommandType.chat_input, delete=AsyncMock())
        self.bot.tree.fetch_commands = AsyncMock(side_effect=[[duplicate, other], [other]])
        await remove_duplicates(self.bot.tree, discord.Object(id=1), [duplicate])
        duplicate.delete.assert_awaited_once()
        other.delete.assert_not_awaited()
        with self.assertRaises(RuntimeError):
            await remove_duplicates(self.bot.tree, discord.Object(id=1), [])

    async def test_tournament_autocomplete_dispatch_and_isolation(self):
        settings = SettingsService(self.bot.repo)
        settings.add(1, 'tournament', 'Private Pool', 4)
        cmd = self.bot.tree.get_command('queue').get_command('join')
        for server_id, expected in [(1, ['4v4', 'Nexus', 'Private Pool']), (2, ['4v4', 'Nexus'])]:
            ctx = interaction(server_id)
            ctx.client = self.bot
            await cmd._invoke_autocomplete(ctx, 'tournament', SimpleNamespace(tournament=''))
            choices = ctx.response.autocomplete.call_args.args[0]
            self.assertEqual([c.value for c in choices], expected)

    async def test_channel_manager_can_update_settings_only_in_allowed_channel(self):
        cmd = self.bot.tree.get_command('settings').get_command('add')
        allowed = interaction(manager=True)
        self.assertTrue(await can_manage_settings(allowed))
        self.assertTrue(await admin(allowed))
        await cmd.callback(cmd.binding, allowed, 'guild', 'Eclipse', None)
        self.assertIn('Eclipse', SettingsService(self.bot.repo).names(1, 'guild'))
        for ctx in [interaction(), interaction(manage_roles=True), interaction(server_id=None, manager=True)]:
            ctx.client = self.bot
            with self.assertRaises(DomainError):
                await require_settings_manager(ctx)
        self.assertTrue(await can_manage_settings(interaction(administrator=True)))

    async def test_nuke_rechecks_permission_at_confirmation(self):
        action = AsyncMock()  # Should never be called, even synchronously.
        view = ConfirmView(10, action, settings_manager_required=True)
        ctx = interaction(manager=False)
        ctx.client = self.bot
        await view.confirm.callback(ctx)
        action.assert_not_called()
        ctx.response.edit_message.assert_awaited_once()

    async def test_application_owner_server_admin_and_confirmation_recheck(self):
        ctx = interaction()
        ctx.client = self.bot
        self.bot.application_info.return_value.owner.id = ctx.user.id
        command = self.bot.tree.get_command('settings').get_command('add')
        await command.callback(command.binding, ctx, 'guild', 'Owner Guild', None)
        self.assertIn('Owner Guild', SettingsService(self.bot.repo).names(1, 'guild'))
        self.assertTrue(await admin(ctx))
        ctx.guild_id = 2
        self.assertTrue(await admin(ctx))
        action = unittest.mock.Mock()
        view = ConfirmView(ctx.user.id, action, settings_manager_required=True)
        self.bot.application_info.return_value.owner.id = 999
        await view.confirm.callback(ctx)
        action.assert_not_called()
        ctx.guild_id = None
        self.bot.application_info.return_value.owner.id = ctx.user.id
        self.assertFalse(await admin(ctx))

    async def test_owner_lookup_failure_does_not_grant_admin(self):
        ctx = interaction()
        ctx.client = self.bot
        response = SimpleNamespace(status=503, reason='Unavailable')
        self.bot.application_info.side_effect = discord.HTTPException(response, 'Unavailable')
        self.assertFalse(await admin(ctx))

    async def test_bot_admin_role_is_scoped_and_can_be_revoked(self):
        cmd = self.bot.tree.get_command('settings').get_command('bot-admin-role')
        manager = interaction(manager=True)
        role = SimpleNamespace(id=42, mention='<@&42>', is_default=lambda: False)
        await cmd.callback(cmd.binding, manager, role)
        member = interaction()
        member.client = self.bot
        member.user.roles = [role]
        self.assertTrue(await admin(member))
        member.guild_id = 2
        self.assertFalse(await admin(member))
        member.guild_id = 1
        await cmd.callback(cmd.binding, manager, None)
        self.assertFalse(await admin(member))
        with self.assertRaises(DomainError):
            await cmd.callback(cmd.binding, manager, SimpleNamespace(is_default=lambda: True))
