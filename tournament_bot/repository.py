import sqlite3
import logging
from contextlib import contextmanager
from pathlib import Path

from .models import Player, Team, Tournament
from .migrations import migrate

log = logging.getLogger(__name__)

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS players (server_id INTEGER NOT NULL, discord_id INTEGER NOT NULL, game_name TEXT NOT NULL DEFAULT '', character_class TEXT NOT NULL DEFAULT '', roles TEXT NOT NULL DEFAULT '', power TEXT, guild TEXT NOT NULL DEFAULT '', server TEXT NOT NULL DEFAULT '', PRIMARY KEY(server_id, discord_id));
CREATE TABLE IF NOT EXISTS definitions (server_id INTEGER NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL COLLATE NOCASE, PRIMARY KEY(server_id,kind,name));
CREATE TABLE IF NOT EXISTS class_icons (server_id INTEGER NOT NULL, class_name TEXT NOT NULL COLLATE NOCASE, emoji TEXT NOT NULL, PRIMARY KEY(server_id, class_name));
CREATE TABLE IF NOT EXISTS bot_admin_roles (server_id INTEGER PRIMARY KEY, role_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS seeded (server_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS tournaments (id INTEGER PRIMARY KEY, server_id INTEGER NOT NULL, name TEXT NOT NULL COLLATE NOCASE, team_size INTEGER NOT NULL CHECK(team_size > 0), deadline TEXT, status TEXT NOT NULL DEFAULT 'open', UNIQUE(server_id, name));
CREATE TABLE IF NOT EXISTS teams (id INTEGER PRIMARY KEY, tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE, name TEXT NOT NULL COLLATE NOCASE, captain_id INTEGER, UNIQUE(tournament_id, name));
CREATE TABLE IF NOT EXISTS members (tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE, team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE, player_id INTEGER NOT NULL, PRIMARY KEY(tournament_id, player_id));
CREATE TABLE IF NOT EXISTS queue (tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE, player_id INTEGER NOT NULL, PRIMARY KEY(tournament_id, player_id));
CREATE TABLE IF NOT EXISTS previews (tournament_id INTEGER PRIMARY KEY REFERENCES tournaments(id) ON DELETE CASCADE, data TEXT NOT NULL);
"""


class Repository:
    def __init__(self, path: str):
        self.path = str(Path(path).resolve())
        log.info('Database path=%s existing=%s', self.path, Path(self.path).exists())
        with self.read() as db:
            migrate(db, SCHEMA)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        return db

    @contextmanager
    def read(self):
        db = self.connect()
        try:
            with db:
                yield db
        finally:
            db.close()

    @contextmanager
    def transaction(self):
        db = self.connect()
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def player(row):
        return Player(row['discord_id'], row['game_name'], row['character_class'], row['roles'], row['power'], row['guild'], row['server'])

    @staticmethod
    def profile(db, server_id, player_id):
        return db.execute('SELECT * FROM players WHERE server_id=? AND discord_id=?', (server_id, player_id)).fetchone()

    @staticmethod
    def definition(db, server_id, kind, name):
        rows = db.execute('SELECT name FROM definitions WHERE server_id=? AND kind=?', (server_id, kind))
        return next((row for row in rows if row['name'].casefold() == name.casefold()), None)

    @staticmethod
    def save_profile(db, server_id, player, actor_id, existed):
        db.execute('INSERT INTO audit_events(event_type,actor_id,server_id,reference) VALUES(?,?,?,?)',
                   ('profile_update' if existed else 'new_user', actor_id, server_id,
                    str(player.discord_id) if actor_id != player.discord_id else None))
        db.execute('DELETE FROM previews WHERE tournament_id IN (SELECT q.tournament_id FROM queue q JOIN tournaments t ON t.id=q.tournament_id WHERE t.server_id=? AND q.player_id=?)', (server_id, player.discord_id))
        db.execute('INSERT INTO players VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(server_id,discord_id) DO UPDATE SET game_name=excluded.game_name, character_class=excluded.character_class, roles=excluded.roles, power=excluded.power, guild=excluded.guild, server=excluded.server', (server_id, player.discord_id, player.game_name, player.character_class, player.roles, player.power, player.guild, player.server))

    @staticmethod
    def tournament(row):
        return Tournament(row['id'], row['server_id'], row['name'], row['team_size'], row['deadline'], row['status'])

    @staticmethod
    def team(db, row):
        members = [r['player_id'] for r in db.execute('SELECT player_id FROM members WHERE team_id = ? ORDER BY rowid', (row['id'],))]
        return Team(row['id'], row['tournament_id'], row['name'], row['captain_id'], row['team_size'], members)
