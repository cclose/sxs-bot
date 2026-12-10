"""Ordered, transactional schema upgrades for the SQLite database."""

from .class_roles import KNOWN_CLASS_ROLES

MIGRATIONS = (
    (1, (
        'CREATE TABLE IF NOT EXISTS user_preferences (discord_id INTEGER PRIMARY KEY, server_id INTEGER)',
        "CREATE TABLE IF NOT EXISTS audit_events (id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), event_type TEXT NOT NULL, actor_id INTEGER, server_id INTEGER, reference TEXT)",
    )),
    (2, (
        "CREATE TABLE IF NOT EXISTS class_roles (name TEXT PRIMARY KEY COLLATE NOCASE CHECK(name IN ('Healer','Fighter','Tank','Mage')))",
        "INSERT OR IGNORE INTO class_roles(name) VALUES ('Healer'), ('Fighter'), ('Tank'), ('Mage')",
        'CREATE TABLE IF NOT EXISTS class_role_assignments (server_id INTEGER NOT NULL, class_name TEXT NOT NULL COLLATE NOCASE, class_role TEXT NOT NULL REFERENCES class_roles(name), PRIMARY KEY(server_id, class_name))',
        *(f"INSERT OR IGNORE INTO class_role_assignments SELECT server_id, name, '{role}' FROM definitions WHERE kind='class' AND name='{name}' COLLATE NOCASE" for name, role in KNOWN_CLASS_ROLES.items()),  # nosec B608: fixed application constants
        'DELETE FROM previews',
    )),
)


def migrate(db, schema=None):
    db.execute('BEGIN IMMEDIATE')
    try:
        if schema:
            existing = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='players'").fetchone()
            if existing and not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='seeded'").fetchone():
                raise RuntimeError('Unsupported old database schema. Back it up before upgrading.')
            had_icons = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='class_icons'").fetchone()
            for statement in schema.split(';'):
                if statement.strip() and not statement.strip().upper().startswith('PRAGMA'):
                    db.execute(statement)
            if not had_icons:
                for server in db.execute('SELECT server_id FROM seeded').fetchall():
                    for cls, emoji in [('Knight','SxS_Tank'), ('Sorceror','SxS_Staff'), ('Duelist','SxS_Sword'), ('Sage','SxS_Healz')]:
                        db.execute("INSERT OR IGNORE INTO definitions VALUES(?, 'class', ?)", (server[0], cls))
                        db.execute('INSERT OR IGNORE INTO class_icons VALUES(?,?,?)', (server[0], cls, emoji))
        db.execute('CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)')
        existing = {row[0] for row in db.execute('SELECT version FROM schema_migrations')}
        for version, statements in MIGRATIONS:
            if version not in existing:
                for statement in statements:
                    db.execute(statement)
                db.execute('INSERT INTO schema_migrations(version) VALUES(?)', (version,))
        db.commit()
    except Exception:
        db.rollback()
        raise
