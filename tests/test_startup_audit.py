import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tournament_bot.audit import AuditService
from tournament_bot.main import TournamentBot


class StartupAuditTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = self.temp.name + '/db'
        self.bot = TournamentBot(self.path)
        self.bot._connection.user = SimpleNamespace(id=5)
        self.bot._connection._guilds = {
            1: SimpleNamespace(id=1, name='First'),
            2: SimpleNamespace(id=2, name='Second'),
        }

    def events(self):
        with self.bot.repo.read() as db:
            return [(r['event_type'], r['server_id']) for r in db.execute('SELECT * FROM audit_events ORDER BY id')]

    async def test_startup_and_existing_servers_once_per_process(self):
        await self.bot.on_ready()
        await self.bot.on_ready()  # A reconnect is not a new boot.
        self.assertEqual(self.events(), [('bot_startup', None), ('server_present', 1), ('server_present', 2)])
        restarted = TournamentBot(self.path)
        restarted._connection.user = SimpleNamespace(id=5)
        restarted._connection._guilds = {1: SimpleNamespace(id=1, name='First')}
        await restarted.on_ready()
        self.assertEqual(self.events()[-2:], [('bot_startup', None), ('server_present', 1)])

    async def test_join_is_distinct_from_startup_presence(self):
        await self.bot.on_ready()
        await self.bot.on_guild_join(SimpleNamespace(id=3, name='New'))
        self.assertEqual(self.events()[-1], ('server_join', 3))

    async def test_failed_startup_audit_retries_without_partial_rows(self):
        with patch.object(AuditService, 'record_startup', side_effect=RuntimeError('database unavailable')):
            with self.assertRaises(RuntimeError):
                await self.bot.on_ready()
        self.assertFalse(self.bot.startup_audited)
        self.assertEqual(self.events(), [])
        await self.bot.on_ready()
        self.assertEqual(len(self.events()), 3)


if __name__ == '__main__':
    unittest.main()
