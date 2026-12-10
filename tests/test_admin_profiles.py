import tempfile
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from tournament_bot.main import TournamentBot
from tournament_bot.models import DomainError, Player
from tournament_bot.services import PlayerService, SettingsService, TeamService


class AdminProfileTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bot = TournamentBot(temp.name + '/db')
        self.bot.application_info = AsyncMock(return_value=SimpleNamespace(team=None, owner=SimpleNamespace(id=999)))
        self.guild = SimpleNamespace(id=1)
        self.actor = SimpleNamespace(id=10, bot=False, guild=self.guild, roles=[], guild_permissions=discord.Permissions.none())
        self.target = SimpleNamespace(id=20, bot=False, guild=self.guild, roles=[], guild_permissions=discord.Permissions.none())
        self.members = {10: self.actor, 20: self.target}
        self.guild.fetch_member = AsyncMock(side_effect=self.fetch_member)
        self.bot.get_guild = lambda server_id: self.guild if server_id == 1 else None
        self.command = self.bot.tree.get_command('profile').get_command('set')
        self.players = PlayerService(self.bot.repo)
        self.settings = SettingsService(self.bot.repo)
        self.settings.seed(1)
        with self.bot.repo.transaction() as db:
            db.execute('INSERT INTO user_preferences VALUES(?,?)', (10, 1))
        self.ctx = SimpleNamespace(client=self.bot, guild_id=1, guild=self.guild, user=self.actor,
                                   channel=SimpleNamespace(type=discord.ChannelType.text),
                                   permissions=discord.Permissions.none(),
                                   response=SimpleNamespace(send_message=AsyncMock()))

    async def fetch_member(self, player_id):
        if player_id not in self.members:
            raise discord.NotFound(SimpleNamespace(status=404, reason='Not Found'), 'Not found')
        return self.members[player_id]

    def dm(self):
        self.ctx.guild_id = None
        self.ctx.guild = None
        self.ctx.channel.type = discord.ChannelType.private

    async def invoke(self, **kwargs):
        await self.command.callback(self.command.binding, self.ctx, **kwargs)

    async def test_self_profile_with_omitted_and_explicit_player(self):
        await self.invoke(game_name='Hero', character_class='knight')
        await self.invoke(player=self.actor, power='2.5m')
        profile = self.players.get_player(1, 10)
        self.assertEqual((profile.game_name, profile.character_class, profile.power), ('Hero', 'Knight', '2.5M'))
        self.assertTrue(self.ctx.response.send_message.await_args.kwargs['ephemeral'])
        self.dm()
        await self.invoke(player=self.actor, game_name='DM Hero')
        self.assertEqual(self.players.get_player(1, 10).game_name, 'DM Hero')

    async def test_admin_creates_then_updates_without_overwriting_other_fields(self):
        self.ctx.permissions = discord.Permissions(manage_channels=True)
        await self.invoke(player=self.target, game_name='Target', character_class='sage', power='3M')
        original = self.players.get_player(1, 20)
        original.roles = 'DPS, Healer'
        self.players.set_player(1, original)
        await self.invoke(player=self.target, power='4M')
        player = self.players.get_player(1, 20)
        self.assertEqual((player.game_name, player.character_class, player.roles, player.power), ('Target', 'Sage', 'DPS, Healer', '4M'))
        self.assertIsNone(self.players.get_player(2, 20))
        with self.bot.repo.read() as db:
            event = db.execute("SELECT * FROM audit_events WHERE event_type='profile_update' ORDER BY id DESC").fetchone()
            self.assertEqual((event['actor_id'], event['server_id'], event['reference']), (10, 1, '20'))
        self.ctx.response.send_message.assert_awaited_with('Profile saved.', ephemeral=True)

    async def test_non_admin_cannot_edit_other_in_channel_or_dm(self):
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        self.dm()
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        self.assertIsNone(self.players.get_player(1, 20))
        with self.assertRaises(DomainError):
            self.players.update_profile(1, 20, 10, game_name='No')

    async def test_dm_admin_role_owner_and_administrator(self):
        self.dm()
        with self.bot.repo.transaction() as db:
            db.execute('INSERT INTO bot_admin_roles VALUES(1,55)')
        for method in ('server_admin', 'bot_role', 'owner'):
            with self.subTest(method=method):
                self.actor.guild_permissions = discord.Permissions(administrator=method == 'server_admin')
                self.actor.roles = [SimpleNamespace(id=55)] if method == 'bot_role' else []
                self.bot.application_info.return_value.owner.id = 10 if method == 'owner' else 999
                await self.invoke(player=self.target, game_name=method)
                self.assertEqual(self.players.get_player(1, 20).game_name, method)
        self.assertGreaterEqual(self.guild.fetch_member.await_count, 6)

    async def test_membership_errors_and_bot_targets_fail_closed(self):
        self.dm()
        self.actor.guild_permissions = discord.Permissions(administrator=True)
        self.members.pop(20)
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        self.members[20] = self.target
        self.target.bot = True
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        self.target.bot = False
        self.members.pop(10)
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        self.assertIsNone(self.players.get_player(1, 20))
        with self.bot.repo.read() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM audit_events').fetchone()[0], 0)

    async def test_mismatched_membership_and_dm_channel_manager_are_rejected(self):
        self.dm()
        self.actor.guild_permissions = discord.Permissions(manage_channels=True)
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        self.actor.guild_permissions = discord.Permissions(administrator=True)
        self.guild.fetch_member.side_effect = [self.target]
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        self.guild.fetch_member.side_effect = [self.actor, SimpleNamespace(id=20, bot=False, guild=SimpleNamespace(id=2))]
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        self.assertIsNone(self.players.get_player(1, 20))

    async def test_invalid_fields_and_audit_failure_roll_back(self):
        self.ctx.permissions = discord.Permissions(administrator=True)
        for args in ({'character_class': 'Unknown'}, {'power': 'bad'}, {'game_guild': 'Unknown'}, {'game_server': 'Unknown'}):
            with self.subTest(args=args), self.assertRaises(DomainError):
                await self.invoke(player=self.target, game_name='No', **args)
        self.assertIsNone(self.players.get_player(1, 20))
        with self.bot.repo.transaction() as db:
            db.execute("CREATE TRIGGER fail_profile_audit BEFORE INSERT ON audit_events BEGIN SELECT RAISE(ABORT, 'failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            await self.invoke(player=self.target, game_name='No')
        self.assertIsNone(self.players.get_player(1, 20))

    async def test_admin_paths_in_server_and_channel_override(self):
        with self.bot.repo.transaction() as db:
            db.execute('INSERT INTO bot_admin_roles VALUES(1,55)')
        for method in ('administrator', 'channel_manager', 'bot_role', 'owner'):
            with self.subTest(method=method):
                self.ctx.permissions = discord.Permissions(administrator=method == 'administrator', manage_channels=method == 'channel_manager')
                self.actor.roles = [SimpleNamespace(id=55)] if method == 'bot_role' else []
                self.bot.application_info.return_value.owner.id = 10 if method == 'owner' else 999
                await self.invoke(player=self.target, game_name=method)
                self.assertEqual(self.players.get_player(1, 20).game_name, method)
        self.ctx.permissions = discord.Permissions.none()
        self.actor.roles = []
        self.actor.guild_permissions = discord.Permissions(manage_channels=True)
        self.bot.application_info.return_value.owner.id = 999
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='denied by channel')

    async def test_dm_selection_context_and_lookup_failures_leave_profile_unchanged(self):
        self.dm()
        self.actor.guild_permissions = discord.Permissions(administrator=True)
        with self.bot.repo.transaction() as db:
            db.execute('DELETE FROM user_preferences WHERE discord_id=10')
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        with self.bot.repo.transaction() as db:
            db.execute('INSERT INTO user_preferences VALUES(10,2)')
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        with self.bot.repo.transaction() as db:
            db.execute('UPDATE user_preferences SET server_id=1 WHERE discord_id=10')
        self.ctx.channel.type = discord.ChannelType.group
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        self.ctx.channel.type = discord.ChannelType.private
        response = SimpleNamespace(status=503, reason='Unavailable')
        self.guild.fetch_member.side_effect = discord.HTTPException(response, 'Unavailable')
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        self.guild.fetch_member.side_effect = [self.actor, discord.HTTPException(response, 'Unavailable')]
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='No')
        self.assertIsNone(self.players.get_player(1, 20))
        with self.bot.repo.read() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM audit_events').fetchone()[0], 0)

    async def test_failed_update_leaves_existing_profile_and_preview_intact(self):
        self.players.set_player(1, Player(20, game_name='Existing', roles='Healer', power='2M'))
        teams = TeamService(self.bot.repo)
        for player in (20, 21, 22, 23):
            teams.join_queue(1, '4v4', player)
        groups, _ = teams.preview(1, '4v4')
        self.ctx.permissions = discord.Permissions(administrator=True)
        with self.assertRaises(DomainError):
            await self.invoke(player=self.target, game_name='Changed', power='invalid')
        profile = self.players.get_player(1, 20)
        self.assertEqual((profile.game_name, profile.roles, profile.power), ('Existing', 'Healer', '2M'))
        self.assertEqual(teams.confirm(1, '4v4'), groups)

    async def test_audit_failure_preserves_existing_profile_and_preview(self):
        self.players.set_player(1, Player(20, game_name='Existing'))
        teams = TeamService(self.bot.repo)
        for player in (20, 21, 22, 23):
            teams.join_queue(1, '4v4', player)
        groups, _ = teams.preview(1, '4v4')
        self.ctx.permissions = discord.Permissions(administrator=True)
        with self.bot.repo.transaction() as db:
            db.execute("CREATE TRIGGER fail_update_audit BEFORE INSERT ON audit_events WHEN NEW.event_type='profile_update' BEGIN SELECT RAISE(ABORT, 'failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            await self.invoke(player=self.target, game_name='Changed')
        self.assertEqual(self.players.get_player(1, 20).game_name, 'Existing')
        self.assertEqual(teams.confirm(1, '4v4'), groups)

    async def test_admin_update_invalidates_queued_player_preview(self):
        teams = TeamService(self.bot.repo)
        for player in (20, 21, 22, 23):
            teams.join_queue(1, '4v4', player)
        teams.preview(1, '4v4')
        self.ctx.permissions = discord.Permissions(manage_channels=True)
        await self.invoke(player=self.target, game_name='Target')
        with self.assertRaises(DomainError):
            teams.confirm(1, '4v4')

    def test_published_player_option_is_optional_user(self):
        payload = self.command.to_dict(self.bot.tree)
        player = next(option for option in payload['options'] if option['name'] == 'player')
        self.assertEqual(player['type'], 6)
        self.assertFalse(player.get('required', False))
        self.assertIn('admins only', player['description'])
        classes = next(option for option in payload['options'] if option['name'] == 'character_class')
        self.assertTrue(classes.get('autocomplete'))
