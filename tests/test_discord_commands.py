import copy
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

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
        guild_id=server_id, user=SimpleNamespace(id=10, roles=[], guild_permissions=discord.Permissions(administrator=administrator)),
        permissions=discord.Permissions(manage_channels=manager, administrator=administrator, manage_roles=manage_roles),
        response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock(), autocomplete=AsyncMock(), is_done=lambda: False),
    )


class CommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bot = TournamentBot(self.tmp.name + '/db')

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
        self.assertTrue(can_manage_settings(allowed))
        self.assertTrue(admin(allowed))
        await cmd.callback(cmd.binding, allowed, 'guild', 'Eclipse', None)
        self.assertIn('Eclipse', SettingsService(self.bot.repo).names(1, 'guild'))
        for ctx in [interaction(), interaction(manage_roles=True), interaction(server_id=None, manager=True)]:
            ctx.client = self.bot
            with self.assertRaises(DomainError):
                require_settings_manager(ctx)
        self.assertTrue(can_manage_settings(interaction(administrator=True)))

    async def test_nuke_rechecks_permission_at_confirmation(self):
        action = AsyncMock()  # Should never be called, even synchronously.
        view = ConfirmView(10, action, settings_manager_required=True)
        ctx = interaction(manager=False)
        ctx.client = self.bot
        await view.confirm.callback(ctx)
        action.assert_not_called()
        ctx.response.edit_message.assert_awaited_once()

    async def test_bot_admin_role_is_scoped_and_can_be_revoked(self):
        cmd = self.bot.tree.get_command('settings').get_command('bot-admin-role')
        manager = interaction(manager=True)
        role = SimpleNamespace(id=42, mention='<@&42>', is_default=lambda: False)
        await cmd.callback(cmd.binding, manager, role)
        member = interaction()
        member.client = self.bot
        member.user.roles = [role]
        self.assertTrue(admin(member))
        member.guild_id = 2
        self.assertFalse(admin(member))
        member.guild_id = 1
        await cmd.callback(cmd.binding, manager, None)
        self.assertFalse(admin(member))
        with self.assertRaises(DomainError):
            await cmd.callback(cmd.binding, manager, SimpleNamespace(is_default=lambda: True))
