import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from tournament_bot.main import TournamentBot, bootstrap_sync


class SyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.bot = TournamentBot(self.temp.name + '/db')
        self.bot.is_owner = AsyncMock(return_value=True)
        self.bot.tree.sync = AsyncMock(return_value=[object(), object()])
        self.command = self.bot.tree.get_command('sync')
        self.interaction = SimpleNamespace(
            client=self.bot, guild_id=None, channel=SimpleNamespace(type=discord.ChannelType.private),
            user=SimpleNamespace(id=42), is_user_integration=lambda: True,
            response=SimpleNamespace(send_message=AsyncMock(), defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )

    async def invoke(self):
        await self.command.callback(self.interaction)

    async def test_registration_context_and_intents(self):
        payload = self.command.to_dict(self.bot.tree)
        self.assertEqual(payload['contexts'], [1])
        self.assertEqual(payload['integration_types'], [1])
        self.assertFalse(self.bot.intents.message_content)
        self.assertFalse(self.bot.intents.members)
        self.assertFalse(self.bot.intents.presences)

    async def test_owner_syncs_globally_and_records_event(self):
        await self.invoke()
        self.bot.is_owner.assert_awaited_once_with(self.interaction.user)
        self.bot.tree.sync.assert_awaited_once_with()
        self.assertIn('2 global commands', self.interaction.followup.send.await_args.args[0])
        with self.bot.repo.read() as db:
            self.assertEqual(db.execute("SELECT actor_id FROM audit_events WHERE event_type='command_sync'").fetchone()[0], 42)

    async def test_unauthorized_and_wrong_context_do_not_sync(self):
        self.bot.is_owner.return_value = False
        await self.invoke()
        self.bot.tree.sync.assert_not_awaited()
        self.bot.is_owner.reset_mock()
        self.interaction.guild_id = 1
        await self.invoke()
        self.interaction.guild_id = None
        self.interaction.channel.type = discord.ChannelType.group
        await self.invoke()
        self.interaction.channel.type = discord.ChannelType.private
        self.interaction.is_user_integration = lambda: False
        await self.invoke()
        self.bot.is_owner.assert_not_awaited()
        self.bot.tree.sync.assert_not_awaited()

    async def test_errors_reported_and_not_audited(self):
        self.bot.tree.sync.side_effect = RuntimeError('Discord unavailable')
        with self.assertLogs('tournament_bot.registration', level='ERROR'):
            await self.invoke()
        self.assertIn('Discord unavailable', self.interaction.followup.send.await_args.args[0])
        with self.bot.repo.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM audit_events WHERE event_type='command_sync'").fetchone()[0], 0)

    async def test_lifecycle_does_not_sync(self):
        await self.bot.setup_hook()
        self.bot._connection.user = SimpleNamespace(id=5)
        await self.bot.on_ready()
        await self.bot.on_guild_join(SimpleNamespace(id=1, name='test'))
        self.bot.tree.sync.assert_not_awaited()

    async def test_bootstrap_sync(self):
        class BootstrapBot:
            repo = self.bot.repo
            tree = self.bot.tree
            login = AsyncMock()
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
        bootstrap = BootstrapBot()
        await bootstrap_sync(bootstrap, 'token')
        bootstrap.login.assert_awaited_once_with('token')
        bootstrap.tree.sync.assert_awaited_once_with()

class OwnerTextSyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from unittest.mock import MagicMock
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.bot = TournamentBot(self.temp.name + '/db')
        self.bot.application_info = AsyncMock(return_value=SimpleNamespace(team=None, owner=SimpleNamespace(id=42)))
        self.bot.tree.sync = AsyncMock(return_value=[object(), object()])
        self.channel = MagicMock(spec=discord.DMChannel)
        self.channel.send = AsyncMock()
        self.message = SimpleNamespace(channel=self.channel, author=SimpleNamespace(id=42, bot=False), content='!owner sync')

    async def test_owner_syncs_and_audits(self):
        from tournament_bot.owner import handle_owner
        await handle_owner(self.bot, self.message)
        self.bot.application_info.assert_awaited_once()
        self.bot.tree.sync.assert_awaited_once_with()
        self.assertIn('2 global commands', self.channel.send.await_args.args[0])
        with self.bot.repo.read() as db:
            self.assertEqual(db.execute("SELECT actor_id FROM audit_events WHERE event_type='command_sync'").fetchone()[0], 42)

    async def test_owner_list_and_server_settings(self):
        from tournament_bot.owner import handle_owner
        from tournament_bot.services import SettingsService
        self.bot._connection._guilds[123] = SimpleNamespace(id=123, name='Example')
        SettingsService(self.bot.repo).add(123, 'guild', 'Example Guild')
        SettingsService(self.bot.repo).add(456, 'guild', 'Other Guild')
        self.message.content = '!owner list'
        await handle_owner(self.bot, self.message)
        self.assertIn('!owner settings <server_id>', self.channel.send.await_args.args[0])
        self.message.content = '!owner settings 123'
        await handle_owner(self.bot, self.message)
        output = self.channel.send.await_args.args[0]
        self.assertIn('Classes: ', output)
        self.assertIn('Example Guild', output)
        self.assertIn('SxS_Tank', output)
        self.assertNotIn('Other Guild', output)
        self.message.content = '!owner settings 456'
        await handle_owner(self.bot, self.message)
        self.assertIn('not in that server', self.channel.send.await_args.args[0])

    async def test_owner_status_reports_version_and_uptime(self):
        from tournament_bot.owner import handle_owner
        self.bot.build_version = '0.3.2'
        self.bot.started_monotonic = 100
        self.message.content = '!owner status'
        with patch('tournament_bot.owner.time.monotonic', return_value=90161):
            await handle_owner(self.bot, self.message)
        output = self.channel.send.await_args.args[0]
        self.assertIn('Version: 0.3.2', output)
        self.assertIn('Uptime: 1 day, 1:01:01', output)
        self.assertIn('0 servers', output)
        self.channel.send.reset_mock()
        self.message.author.id = 43
        await handle_owner(self.bot, self.message)
        self.channel.send.assert_not_awaited()

    async def test_other_users_and_non_private_contexts_are_ignored(self):
        from tournament_bot.owner import handle_owner
        self.message.author.id = 43
        await handle_owner(self.bot, self.message)
        self.message.author.id = 42
        self.message.channel = SimpleNamespace(send=AsyncMock())
        await handle_owner(self.bot, self.message)
        self.bot.tree.sync.assert_not_awaited()

    async def test_sync_failure_is_reported_without_audit(self):
        from tournament_bot.owner import handle_owner
        self.bot.tree.sync.side_effect = RuntimeError('Discord unavailable')
        with self.assertLogs('tournament_bot.owner', level='ERROR'):
            await handle_owner(self.bot, self.message)
        self.assertIn('Discord unavailable', self.channel.send.await_args.args[0])
        with self.bot.repo.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM audit_events WHERE event_type='command_sync'").fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
