import asyncio
import csv
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from tournament_bot.audit import AuditService
from tournament_bot.balancing import balance_teams, player_power
from tournament_bot.dm import selected_server
from tournament_bot.migrations import migrate
from tournament_bot.models import DomainError, Player
from tournament_bot.owner import is_owner
from tournament_bot.power import parse_power
from tournament_bot.repository import Repository
from tournament_bot.services import PlayerService, SettingsService


class NewFeatureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / 'test.sqlite')
        self.repo = Repository(self.path)

    def test_migration_preserves_existing_database_and_is_repeatable(self):
        settings = SettingsService(self.repo)
        settings.seed(1)
        PlayerService(self.repo).set_player(1, Player(42, game_name='example'))
        with self.repo.transaction() as db:
            db.execute('DROP TABLE schema_migrations')
            db.execute('DROP TABLE audit_events')
            db.execute('DROP TABLE user_preferences')
        Repository(self.path)
        Repository(self.path)
        self.assertEqual(PlayerService(self.repo).get_player(1, 42).game_name, 'example')
        self.assertIn('4v4', settings.names(1, 'tournament'))
        with self.repo.read() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM schema_migrations').fetchone()[0], 2)

    def test_migration_failure_rolls_back(self):
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        with patch('tournament_bot.migrations.MIGRATIONS', ((3, ('CREATE TABLE temporary_test (id INTEGER)', 'INVALID SQL')),)):
            with self.assertRaises(sqlite3.OperationalError):
                migrate(db)
        self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='temporary_test'").fetchone())

    def test_power_legacy_and_isolation(self):
        self.assertEqual(str(parse_power('001.50qi')[0]), '1500000000000000000.00')
        self.assertEqual(parse_power('001.50qi')[1], '1.5Qi')
        self.assertIsNone(player_power('legacy'))
        service = PlayerService(self.repo)
        with self.repo.transaction() as db:
            db.execute("INSERT INTO players(server_id,discord_id,power) VALUES(1,1,'legacy')")
        player = service.get_player(1, 1)
        player.game_name = 'changed'
        service.set_player(1, player)
        self.assertEqual(service.get_player(1, 1).power, 'legacy')
        self.assertIsNone(service.get_player(2, 1))
        with self.assertRaises(DomainError):
            service.set_player(2, Player(1, power='bad'))

    def test_balancing_prioritizes_power(self):
        import random
        profiles = {i: ('', set(), player_power(str(power))) for i, power in enumerate([100, 90, 10, 0])}
        teams = balance_teams(list(profiles), profiles, 2, random.Random(4))
        self.assertEqual(sorted(sum(profiles[p][2] for p in group) for group in teams), [100, 100])

    def test_archive_cutoff_and_failed_verification(self):
        service = AuditService(self.repo)
        with self.repo.transaction() as db:
            db.execute("INSERT INTO audit_events(timestamp,event_type) VALUES('2024-01-01T00:00:00.000Z','old')")
            db.execute("INSERT INTO audit_events(timestamp,event_type) VALUES('2025-01-01T00:00:00.000Z','new')")
        with patch('tournament_bot.audit.os.fsync', side_effect=OSError('disk error')):
            with self.assertRaises(OSError):
                service.archive('2025-01-01')
        self.assertEqual(len(service.recent()), 2)
        path, count = service.archive('2025-01-01')
        self.assertEqual(count, 1)
        with path.open() as f:
            self.assertEqual(next(csv.DictReader(f))['event_type'], 'old')
        self.assertEqual([r['event_type'] for r in service.recent()], ['new'])

    def test_owner_requires_single_application_owner(self):
        client = SimpleNamespace(application_info=AsyncMock(return_value=SimpleNamespace(owner=SimpleNamespace(id=1), team=None)))
        self.assertTrue(asyncio.run(is_owner(client, SimpleNamespace(id=1))))
        self.assertFalse(asyncio.run(is_owner(client, SimpleNamespace(id=2))))
        client.application_info.return_value.team = object()
        self.assertFalse(asyncio.run(is_owner(client, SimpleNamespace(id=1))))

    def test_dm_selection_membership(self):
        with self.repo.transaction() as db:
            db.execute('INSERT INTO user_preferences VALUES(1,2)')
        guild = SimpleNamespace(id=2, fetch_member=AsyncMock())
        guild.fetch_member.return_value = SimpleNamespace(id=1, guild=guild)
        client = SimpleNamespace(repo=self.repo, get_guild=lambda _: guild)
        interaction = SimpleNamespace(client=client, user=SimpleNamespace(id=1))
        self.assertEqual(asyncio.run(selected_server(interaction)), guild)
        client.get_guild = lambda _: None
        with self.assertRaises(DomainError):
            asyncio.run(selected_server(interaction))


if __name__ == '__main__':
    unittest.main()
