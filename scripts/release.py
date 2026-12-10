"""Generate or validate release files for a pull request."""
import argparse
import datetime
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(os.environ.get('RELEASE_ROOT', Path(__file__).resolve().parent.parent))


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['generate', 'check'])
    parser.add_argument('--base', default='origin/main')
    args = parser.parse_args()
    names = git('diff', '--name-only', '--diff-filter=A', args.base, '--', 'changes/*.json').splitlines()
    names += git('ls-files', '--others', '--exclude-standard', '--', 'changes/*.json').splitlines()
    if len(names) != 1:
        raise ValueError('Add exactly one change manifest under changes/, or use a manifest with type skip for no release.')
    manifest = json.loads((ROOT / names[0]).read_text())
    kind = manifest.get('type')
    if kind not in ('skip', 'patch', 'minor', 'major'):
        raise ValueError('Manifest type must be skip, patch, minor, or major.')
    paths = ('pyproject.toml', 'CHANGELOG.md', 'release_notes.md')
    base = {p: git('show', f'{args.base}:{p}') for p in paths}
    expected = dict(base)
    if kind != 'skip':
        date = manifest.get('date', '')
        datetime.date.fromisoformat(date)
        sections = []
        for key, title in [('added', 'Added'), ('changed', 'Changed'), ('fixed', 'Fixed'), ('upgrade', 'Upgrade')]:
            values = manifest.get(key, [])
            if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() or '\n' in v for v in values):
                raise ValueError(f'{key} must be a list of nonempty single-line strings')
            if values:
                sections.append('### ' + title + '\n\n' + '\n'.join('- ' + v for v in values))
        if not sections:
            raise ValueError('A release manifest needs at least one release note.')
        match = re.search(r'^version = "(\d+)\.(\d+)\.(\d+)"$', base['pyproject.toml'], re.M)
        if not match:
            raise ValueError('Cannot find the base version')
        major, minor, patch = map(int, match.groups())
        major, minor, patch = {'major': (major + 1, 0, 0), 'minor': (major, minor + 1, 0), 'patch': (major, minor, patch + 1)}[kind]
        version = f'{major}.{minor}.{patch}'
        entry = f'## [{version}] - {date}\n\n' + '\n\n'.join(sections) + '\n'
        expected['pyproject.toml'] = base['pyproject.toml'][:match.start()] + f'version = "{version}"' + base['pyproject.toml'][match.end():]
        pos = base['CHANGELOG.md'].find('\n## [')
        if pos < 0:
            raise ValueError('Cannot find the latest changelog entry')
        expected['CHANGELOG.md'] = base['CHANGELOG.md'][:pos] + '\n' + entry + base['CHANGELOG.md'][pos:]
        expected['release_notes.md'] = entry
    for name, content in expected.items():
        path = ROOT / name
        if args.action == 'generate':
            path.write_text(content)
        elif path.read_text() != content:
            raise ValueError(f'{name} is stale; run task release-generate against the current main branch.')


if __name__ == '__main__':
    main()
