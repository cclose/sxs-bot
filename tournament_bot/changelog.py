"""Read the packaged changelog used by the Discord command."""
import logging
import re
from importlib.resources import files

from .models import DomainError

log = logging.getLogger(__name__)
HEADING = re.compile(r'^## \[([A-Za-z0-9][A-Za-z0-9.+_-]{0,99})\](?:[ \t]+-[ \t]+[^\n]+)?[ \t]*$', re.MULTILINE)
VERSION_HEADING = re.compile(r'^##[ \t]+\[', re.MULTILINE)


def parse_changelog(text):
    matches = list(HEADING.finditer(text))
    if not matches or len(matches) != len(list(VERSION_HEADING.finditer(text))):
        raise ValueError('Missing or malformed version heading')
    entries = {}
    for i, match in enumerate(matches):
        version = match.group(1)
        if version in entries:
            raise ValueError('Duplicate version heading')
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        entry = text[match.start():end].strip()
        if not text[match.end():end].strip():
            raise ValueError('Empty version entry')
        entries[version] = entry
    return entries


def load_changelog():
    try:
        text = files('tournament_bot').joinpath('CHANGELOG.md').read_text(encoding='utf-8')
        return parse_changelog(text)
    except (OSError, UnicodeError, ValueError) as exc:
        log.error('Could not load changelog: %s', type(exc).__name__)
        raise DomainError('The changelog is unavailable. Please contact a bot manager.') from exc


def changelog_entry(entries, version=None):
    if version is None:
        return next(iter(entries.values()))
    try:
        return entries[version]
    except KeyError as exc:
        raise DomainError('Version not found. Choose a version from the suggestions.') from exc


def matching_versions(entries, query):
    return [version for version in entries if query.casefold() in version.casefold()][:25]


def message_chunks(text, limit=2000):
    """Split safely even when Discord counts non-BMP characters as two units."""
    chunks, current, units = [], [], 0
    for char in text:
        width = 2 if ord(char) > 0xffff else 1
        if units + width > limit:
            chunks.append(''.join(current))
            current, units = [], 0
        current.append(char)
        units += width
    if current:
        chunks.append(''.join(current))
    return chunks
