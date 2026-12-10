import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from tournament_bot.changelog import changelog_entry, load_changelog, matching_versions, parse_changelog
from tournament_bot.main import TournamentBot
from tournament_bot.models import DomainError


class ChangelogTests(unittest.TestCase):
    def test_parse_and_choose_latest_or_version(self):
        entries = parse_changelog('# Changelog\n\n## [1.1.0] - Unreleased\n\n### Added\n\n- A\n\n## [1.0.0] - 2026-01-01\n\n- B\n')
        self.assertEqual(list(entries), ['1.1.0', '1.0.0'])
        self.assertIn('- A', changelog_entry(entries))
        self.assertIn('- B', changelog_entry(entries, '1.0.0'))
        with self.assertRaises(DomainError):
            changelog_entry(entries, '1.0')

    def test_malformed_empty_and_duplicate_versions(self):
        for text in ('', '# Changelog', '## [1.0.0] - Unreleased\n',
                     '## [1.0.0] - Unreleased\n- A\n## [broken\n- B',
                     '## [1.0.0]\n- A\n## [1.0.0]\n- B'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_changelog(text)

    def test_searches_all_versions_before_limiting(self):
        entries = {f'1.{i}.0': 'entry' for i in range(40)}
        self.assertEqual(len(matching_versions(entries, '')), 25)
        self.assertEqual(matching_versions(entries, '1.39'), ['1.39.0'])

    def test_missing_or_invalid_resource_is_reported(self):
        for error in (FileNotFoundError(), UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'bad')):
            with self.subTest(error=type(error).__name__), patch('tournament_bot.changelog.files', side_effect=error), self.assertLogs('tournament_bot.changelog', level='ERROR'):
                with self.assertRaises(DomainError):
                    load_changelog()
        resource = SimpleNamespace(joinpath=lambda _: SimpleNamespace(read_text=lambda **kwargs: 'not a changelog'))
        with patch('tournament_bot.changelog.files', return_value=resource), self.assertLogs('tournament_bot.changelog', level='ERROR'):
            with self.assertRaises(DomainError):
                load_changelog()

    def test_packaged_source_matches_changelog_and_latest_release_notes(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / 'CHANGELOG.md').read_text(encoding='utf-8')
        entries = parse_changelog(source)
        self.assertEqual(load_changelog(), entries)
        self.assertEqual((root / 'release_notes.md').read_text(encoding='utf-8').strip(), changelog_entry(entries))


class ChangelogCommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bot = TournamentBot(temp.name + '/db')
        self.bot.application_info = AsyncMock(return_value=SimpleNamespace(team=None, owner=SimpleNamespace(id=999)))
        self.command = self.bot.tree.get_command('changelog')
        self.ctx = SimpleNamespace(client=self.bot, guild_id=1, user=SimpleNamespace(id=10, roles=[]),
                                   permissions=discord.Permissions.none(),
                                   response=SimpleNamespace(send_message=AsyncMock(), autocomplete=AsyncMock(), is_done=lambda: False),
                                   followup=SimpleNamespace(send=AsyncMock()))

    async def test_latest_and_version_are_private_in_both_contexts(self):
        entries = {'2.0': '## [2.0]\n- Latest', '1.0': '## [1.0]\n- Earlier'}
        for guild_id, version, expected in ((1, None, 'Latest'), (None, '1.0', 'Earlier')):
            with self.subTest(guild_id=guild_id), patch('tournament_bot.commands.load_changelog', return_value=entries):
                self.ctx.guild_id = guild_id
                await self.command.callback(self.ctx, version)
                args = self.ctx.response.send_message.await_args
                self.assertIn(expected, args.args[0])
                self.assertTrue(args.kwargs['ephemeral'])
                self.assertEqual(args.kwargs['allowed_mentions'].to_dict()['parse'], [])

    async def test_long_content_and_unknown_version(self):
        entry = '## [1.0]\n' + '@everyone 🐱' * 600
        with patch('tournament_bot.commands.load_changelog', return_value={'1.0': entry}):
            await self.command.callback(self.ctx, None)
            first = self.ctx.response.send_message.await_args.args[0]
            followups = [call.args[0] for call in self.ctx.followup.send.await_args_list]
            self.assertEqual(''.join([first] + followups), entry)
            self.assertTrue(all(len(chunk) <= 2000 for chunk in [first] + followups))
            self.assertTrue(all(len(chunk.encode('utf-16-le')) // 2 <= 2000 for chunk in [first] + followups))
            self.assertTrue(all(call.kwargs['ephemeral'] and call.kwargs['allowed_mentions'].to_dict()['parse'] == [] for call in self.ctx.followup.send.await_args_list))
            await self.command.callback(self.ctx, 'unknown')
            self.assertIn('Version not found', self.ctx.response.send_message.await_args.args[0])

    async def test_autocomplete_and_unavailable_file(self):
        entries = {f'1.{i}.0': 'entry' for i in range(40)}
        with patch('tournament_bot.commands.load_changelog', return_value=entries):
            await self.command._invoke_autocomplete(self.ctx, 'version', SimpleNamespace(version='1.39'))
            choices = self.ctx.response.autocomplete.await_args.args[0]
            self.assertEqual([choice.value for choice in choices], ['1.39.0'])
        with patch('tournament_bot.commands.load_changelog', side_effect=DomainError('The changelog is unavailable.')):
            await self.command._invoke_autocomplete(self.ctx, 'version', SimpleNamespace(version=''))
            self.assertEqual(self.ctx.response.autocomplete.await_args.args[0], [])
            await self.command.callback(self.ctx, None)
            self.assertIn('unavailable', self.ctx.response.send_message.await_args.args[0])

    def test_published_command_has_optional_autocomplete_version(self):
        payload = self.command.to_dict(self.bot.tree)
        self.assertEqual(payload['name'], 'changelog')
        option = next(option for option in payload['options'] if option['name'] == 'version')
        self.assertFalse(option.get('required', False))
        self.assertTrue(option['autocomplete'])
        publish = next(option for option in payload['options'] if option['name'] == 'publish')
        self.assertEqual(publish['type'], 5)
        self.assertFalse(publish.get('required', False))
        self.assertFalse(self.command.guild_only)

    async def test_admins_can_publish_latest_or_selected_version(self):
        entries = {'2.0': '## [2.0]\n- Latest', '1.0': '## [1.0]\n- Earlier'}
        with self.bot.repo.transaction() as db:
            db.execute('INSERT INTO bot_admin_roles VALUES(1,55)')
        for method in ('administrator', 'channel_manager', 'bot_role', 'owner'):
            with self.subTest(method=method), patch('tournament_bot.commands.load_changelog', return_value=entries):
                self.ctx.permissions = discord.Permissions(administrator=method == 'administrator', manage_channels=method == 'channel_manager')
                self.ctx.user.roles = [SimpleNamespace(id=55)] if method == 'bot_role' else []
                self.bot.application_info.return_value.owner.id = 10 if method == 'owner' else 999
                await self.command.callback(self.ctx, '1.0', True)
                args = self.ctx.response.send_message.await_args
                self.assertIn('Earlier', args.args[0])
                self.assertFalse(args.kwargs['ephemeral'])
                self.assertEqual(args.kwargs['allowed_mentions'].to_dict()['parse'], [])
        self.ctx.permissions = discord.Permissions(administrator=True)
        with patch('tournament_bot.commands.load_changelog', return_value=entries):
            await self.command.callback(self.ctx, None, True)
        self.assertIn('Latest', self.ctx.response.send_message.await_args.args[0])

    async def test_non_admin_and_dm_cannot_publish(self):
        for guild_id in (1, None):
            with self.subTest(guild_id=guild_id):
                self.ctx.guild_id = guild_id
                with patch('tournament_bot.commands.load_changelog') as load:
                    await self.command.callback(self.ctx, None, True)
                load.assert_not_called()
                self.assertTrue(self.ctx.response.send_message.await_args.kwargs['ephemeral'])
                self.ctx.followup.send.assert_not_awaited()

    async def test_published_long_entry_and_errors(self):
        self.ctx.permissions = discord.Permissions(administrator=True)
        entry = '## [1.0]\n' + '@everyone 🐱' * 600
        with patch('tournament_bot.commands.load_changelog', return_value={'1.0': entry}):
            await self.command.callback(self.ctx, '1.0', True)
            first = self.ctx.response.send_message.await_args
            self.assertFalse(first.kwargs['ephemeral'])
            self.assertEqual(first.kwargs['allowed_mentions'].to_dict()['parse'], [])
            followups = self.ctx.followup.send.await_args_list
            self.assertEqual(''.join([first.args[0]] + [call.args[0] for call in followups]), entry)
            self.assertTrue(all(not call.kwargs['ephemeral'] and call.kwargs['allowed_mentions'].to_dict()['parse'] == [] for call in followups))
            self.ctx.followup.send.reset_mock()
            await self.command.callback(self.ctx, 'unknown', True)
            self.assertTrue(self.ctx.response.send_message.await_args.kwargs['ephemeral'])
            self.ctx.followup.send.assert_not_awaited()
