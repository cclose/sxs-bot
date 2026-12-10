import json
import subprocess
import tempfile
import unittest
from pathlib import Path


class ReleaseAutomationTests(unittest.TestCase):
    def test_manifest_generation_and_stale_detection(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            def git(*args):
                return subprocess.run(['git', *args], cwd=repo, check=True, capture_output=True, text=True)

            git('init', '-q')
            git('config', 'user.email', 'test@example.invalid')
            git('config', 'user.name', 'Test')
            for name in ('pyproject.toml', 'CHANGELOG.md', 'release_notes.md'):
                (repo / name).write_bytes((root / name).read_bytes())
            git('add', '.')
            git('commit', '-qm', 'base')
            base = git('rev-parse', 'HEAD').stdout.strip()
            (repo / 'changes').mkdir()
            manifest = repo / 'changes' / 'example.json'
            manifest.write_text(json.dumps({'type': 'minor', 'date': '2026-12-10', 'added': ['Example']}))
            script = root / 'scripts' / 'release.py'
            env = dict(__import__('os').environ, RELEASE_ROOT=str(repo))
            def run(action):
                return subprocess.run(['python', str(script), action, '--base', base], env=env, capture_output=True, text=True)

            self.assertNotEqual(run('check').returncode, 0)
            self.assertEqual(run('generate').returncode, 0)
            self.assertEqual(run('check').returncode, 0)
            self.assertIn('### Added\n\n- Example', (repo / 'release_notes.md').read_text())
            manifest.write_text('{"type": "skip"}')
            self.assertNotEqual(run('check').returncode, 0)
            self.assertEqual(run('generate').returncode, 0)
            self.assertEqual(run('check').returncode, 0)
            manifest.unlink()
            self.assertIn('manifest', run('check').stderr)
