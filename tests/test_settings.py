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

    def test_class_role_required_and_survives_rename(self):
        with self.assertRaises(DomainError):
            self.settings.add(1, 'class', 'Custom')
        with self.assertRaises(DomainError):
            self.settings.add(1, 'class', 'Custom', class_role_name='Other')
        self.settings.add(1, 'class', 'Custom', class_role_name='fighter')
        self.settings.change(1, 'class', 'Custom', new_name='Renamed')
        self.assertEqual(self.settings.class_roles(1)['Renamed'], 'Fighter')
        self.assertNotIn('Renamed', self.settings.class_roles(2))
        self.settings.change(1, 'class', 'Renamed')
        self.assertNotIn('Renamed', self.settings.class_roles(1))

    def test_class_role_change_invalidates_only_server_previews(self):
        self.settings.seed(2)
        for server in (1, 2):
            for player in range(4):
                self.teams.join_queue(server, '4v4', player + 1)
            self.teams.preview(server, '4v4', 'balanced')
        self.settings.set_class_role(1, 'Knight', 'Mage', actor_id=123)
        with self.assertRaises(DomainError):
            self.teams.confirm(1, '4v4')
        self.assertEqual(len(self.teams.confirm(2, '4v4')), 1)

    def test_add_class_rolls_back_if_icon_insert_fails(self):
        with self.repo.transaction() as db:
            db.execute("CREATE TRIGGER fail_icon BEFORE INSERT ON class_icons BEGIN SELECT RAISE(ABORT, 'failed'); END")
        with self.assertRaises(DomainError):
            self.settings.add(1, 'class', 'Prophet', class_role_name='Healer', class_icon_name='icon', actor_id=5)
        self.assertNotIn('Prophet', self.settings.class_roles(1))
        with self.repo.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM audit_events WHERE actor_id=5").fetchone()[0], 0)
