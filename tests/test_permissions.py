import tempfile
import unittest
from itertools import product
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from tournament_bot.models import DomainError
from tournament_bot.permissions import can_manage_settings, require_settings_manager
from tournament_bot.repository import Repository


class AdminPermissionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Repository(temp.name + '/db')
        self.guild = SimpleNamespace(id=1)
        self.member = SimpleNamespace(id=10, guild=self.guild, roles=[], guild_permissions=discord.Permissions.none())
        self.client = SimpleNamespace(repo=self.repo, application_info=AsyncMock(return_value=SimpleNamespace(team=None, owner=SimpleNamespace(id=999))))
        self.interaction = SimpleNamespace(client=self.client, user=self.member, guild_id=1,
                                           channel=SimpleNamespace(type=discord.ChannelType.text),
                                           permissions=discord.Permissions.none())

    def set_role(self, server_id=1, role_id=55):
        with self.repo.transaction() as db:
            db.execute('INSERT OR REPLACE INTO bot_admin_roles VALUES(?,?)', (server_id, role_id))

    async def test_server_channel_permission_matrix(self):
        self.set_role()
        for name, administrator, manager, roles, owner, expected in [
            ('ordinary', False, False, [], 999, False),
            ('server administrator', True, False, [], 999, True),
            ('channel manager', False, True, [], 999, True),
            ('configured role', False, False, [55], 999, True),
            ('application owner', False, False, [], 10, True),
            ('unrelated role', False, False, [56], 999, False),
            ('multiple grants', True, True, [55], 10, True),
        ]:
            with self.subTest(name=name):
                self.interaction.permissions = discord.Permissions(administrator=administrator, manage_channels=manager)
                self.member.roles = [SimpleNamespace(id=role) for role in roles]
                self.client.application_info.return_value.owner.id = owner
                self.assertEqual(await can_manage_settings(self.interaction), expected)

    async def test_channel_override_and_no_effective_permissions(self):
        self.member.guild_permissions = discord.Permissions(manage_channels=True)
        self.assertFalse(await can_manage_settings(self.interaction))
        self.interaction.permissions = discord.Permissions(manage_channels=True)
        self.assertTrue(await can_manage_settings(self.interaction))
        self.interaction.permissions = None
        self.assertFalse(await can_manage_settings(self.interaction))

    async def test_role_is_server_scoped_and_revocable(self):
        self.set_role(1)
        self.member.roles = [SimpleNamespace(id=55)]
        self.assertTrue(await can_manage_settings(self.interaction))
        self.interaction.guild_id = 2
        self.assertFalse(await can_manage_settings(self.interaction))
        self.interaction.guild_id = 1
        with self.repo.transaction() as db:
            db.execute('DELETE FROM bot_admin_roles WHERE server_id=1')
        self.assertFalse(await can_manage_settings(self.interaction))

    async def test_dm_permission_matrix(self):
        self.interaction.guild_id = None
        self.interaction.channel.type = discord.ChannelType.private
        self.set_role()
        for name, administrator, manager, roles, owner, expected in [
            ('ordinary', False, False, [], 999, False),
            ('server administrator or owner', True, False, [], 999, True),
            ('channel manager alone', False, True, [], 999, False),
            ('configured role', False, False, [55], 999, True),
            ('application owner', False, False, [], 10, True),
            ('unrelated role', False, False, [56], 999, False),
        ]:
            with self.subTest(name=name):
                self.member.guild_permissions = discord.Permissions(administrator=administrator, manage_channels=manager)
                self.member.roles = [SimpleNamespace(id=role) for role in roles]
                self.client.application_info.return_value.owner.id = owner
                self.assertEqual(await can_manage_settings(self.interaction, guild=self.guild, member=self.member), expected)

    async def test_all_grant_combinations_in_both_contexts(self):
        self.set_role()
        for dm, administrator, manager, role, owner in product((False, True), repeat=5):
            with self.subTest(dm=dm, administrator=administrator, manager=manager, role=role, owner=owner):
                self.interaction.guild_id = None if dm else 1
                self.interaction.channel.type = discord.ChannelType.private if dm else discord.ChannelType.text
                self.interaction.permissions = discord.Permissions(administrator=administrator, manage_channels=manager)
                self.member.guild_permissions = discord.Permissions(administrator=administrator, manage_channels=manager)
                self.member.roles = [SimpleNamespace(id=55)] if role else []
                self.client.application_info.return_value.owner.id = 10 if owner else 999
                kwargs = {'guild': self.guild, 'member': self.member} if dm else {}
                result = await can_manage_settings(self.interaction, **kwargs)
                self.assertEqual(result, administrator or role or owner or (manager and not dm))

    async def test_dm_rejects_unverified_mismatched_or_wrong_context(self):
        self.interaction.guild_id = None
        self.interaction.channel.type = discord.ChannelType.private
        self.member.guild_permissions = discord.Permissions(administrator=True)
        self.assertFalse(await can_manage_settings(self.interaction))
        self.assertFalse(await can_manage_settings(self.interaction, guild=self.guild))
        other_member = SimpleNamespace(id=99, guild=self.guild, roles=[], guild_permissions=discord.Permissions(administrator=True))
        self.assertFalse(await can_manage_settings(self.interaction, guild=self.guild, member=other_member))
        other_member.guild = None
        self.assertFalse(await can_manage_settings(self.interaction, guild=self.guild, member=other_member))
        self.assertFalse(await can_manage_settings(self.interaction, guild=SimpleNamespace(id=2), member=self.member))
        for channel in (None, SimpleNamespace(type=discord.ChannelType.group), SimpleNamespace(type=discord.ChannelType.text)):
            self.interaction.channel = channel
            self.assertFalse(await can_manage_settings(self.interaction, guild=self.guild, member=self.member))
        self.interaction.channel = SimpleNamespace(type=discord.ChannelType.private)
        self.interaction.guild_id = 1
        self.assertFalse(await can_manage_settings(self.interaction, guild=self.guild, member=self.member))

    async def test_owner_failure_and_team_owned_application_fail_closed(self):
        self.client.application_info.return_value.owner.id = 10
        self.client.application_info.return_value.team = object()
        self.assertFalse(await can_manage_settings(self.interaction))
        self.client.application_info.return_value.team = None
        self.client.application_info.return_value.owner = None
        self.assertFalse(await can_manage_settings(self.interaction))
        self.client.application_info.side_effect = discord.HTTPException(SimpleNamespace(status=503, reason='Unavailable'), 'Unavailable')
        self.assertFalse(await can_manage_settings(self.interaction))
        with self.assertRaises(DomainError):
            await require_settings_manager(self.interaction)
        self.interaction.permissions = discord.Permissions(manage_channels=True)
        self.assertTrue(await can_manage_settings(self.interaction))
