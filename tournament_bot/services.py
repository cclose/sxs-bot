import json
import re
import random
import sqlite3
from datetime import datetime

from .models import DomainError, Player
from .power import parse_power
from .balancing import balance_teams, player_power
from .class_roles import KNOWN_CLASS_ROLES, class_role


class TournamentService:
    def __init__(self, repo):
        self.repo = repo

    def create(self, server_id, name, team_size, deadline=None):
        if not name.strip() or team_size < 1 or team_size > 100:
            raise DomainError('Provide a name and a team size between 1 and 100.')
        if deadline:
            try:
                parsed = datetime.fromisoformat(deadline.replace('Z', '+00:00'))
                if parsed.tzinfo is None:
                    raise ValueError()
            except ValueError:
                raise DomainError('Deadline must be an ISO 8601 timestamp with a timezone, e.g. 2026-12-31T18:00:00Z.')
        try:
            with self.repo.transaction() as db:
                db.execute('INSERT INTO tournaments(server_id,name,team_size,deadline) VALUES(?,?,?,?)', (server_id, name.strip(), team_size, deadline))
        except sqlite3.IntegrityError:
            raise DomainError('A tournament with that name already exists.')

    def list(self, server_id):
        with self.repo.read() as db:
            return [self.repo.tournament(r) for r in db.execute('SELECT * FROM tournaments WHERE server_id=? ORDER BY id', (server_id,))]


class PlayerService:
    def __init__(self, repo):
        self.repo = repo

    def set_player(self, server_id, player):
        with self.repo.transaction() as db:
            exists = self.repo.profile(db, server_id, player.discord_id)
            if player.power is not None and (not exists or player.power != exists['power']):
                _, player.power = parse_power(player.power)
            self.repo.save_profile(db, server_id, player, player.discord_id, bool(exists))

    def update_profile(self, server_id, player_id, actor_id, *, is_admin=False, game_name=None, character_class=None, power=None, guild=None, server=None):
        if player_id != actor_id and not is_admin:
            raise DomainError('You need bot admin access to edit another player’s profile.')
        SettingsService(self.repo).seed(server_id)
        with self.repo.transaction() as db:
            row = self.repo.profile(db, server_id, player_id)
            player = self.repo.player(row) if row else Player(player_id)
            for field, value in (('game_name', game_name), ('character_class', character_class), ('power', power), ('guild', guild), ('server', server)):
                if value is not None:
                    setattr(player, field, value)
            for kind, field, value in (('class', 'character_class', character_class), ('guild', 'guild', guild), ('server', 'server', server)):
                if value is not None:
                    match = self.repo.definition(db, server_id, kind, value)
                    if match is None:
                        raise DomainError(f'Unknown {kind}. Select an available definition.')
                    setattr(player, field, match['name'])
            if power is not None and (not row or power != row['power']):
                _, player.power = parse_power(power)
            self.repo.save_profile(db, server_id, player, actor_id, bool(row))

    def get_player(self, server_id, player_id):
        with self.repo.read() as db:
            row = self.repo.profile(db, server_id, player_id)
            return self.repo.player(row) if row else None


class TeamService:
    def __init__(self, repo, balancing_strategy=balance_teams):
        self.repo = repo
        self.balancing_strategy = balancing_strategy

    def _tournament(self, db, server_id, name):
        row = db.execute('SELECT * FROM tournaments WHERE server_id=? AND name=?', (server_id, name)).fetchone()
        if row is None:
            raise DomainError('Tournament not found.')
        return row

    def _team(self, db, tournament_id, actor_id, is_admin=False, name=None):
        if name and is_admin:
            row = db.execute('SELECT teams.*, tournaments.team_size FROM teams JOIN tournaments ON tournaments.id=teams.tournament_id WHERE tournament_id=? AND teams.name=?', (tournament_id, name)).fetchone()
        else:
            row = db.execute('SELECT teams.*, tournaments.team_size FROM teams JOIN tournaments ON tournaments.id=teams.tournament_id WHERE tournament_id=? AND captain_id=?', (tournament_id, actor_id)).fetchone()
        if row is None:
            raise DomainError('Team not found, or you are not its captain.')
        return self.repo.team(db, row)

    @staticmethod
    def _invalidate(db, tournament_id):
        db.execute('DELETE FROM previews WHERE tournament_id=?', (tournament_id,))

    @staticmethod
    def _authorize_target(actor_id, player_id, is_admin):
        if actor_id != player_id and not is_admin:
            raise DomainError('You need bot admin access to act for another player.')

    def join_queue(self, server_id, tournament, player_id, *, actor_id=None, is_admin=False):
        self._authorize_target(player_id if actor_id is None else actor_id, player_id, is_admin)
        with self.repo.transaction() as db:
            t = self._tournament(db, server_id, tournament)
            if db.execute('SELECT 1 FROM members WHERE tournament_id=? AND player_id=?', (t['id'], player_id)).fetchone():
                raise DomainError('That player is already on a team for this tournament.')
            if db.execute('INSERT OR IGNORE INTO queue VALUES(?,?)', (t['id'], player_id)).rowcount:
                self._invalidate(db, t['id'])
            else:
                raise DomainError('That player is already in the queue.')

    def leave_queue(self, server_id, tournament, player_id, *, actor_id=None, is_admin=False):
        self._authorize_target(player_id if actor_id is None else actor_id, player_id, is_admin)
        with self.repo.transaction() as db:
            t = self._tournament(db, server_id, tournament)
            if not db.execute('DELETE FROM queue WHERE tournament_id=? AND player_id=?', (t['id'], player_id)).rowcount:
                raise DomainError('That player is not in the queue.')
            self._invalidate(db, t['id'])

    def list_queue(self, server_id, tournament):
        with self.repo.read() as db:
            t = self._tournament(db, server_id, tournament)
            rows = db.execute('SELECT q.player_id, p.game_name, p.character_class, p.roles, p.power, p.guild, p.server, c.class_role FROM queue q LEFT JOIN players p ON p.server_id=? AND p.discord_id=q.player_id LEFT JOIN class_role_assignments c ON c.server_id=p.server_id AND c.class_name=p.character_class WHERE q.tournament_id=? ORDER BY q.rowid', (server_id, t['id'])).fetchall()
            return [dict(r) for r in rows]

    def create_team(self, server_id, tournament, name, captain_id, *, actor_id=None, is_admin=False):
        actor_id = captain_id if actor_id is None else actor_id
        self._authorize_target(actor_id, captain_id, is_admin)
        if not name.strip():
            raise DomainError('Team name cannot be empty.')
        with self.repo.transaction() as db:
            t = self._tournament(db, server_id, tournament)
            if db.execute('SELECT 1 FROM members WHERE tournament_id=? AND player_id=?', (t['id'], captain_id)).fetchone():
                raise DomainError('That player is already on a team for this tournament.')
            try:
                cur = db.execute('INSERT INTO teams(tournament_id,name,captain_id) VALUES(?,?,?)', (t['id'], name.strip(), captain_id))
            except sqlite3.IntegrityError:
                raise DomainError('A team with that name already exists.')
            db.execute('INSERT INTO members VALUES(?,?,?)', (t['id'], cur.lastrowid, captain_id))
            db.execute('INSERT INTO audit_events(event_type,actor_id,server_id,reference) VALUES(?,?,?,?)', ('team_created', actor_id, server_id, str(cur.lastrowid)))
            if db.execute('DELETE FROM queue WHERE tournament_id=? AND player_id=?', (t['id'], captain_id)).rowcount:
                self._invalidate(db, t['id'])

    def add_player(self, server_id, tournament, actor_id, player_id, is_admin=False, team_name=None):
        with self.repo.transaction() as db:
            t = self._tournament(db, server_id, tournament)
            team = self._team(db, t['id'], actor_id, is_admin, team_name)
            if db.execute('SELECT 1 FROM members WHERE tournament_id=? AND player_id=?', (t['id'], player_id)).fetchone():
                raise DomainError('That player is already on a team for this tournament.')
            team.add_player(Player(player_id))
            db.execute('INSERT INTO members VALUES(?,?,?)', (t['id'], team.id, player_id))
            if db.execute('DELETE FROM queue WHERE tournament_id=? AND player_id=?', (t['id'], player_id)).rowcount:
                self._invalidate(db, t['id'])
            return team

    def remove_player(self, server_id, tournament, actor_id, player_id, is_admin=False, team_name=None, leave=False):
        with self.repo.transaction() as db:
            t = self._tournament(db, server_id, tournament)
            if leave:
                row = db.execute('SELECT teams.*, tournaments.team_size FROM teams JOIN tournaments ON tournaments.id=teams.tournament_id JOIN members ON members.team_id=teams.id WHERE teams.tournament_id=? AND members.player_id=?', (t['id'], actor_id)).fetchone()
                if row is None:
                    raise DomainError('You are not on a team for this tournament.')
                team = self.repo.team(db, row)
                player_id = actor_id
            else:
                team = self._team(db, t['id'], actor_id, is_admin, team_name)
            if not db.execute('DELETE FROM members WHERE team_id=? AND player_id=?', (team.id, player_id)).rowcount:
                raise DomainError('That player is not on this team.')
            if team.captain_id == player_id:
                db.execute('UPDATE teams SET captain_id=NULL WHERE id=?', (team.id,))

    def list_teams(self, server_id, tournament):
        with self.repo.read() as db:
            t = self._tournament(db, server_id, tournament)
            rows = db.execute('SELECT teams.*, tournaments.team_size FROM teams JOIN tournaments ON tournaments.id=teams.tournament_id WHERE tournament_id=? ORDER BY teams.id', (t['id'],)).fetchall()
            return [self.repo.team(db, row) for row in rows]

    def set_captain(self, server_id, tournament, team_name, player_id):
        with self.repo.transaction() as db:
            t = self._tournament(db, server_id, tournament)
            team = self._team(db, t['id'], 0, True, team_name)
            if player_id not in team.players:
                raise DomainError('The captain must be a member of the team.')
            db.execute('UPDATE teams SET captain_id=? WHERE id=?', (player_id, team.id))

    def disband(self, server_id, tournament, team_name, actor_id=None):
        with self.repo.transaction() as db:
            t = self._tournament(db, server_id, tournament)
            team = self._team(db, t['id'], 0, True, team_name)
            db.execute('DELETE FROM teams WHERE id=?', (team.id,))
            db.execute('INSERT INTO audit_events(event_type,actor_id,server_id,reference) VALUES(?,?,?,?)', ('team_deleted', actor_id, server_id, str(team.id)))

    def preview(self, server_id, tournament, mode='random'):
        if mode not in ('random', 'balanced'):
            raise DomainError('Roulette mode must be random or balanced.')
        with self.repo.transaction() as db:
            t = self._tournament(db, server_id, tournament)
            rows = db.execute('SELECT q.player_id, p.roles, p.power, c.class_role FROM queue q LEFT JOIN players p ON p.server_id=? AND p.discord_id=q.player_id LEFT JOIN class_role_assignments c ON c.server_id=p.server_id AND c.class_name=p.character_class WHERE q.tournament_id=? ORDER BY q.rowid', (server_id, t['id'])).fetchall()
            players = [r['player_id'] for r in rows]
            size = t['team_size']
            count = len(players) // size
            if not count:
                raise DomainError('Not enough queued players for a complete team.')
            rng = random.SystemRandom()
            rng.shuffle(players)
            if mode == 'balanced':
                profiles = {r['player_id']: ((r['class_role'] or '').casefold(),
                            {role.strip().casefold() for role in (r['roles'] or '').split(',') if role.strip()}, player_power(r['power'])) for r in rows}
                groups = self.balancing_strategy(players, profiles, size, rng)
                selected = {player for group in groups for player in group}
                remaining = [player for player in players if player not in selected]
            else:
                selected, remaining = players[:count * size], players[count * size:]
                groups = [selected[i:i + size] for i in range(0, len(selected), size)]
            db.execute('INSERT OR REPLACE INTO previews VALUES(?,?)', (t['id'], json.dumps(groups)))
            return groups, remaining

    def confirm(self, server_id, tournament):
        with self.repo.transaction() as db:
            t = self._tournament(db, server_id, tournament)
            row = db.execute('SELECT data FROM previews WHERE tournament_id=?', (t['id'],)).fetchone()
            if not row:
                raise DomainError('No valid preview exists. Run roulette preview first.')
            groups = json.loads(row['data'])
            for group in groups:
                number = 1
                while db.execute('SELECT 1 FROM teams WHERE tournament_id=? AND name=?', (t['id'], f'Roulette {number}')).fetchone():
                    number += 1
                cur = db.execute('INSERT INTO teams(tournament_id,name,captain_id) VALUES(?,?,?)', (t['id'], f'Roulette {number}', group[0]))
                db.execute('INSERT INTO audit_events(event_type,server_id,reference) VALUES(?,?,?)', ('team_created', server_id, str(cur.lastrowid)))
                for player in group:
                    db.execute('INSERT INTO members VALUES(?,?,?)', (t['id'], cur.lastrowid, player))
                    db.execute('DELETE FROM queue WHERE tournament_id=? AND player_id=?', (t['id'], player))
            self._invalidate(db, t['id'])
            return groups


class SettingsService:
    KINDS = ('class', 'role', 'guild', 'server', 'tournament')
    DEFAULTS = {'class': ('Sage', 'Sorceror', 'Paladin', 'Duelist', 'Knight'), 'role': ('DPS', 'Tank', 'Healer')}

    def __init__(self, repo):
        self.repo = repo

    def snapshot(self, server_id):
        self.seed(server_id)
        with self.repo.read() as db:
            definitions = [(r['kind'], r['name']) for r in db.execute('SELECT kind, name FROM definitions WHERE server_id=? ORDER BY kind, name', (server_id,))]
            icons = [(r['class_name'], r['emoji']) for r in db.execute('SELECT class_name, emoji FROM class_icons WHERE server_id=? ORDER BY class_name', (server_id,))]
            tournaments = [(r['name'], r['team_size'], r['status']) for r in db.execute('SELECT name, team_size, status FROM tournaments WHERE server_id=? ORDER BY name', (server_id,))]
            role = db.execute('SELECT role_id FROM bot_admin_roles WHERE server_id=?', (server_id,)).fetchone()
        return definitions, icons, tournaments, role[0] if role else None

    def seed(self, server_id):
        with self.repo.transaction() as db:
            if not db.execute('INSERT OR IGNORE INTO seeded VALUES(?)', (server_id,)).rowcount:
                return
            for kind, names in self.DEFAULTS.items():
                db.executemany('INSERT INTO definitions VALUES(?,?,?)', [(server_id, kind, n) for n in names])
            db.executemany('INSERT INTO class_role_assignments VALUES(?,?,?)', [(server_id, name, KNOWN_CLASS_ROLES[name]) for name in self.DEFAULTS['class']])
            db.executemany('INSERT INTO class_icons VALUES(?,?,?)', [(server_id, c, e) for c, e in [('Knight','SxS_Tank'), ('Sorceror','SxS_Staff'), ('Duelist','SxS_Sword'), ('Sage','SxS_Healz')]])
            db.executemany('INSERT INTO tournaments(server_id,name,team_size) VALUES(?,?,4)', [(server_id, '4v4'), (server_id, 'Nexus')])

    def names(self, server_id, kind):
        self.seed(server_id)
        if kind not in self.KINDS:
            raise DomainError('Unknown definition type.')
        with self.repo.read() as db:
            if kind == 'tournament':
                return [r[0] for r in db.execute('SELECT name FROM tournaments WHERE server_id=? ORDER BY name', (server_id,))]
            return [r[0] for r in db.execute('SELECT name FROM definitions WHERE server_id=? AND kind=? ORDER BY name', (server_id, kind))]

    def add(self, server_id, kind, name, size=None, actor_id=None, class_role_name=None, class_icon_name=None):
        self.seed(server_id)
        name = name.strip()
        if kind not in self.KINDS or not name or len(name) > 100:
            raise DomainError('Choose a definition type and a name of 1–100 characters.')
        role = class_role(class_role_name)
        if kind == 'class' and role is None:
            raise DomainError('Choose a class role: Healer, Fighter, Tank, or Mage.')
        if kind != 'class' and class_role_name is not None:
            raise DomainError('Class role is only used when adding a class.')
        if kind != 'class' and class_icon_name is not None:
            raise DomainError('Class icon is only used when adding a class.')
        try:
            with self.repo.transaction() as db:
                if kind == 'tournament':
                    if size is None or not 1 <= size <= 100:
                        raise DomainError('Tournament team size must be between 1 and 100.')
                    db.execute('INSERT INTO tournaments(server_id,name,team_size) VALUES(?,?,?)', (server_id, name, size))
                else:
                    if kind == 'role' and db.execute("SELECT count(*) FROM definitions WHERE server_id=? AND kind='role'", (server_id,)).fetchone()[0] >= 25:
                        raise DomainError('Discord role menus support at most 25 roles.')
                    db.execute('INSERT INTO definitions VALUES(?,?,?)', (server_id, kind, name))
                    if kind == 'class':
                        db.execute('INSERT INTO class_role_assignments VALUES(?,?,?)', (server_id, name, role))
                        if class_icon_name is not None:
                            db.execute('INSERT INTO class_icons VALUES(?,?,?)', (server_id, name, class_icon_name))
                        db.execute('DELETE FROM previews WHERE tournament_id IN (SELECT id FROM tournaments WHERE server_id=?)', (server_id,))
                db.execute('INSERT INTO audit_events(event_type,actor_id,server_id) VALUES(?,?,?)', ('settings_update', actor_id, server_id))
        except sqlite3.IntegrityError:
            raise DomainError('That definition already exists.')

    def change(self, server_id, kind, name, new_name=None, nuke=False, actor_id=None):
        self.seed(server_id)
        if kind not in self.KINDS:
            raise DomainError('Unknown definition type.')
        with self.repo.transaction() as db:
            if kind == 'tournament':
                row = db.execute('SELECT id FROM tournaments WHERE server_id=? AND name=?', (server_id, name)).fetchone()
                if not row: raise DomainError('Definition not found.')
                if new_name:
                    db.execute('UPDATE tournaments SET name=? WHERE id=?', (new_name, row[0]))
                else:
                    used = db.execute('SELECT 1 FROM teams WHERE tournament_id=? UNION SELECT 1 FROM queue WHERE tournament_id=?', (row[0], row[0])).fetchone()
                    if used and not nuke: raise DomainError('Pool is in use. Use nuke to remove it and its teams and queue.')
                    for team in db.execute('SELECT id FROM teams WHERE tournament_id=?', (row[0],)).fetchall():
                        db.execute('INSERT INTO audit_events(event_type,actor_id,server_id,reference) VALUES(?,?,?,?)', ('team_deleted', actor_id, server_id, str(team[0])))
                    db.execute('DELETE FROM tournaments WHERE id=?', (row[0],))
                db.execute('INSERT INTO audit_events(event_type,actor_id,server_id) VALUES(?,?,?)', ('settings_update', actor_id, server_id))
                return
            row = db.execute('SELECT name FROM definitions WHERE server_id=? AND kind=? AND name=?', (server_id, kind, name)).fetchone()
            if not row: raise DomainError('Definition not found.')
            old = row[0]
            column = {'class': 'character_class', 'role': 'roles', 'guild': 'guild', 'server': 'server'}[kind]
            players = db.execute(f'SELECT discord_id, {column} FROM players WHERE server_id=?', (server_id,)).fetchall()  # nosec B608: column is selected from a fixed mapping
            for player in players:
                values = [x.strip() for x in (player[column] or '').split(',') if x.strip()] if kind == 'role' else [player[column]]
                if not any(v and v.casefold() == old.casefold() for v in values): continue
                if not new_name and not nuke: raise DomainError('Definition is in use. Use nuke to clear its references.')
                values = [new_name if v and v.casefold() == old.casefold() else v for v in values]
                db.execute(f'UPDATE players SET {column}=? WHERE server_id=? AND discord_id=?', (', '.join(v for v in values if v), server_id, player['discord_id']))  # nosec B608: column is selected from a fixed mapping
            if kind == 'class':
                if new_name:
                    db.execute('UPDATE class_icons SET class_name=? WHERE server_id=? AND class_name=?', (new_name, server_id, old))
                    db.execute('UPDATE class_role_assignments SET class_name=? WHERE server_id=? AND class_name=?', (new_name, server_id, old))
                else:
                    db.execute('DELETE FROM class_icons WHERE server_id=? AND class_name=?', (server_id, old))
                    db.execute('DELETE FROM class_role_assignments WHERE server_id=? AND class_name=?', (server_id, old))
                db.execute('DELETE FROM previews WHERE tournament_id IN (SELECT id FROM tournaments WHERE server_id=?)', (server_id,))
            if new_name:
                db.execute('UPDATE definitions SET name=? WHERE server_id=? AND kind=? AND name=?', (new_name, server_id, kind, old))
            else:
                db.execute('DELETE FROM definitions WHERE server_id=? AND kind=? AND name=?', (server_id, kind, old))
            db.execute('INSERT INTO audit_events(event_type,actor_id,server_id) VALUES(?,?,?)', ('settings_update', actor_id, server_id))

    def class_roles(self, server_id):
        self.seed(server_id)
        with self.repo.read() as db:
            rows = db.execute("SELECT d.name, c.class_role FROM definitions d LEFT JOIN class_role_assignments c ON c.server_id=d.server_id AND c.class_name=d.name WHERE d.server_id=? AND d.kind='class' ORDER BY d.name", (server_id,))
            return {row['name']: row['class_role'] for row in rows}

    def set_class_role(self, server_id, name, role, actor_id=None):
        self.seed(server_id)
        role = class_role(role)
        if role is None:
            raise DomainError('Choose a class role: Healer, Fighter, Tank, or Mage.')
        with self.repo.transaction() as db:
            row = db.execute("SELECT name FROM definitions WHERE server_id=? AND kind='class' AND name=?", (server_id, name)).fetchone()
            if not row:
                raise DomainError('Class not found.')
            db.execute('INSERT INTO class_role_assignments VALUES(?,?,?) ON CONFLICT(server_id,class_name) DO UPDATE SET class_role=excluded.class_role', (server_id, row['name'], role))
            db.execute('DELETE FROM previews WHERE tournament_id IN (SELECT id FROM tournaments WHERE server_id=?)', (server_id,))
            db.execute('INSERT INTO audit_events(event_type,actor_id,server_id) VALUES(?,?,?)', ('settings_update', actor_id, server_id))

    def set_team_size(self, server_id, tournament, size, actor_id=None):
        self.seed(server_id)
        if not 1 <= size <= 100:
            raise DomainError('Team size must be between 1 and 100.')
        with self.repo.transaction() as db:
            t = db.execute('SELECT id FROM tournaments WHERE server_id=? AND name=?', (server_id, tournament)).fetchone()
            if not t:
                raise DomainError('Tournament not found.')
            if db.execute('SELECT 1 FROM members WHERE tournament_id=? GROUP BY team_id HAVING count(*) > ?', (t[0], size)).fetchone():
                raise DomainError('An existing team exceeds that size.')
            db.execute('UPDATE tournaments SET team_size=? WHERE id=?', (size, t[0]))
            db.execute('DELETE FROM previews WHERE tournament_id=?', (t[0],))
            db.execute('INSERT INTO audit_events(event_type,actor_id,server_id) VALUES(?,?,?)', ('settings_update', actor_id, server_id))

    def delete_profile(self, server_id, player_id):
        with self.repo.transaction() as db:
            ids = [r[0] for r in db.execute('SELECT id FROM tournaments WHERE server_id=?', (server_id,))]
            for tid in ids:
                if db.execute('DELETE FROM queue WHERE tournament_id=? AND player_id=?', (tid, player_id)).rowcount:
                    db.execute('DELETE FROM previews WHERE tournament_id=?', (tid,))
                db.execute('UPDATE teams SET captain_id=NULL WHERE tournament_id=? AND captain_id=?', (tid, player_id))
                db.execute('DELETE FROM members WHERE tournament_id=? AND player_id=?', (tid, player_id))
            db.execute('DELETE FROM players WHERE server_id=? AND discord_id=?', (server_id, player_id))

    def set_icon(self, server_id, name, emoji, actor_id=None):
        self.seed(server_id)
        with self.repo.transaction() as db:
            if not db.execute("SELECT 1 FROM definitions WHERE server_id=? AND kind='class' AND name=?", (server_id, name)).fetchone():
                raise DomainError('Class not found.')
            if emoji:
                db.execute('INSERT OR REPLACE INTO class_icons VALUES(?,?,?)', (server_id, name, emoji))
            else:
                db.execute('DELETE FROM class_icons WHERE server_id=? AND class_name=?', (server_id, name))
            db.execute('INSERT INTO audit_events(event_type,actor_id,server_id) VALUES(?,?,?)', ('settings_update', actor_id, server_id))

    def icons(self, server_id):
        with self.repo.read() as db:
            return {r['class_name'].casefold(): r['emoji'] for r in db.execute('SELECT * FROM class_icons WHERE server_id=?', (server_id,))}


FIXTURES = [('boneappleteeth','Knight','2.77M'),('yuh_jabami','Sorceror','2.65M'),('Kpeeo','Duelist','2.71M'),('Apexjoker','Sage','2.66M'),('Kateri','Knight','2.63M'),('Zubat','Sage','2.66M'),('Clammyhands','Sorceror','2.58M'),('Ghoul','Duelist','2.73M'),('Gearfried','Knight','2.29M'),('Bers','Duelist','2.5M'),('TinaNgo','Sage','2.39M'),('Kookiz','Sorceror','2.23M')]


class FixtureService:
    def __init__(self, repo):
        self.repo = repo

    def load(self, server_id, teams=False):
        SettingsService(self.repo).seed(server_id)
        with self.repo.transaction() as db:
            if teams and db.execute("SELECT 1 FROM tournaments WHERE server_id=? AND name='Fixture Pool'", (server_id,)).fetchone():
                raise DomainError('Fixture Pool already exists. Remove it before loading teams again.')
            for i, (name, cls, power) in enumerate(FIXTURES):
                db.execute('INSERT OR REPLACE INTO players VALUES(?,?,?,?,?,?,?,?)', (server_id, -10001-i, name, cls, '', power, '', ''))
            if teams:
                tid = db.execute("INSERT INTO tournaments(server_id,name,team_size) VALUES(?,'Fixture Pool',4)", (server_id,)).lastrowid
                for group in range(3):
                    captain = -10001-group*4
                    team = db.execute('INSERT INTO teams(tournament_id,name,captain_id) VALUES(?,?,?)', (tid, f'Team {chr(65+group)}', captain)).lastrowid
                    for i in range(group*4, group*4+4):
                        db.execute('INSERT INTO members VALUES(?,?,?)', (tid, team, -10001-i))
