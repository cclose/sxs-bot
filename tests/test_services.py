import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tournament_bot.models import DomainError, Player
from tournament_bot.repository import Repository
from tournament_bot.services import PlayerService, TeamService, TournamentService


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / 'test.sqlite3')
        self.repo = Repository(self.path)
        self.teams = TeamService(self.repo)
        TournamentService(self.repo).create(1, 'Nexus', 2)

    def test_profiles_persist_and_are_server_scoped(self):
        players = PlayerService(self.repo)
        players.set_player(1, Player(3, 'Bunny', 'Sage', 'healer', 2600000))
        self.assertEqual(PlayerService(Repository(self.path)).get_player(1, 3).game_name, 'Bunny')
        self.assertIsNone(players.get_player(2, 3))

    def test_team_queue_and_capacity(self):
        self.teams.join_queue(1, 'Nexus', 1)
        self.teams.join_queue(1, 'Nexus', 2)
        self.teams.create_team(1, 'Nexus', 'A', 1)
        self.teams.add_player(1, 'Nexus', 1, 2)
        self.assertEqual(self.teams.list_queue(1, 'Nexus'), [])
        with self.assertRaises(DomainError):
            self.teams.add_player(1, 'Nexus', 1, 3)
        with self.assertRaises(DomainError):
            self.teams.create_team(1, 'Nexus', 'B', 2)
        self.assertEqual(self.teams.list_teams(1, 'Nexus')[0].players, [1, 2])

    def test_roulette_preview_invalidated_and_leftovers_remain(self):
        for player in range(1, 6):
            self.teams.join_queue(1, 'Nexus', player)
        groups, remaining = self.teams.preview(1, 'Nexus')
        self.assertEqual((len(groups), len(remaining)), (2, 1))
        self.teams.leave_queue(1, 'Nexus', remaining[0])
        with self.assertRaises(DomainError):
            self.teams.confirm(1, 'Nexus')
        self.teams.join_queue(1, 'Nexus', remaining[0])
        groups, remaining = self.teams.preview(1, 'Nexus')
        self.teams.confirm(1, 'Nexus')
        self.assertEqual(len(self.teams.list_teams(1, 'Nexus')), 2)
        self.assertEqual([r['player_id'] for r in self.teams.list_queue(1, 'Nexus')], remaining)

    def test_captain_leaves_and_admin_reassigns(self):
        self.teams.create_team(1, 'Nexus', 'A', 1)
        self.teams.add_player(1, 'Nexus', 1, 2)
        self.teams.remove_player(1, 'Nexus', 1, 1, leave=True)
        with self.assertRaises(DomainError):
            self.teams.add_player(1, 'Nexus', 1, 3)
        self.teams.set_captain(1, 'Nexus', 'A', 2)
        self.teams.add_player(1, 'Nexus', 2, 3)
        self.assertEqual(self.teams.list_teams(1, 'Nexus')[0].captain_id, 2)

    def test_admin_queue_and_create_for_another_player(self):
        with self.assertRaisesRegex(DomainError, 'bot admin'):
            self.teams.join_queue(1, 'Nexus', 2, actor_id=1)
        self.teams.join_queue(1, 'Nexus', 2, actor_id=1, is_admin=True)
        with self.assertRaisesRegex(DomainError, 'bot admin'):
            self.teams.leave_queue(1, 'Nexus', 2, actor_id=1)
        with self.assertRaisesRegex(DomainError, 'bot admin'):
            self.teams.create_team(1, 'Nexus', 'A', 2, actor_id=1)
        self.teams.create_team(1, 'Nexus', 'A', 2, actor_id=1, is_admin=True)
        team = self.teams.list_teams(1, 'Nexus')[0]
        self.assertEqual((team.captain_id, team.players), (2, [2]))
        self.assertEqual(self.teams.list_queue(1, 'Nexus'), [])
        with self.repo.read() as db:
            event = db.execute("SELECT actor_id FROM audit_events WHERE event_type='team_created'").fetchone()
        self.assertEqual(event['actor_id'], 1)

    def test_balanced_roulette_spreads_roles_and_preserves_preview(self):
        players = PlayerService(self.repo)
        for player_id, cls, role in [(1, 'Sage', 'Healer'), (2, 'Sage', 'Healer'),
                                     (3, 'Knight', 'Tank'), (4, 'Knight', 'Tank')]:
            players.set_player(1, Player(player_id, character_class=cls, roles=role))
            self.teams.join_queue(1, 'Nexus', player_id)
        groups, remaining = self.teams.preview(1, 'Nexus', 'balanced')
        self.assertEqual(remaining, [])
        for group in groups:
            self.assertEqual({players.get_player(1, p).roles for p in group}, {'Healer', 'Tank'})
        self.assertEqual(self.teams.confirm(1, 'Nexus'), groups)

    def test_balanced_handles_missing_profiles_and_leftovers(self):
        for player_id in range(1, 6):
            self.teams.join_queue(1, 'Nexus', player_id)
        groups, remaining = self.teams.preview(1, 'Nexus', 'balanced')
        self.assertEqual(len(remaining), 1)
        self.assertEqual(set(sum(groups, []) + remaining), set(range(1, 6)))
        self.teams.leave_queue(1, 'Nexus', remaining[0])
        with self.assertRaises(DomainError):
            self.teams.confirm(1, 'Nexus')

    def test_concurrent_adds_do_not_overfill(self):
        self.teams.create_team(1, 'Nexus', 'A', 1)
        def add(player):
            try:
                self.teams.add_player(1, 'Nexus', 1, player)
                return True
            except DomainError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(add, [2, 3]))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(len(self.teams.list_teams(1, 'Nexus')[0].players), 2)


if __name__ == '__main__':
    unittest.main()
