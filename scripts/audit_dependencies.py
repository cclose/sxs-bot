"""Audit resolved runtime dependencies without auditing CI tool dependencies."""
import subprocess
import tempfile
import tomllib
from pathlib import Path

dependencies = tomllib.loads(Path('pyproject.toml').read_text())['project']['dependencies']
with tempfile.TemporaryDirectory() as directory:
    requirements = Path(directory) / 'requirements.txt'
    requirements.write_text('\n'.join(dependencies) + '\n')
    subprocess.run(['pip-audit', '-r', str(requirements)], check=True)
