import random
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from tournament_bot.balancing import balance_teams
from tournament_bot.class_roles import KNOWN_CLASS_ROLES
from tournament_bot.models import Player
from tournament_bot.repository import Repository
from tournament_bot.services import PlayerService, SettingsService, TeamService


class ClassRoleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / 'bot.sqlite')
        self.repo = Repository(self.path)

    def test_upgrade_maps_existing_classes_without_losing_custom_data(self):
        settings = SettingsService(self.repo)
        settings.seed(1)
        settings.seed(2)
        with self.repo.transaction() as db:
            db.execute('DROP TABLE class_role_assignments')
            db.execute('DROP TABLE class_roles')
            db.execute('DELETE FROM schema_migrations WHERE version=2')
            for name in KNOWN_CLASS_ROLES:
                db.execute("INSERT OR IGNORE INTO definitions VALUES(1,'class',?)", (name.swapcase(),))
            db.execute("INSERT INTO definitions VALUES(1,'class','Custom')")
            db.execute("INSERT INTO players(server_id,discord_id,character_class) VALUES(1,7,'Custom')")
            db.execute("INSERT INTO previews SELECT id, '[]' FROM tournaments WHERE server_id=1")
        Repository(self.path)
        Repository(self.path)
        roles = {name.casefold(): role for name, role in settings.class_roles(1).items()}
        for name, role in KNOWN_CLASS_ROLES.items():
            self.assertEqual(roles[name.casefold()], role)
        self.assertIsNone(roles['custom'])
        self.assertEqual(PlayerService(self.repo).get_player(1, 7).character_class, 'Custom')
        self.assertNotIn('Custom', settings.class_roles(2))
        with self.repo.read() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM previews').fetchone()[0], 0)
        settings.set_class_role(1, 'Custom', 'Healer')
        self.assertEqual(settings.class_roles(1)['Custom'], 'Healer')

    def test_balancing_picks_supports_and_treats_damage_classes_alike(self):
        profiles = {
            1: ('tank', set(), None), 2: ('tank', set(), None),
            3: ('healer', set(), None), 4: ('healer', set(), None),
            5: ('fighter', set(), None), 6: ('fighter', set(), None),
            7: ('fighter', set(), None), 8: ('fighter', set(), None),
            9: ('unknown', {'healer'}, None),
        }
        groups = balance_teams(list(profiles), profiles, 4, random.Random(7))
        self.assertEqual({player for group in groups for player in group}, set(range(1, 9)))
        for group in groups:
            roles = [profiles[p][0] for p in group]
            self.assertEqual(roles.count('tank'), 1)
            self.assertEqual(roles.count('healer'), 1)
            self.assertEqual(roles.count('fighter'), 2)

    def test_preview_uses_server_class_mapping_instead_of_profile_roles(self):
        settings = SettingsService(self.repo)
        settings.seed(1)
        settings.add(1, 'class', 'Custom', class_role_name='Healer')
        players = PlayerService(self.repo)
        teams = TeamService(self.repo)
        for player_id, cls in enumerate(['Custom', 'Custom', 'Knight', 'Knight', 'Duelist', 'Duelist', 'Sorceror', 'Sorceror'], 1):
            players.set_player(1, Player(player_id, character_class=cls, roles='Tank'))
            teams.join_queue(1, '4v4', player_id)
        groups, remaining = teams.preview(1, '4v4', 'balanced')
        roles = settings.class_roles(1)
        self.assertFalse(remaining)
        for group in groups:
            group_roles = [roles[players.get_player(1, p).character_class] for p in group]
            self.assertEqual(group_roles.count('Healer'), 1)
            self.assertEqual(group_roles.count('Tank'), 1)
        self.assertEqual(teams.confirm(1, '4v4'), groups)

    def test_balancing_compares_large_powers_exactly(self):
        base = 10 ** 40
        profiles = {i: ('', set(), Decimal(base + offset)) for i, offset in enumerate((0, 1, 2, 3))}
        groups = balance_teams(list(profiles), profiles, 2, random.Random(4))
        totals = [sum(int(profiles[p][2]) for p in group) for group in groups]
        self.assertEqual(totals[0], totals[1])
