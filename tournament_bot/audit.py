"""Small persistent event log and owner-triggered archive."""
import csv
import os
from datetime import date, datetime, timezone
from pathlib import Path


class AuditService:
    def __init__(self, repo):
        self.repo = repo

    def record(self, event, actor_id=None, server_id=None, reference=None):
        with self.repo.transaction() as db:
            db.execute('INSERT INTO audit_events(event_type,actor_id,server_id,reference) VALUES(?,?,?,?)', (event, actor_id, server_id, reference))

    def record_startup(self, server_ids):
        """Record a successful startup and the servers visible at that time."""
        with self.repo.transaction() as db:
            db.execute("INSERT INTO audit_events(event_type) VALUES('bot_startup')")
            db.executemany("INSERT INTO audit_events(event_type,server_id) VALUES('server_present',?)",
                           [(server_id,) for server_id in server_ids])

    def recent(self, limit=20):
        with self.repo.read() as db:
            return [dict(row) for row in db.execute('SELECT * FROM audit_events ORDER BY id DESC LIMIT ?', (max(1, min(limit, 100)),))]

    def archive(self, cutoff):
        cutoff_date = date.fromisoformat(cutoff).isoformat() + 'T00:00:00.000Z'
        directory = Path(self.repo.path).parent / 'audit-archives'
        directory.mkdir(mode=0o700, exist_ok=True)
        path = directory / f'audit-{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")}.csv'
        with self.repo.transaction() as db:
            rows = [dict(row) for row in db.execute('SELECT * FROM audit_events WHERE timestamp < ? ORDER BY id', (cutoff_date,))]
            with path.open('x', encoding='utf-8', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=['id', 'timestamp', 'event_type', 'actor_id', 'server_id', 'reference'])
                writer.writeheader()
                writer.writerows(rows)
                stream.flush()
                os.fsync(stream.fileno())
            with path.open(encoding='utf-8', newline='') as stream:
                if list(csv.DictReader(stream)) != [{k: '' if v is None else str(v) for k, v in row.items()} for row in rows]:
                    raise IOError('Audit archive verification failed')
            db.executemany('DELETE FROM audit_events WHERE id=?', [(row['id'],) for row in rows])
        return path, len(rows)
