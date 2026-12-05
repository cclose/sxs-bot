import tempfile
import unittest
from pathlib import Path
from tournament_bot.models import DomainError, Player
from tournament_bot.repository import Repository
from tournament_bot.services import PlayerService, SettingsService, TeamService

class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Repository(str(Path(self.tmp.name) / 'db'))
        self.settings = SettingsService(self.repo)
        self.settings.seed(1)
        self.teams = TeamService(self.repo)

    def test_seed_isolation_and_nuke(self):
        self.assertEqual(set(self.settings.names(1, 'tournament')), {'4v4', 'Nexus'})
        self.settings.add(1, 'guild', 'Eclipse')
        self.assertEqual(self.settings.names(2, 'guild'), [])
        players = PlayerService(self.repo)
        players.set_player(1, Player(5, guild='Eclipse', power='2.5M'))
        with self.assertRaises(DomainError): self.settings.change(1, 'guild', 'Eclipse')
        self.settings.change(1, 'guild', 'Eclipse', nuke=True)
        self.assertEqual(players.get_player(1, 5).guild, '')
        with self.assertRaises(DomainError): players.set_player(1, Player(5, power='oops'))

    def test_delete_profile_removes_participation(self):
        self.teams.create_team(1, '4v4', 'A', 5)
        self.teams.join_queue(1, 'Nexus', 5)
        PlayerService(self.repo).set_player(1, Player(5, 'test'))
        self.settings.delete_profile(1, 5)
        self.assertIsNone(PlayerService(self.repo).get_player(1, 5))
        self.assertEqual(self.teams.list_queue(1, 'Nexus'), [])
        self.assertEqual(self.teams.list_teams(1, '4v4')[0].players, [])
        self.assertIsNone(self.teams.list_teams(1, '4v4')[0].captain_id)
