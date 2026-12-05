import tempfile
import unittest
from pathlib import Path
from tournament_bot.repository import Repository
from tournament_bot.services import FixtureService, SettingsService, TeamService
from tournament_bot.models import DomainError

class FixtureTests(unittest.TestCase):
    def test_load_and_no_overwrite_pool(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Repository(str(Path(tmp) / 'db'))
            fixture = FixtureService(repo)
            fixture.load(1, True)
            teams = TeamService(repo).list_teams(1, 'Fixture Pool')
            self.assertEqual([len(t.players) for t in teams], [4, 4, 4])
            self.assertEqual(SettingsService(repo).icons(1)['sage'], 'SxS_Healz')
            with self.assertRaises(DomainError): fixture.load(1, True)
