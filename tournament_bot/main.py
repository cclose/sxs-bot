import argparse
import asyncio
import logging
import os
import time
from importlib.metadata import PackageNotFoundError, version

import discord
from discord import app_commands
from discord.ext import commands

from .commands import ProfileCommands, QueueCommands, RouletteCommands, TeamCommands, TournamentCommands, SettingsCommands, TestCommands, guide, changelog
from .repository import Repository
from .dm import Preferences, Profiles
from .audit import AuditService
from .owner import handle_owner
from .services import PlayerService, TeamService, TournamentService, SettingsService, FixtureService
from .registration import sync_command

log = logging.getLogger(__name__)


def installed_version():
    try:
        return version('sxs-bot')
    except PackageNotFoundError:
        return 'unknown'


class TournamentBot(commands.Bot):
    def __init__(self, db_path, build_version=None):
        self.started_monotonic = time.monotonic()
        self.build_version = build_version if build_version is not None else installed_version()
        intents = discord.Intents.default()
        super().__init__(command_prefix=commands.when_mentioned, intents=intents, help_command=None)
        self.tree.on_error = self.on_command_error
        repo = Repository(db_path)
        self.repo = repo
        self.startup_audited = False
        self.tree.add_command(guide)
        self.tree.add_command(changelog)
        self.tree.add_command(sync_command)
        teams = TeamService(repo)
        for group in (ProfileCommands(PlayerService(repo)), SettingsCommands(SettingsService(repo)), TestCommands(FixtureService(repo)), TournamentCommands(TournamentService(repo)), QueueCommands(teams), TeamCommands(teams), RouletteCommands(teams)):
            group.guild_only = group.name not in ('profile', 'team')
            self.tree.add_command(group)
        self.tree.add_command(Preferences())
        self.tree.add_command(Profiles())

    async def on_message(self, message):
        await handle_owner(self, message)

    async def on_ready(self):
        log.info('Bot connected as %s (id=%s); member of %d servers', self.user, self.user.id, len(self.guilds))
        if not self.startup_audited:
            AuditService(self.repo).record_startup(guild.id for guild in self.guilds)
            self.startup_audited = True
        for guild in self.guilds:
            log.info('Available server: %s (id=%s)', guild.name, guild.id)

    async def on_guild_join(self, guild):
        log.info('Joined server: %s (id=%s)', guild.name, guild.id)
        AuditService(self.repo).record('server_join', server_id=guild.id)

    async def on_guild_remove(self, guild):
        log.info('Left or lost access to server: %s (id=%s)', guild.name, guild.id)

    async def on_interaction(self, interaction):
        if interaction.type in (discord.InteractionType.application_command, discord.InteractionType.autocomplete):
            log.debug('Interaction received: type=%s command=%s command_id=%s registration_server_id=%s server_id=%s channel_id=%s user_id=%s',
                      interaction.type.name, interaction.data.get('name'), interaction.data.get('id'),
                      interaction.data.get('guild_id'), interaction.guild_id, interaction.channel_id, interaction.user.id)

    async def on_command_error(self, interaction, error):
        # Group handlers already respond to normal domain and callback errors.
        # Tree-level errors also include stale or unknown command signatures.
        command = interaction.command
        if command and command.parent and not isinstance(error, (app_commands.CommandSignatureMismatch, app_commands.CommandNotFound)):
            return
        log.error('Command dispatch failed server_id=%s channel_id=%s command_id=%s',
                  interaction.guild_id, interaction.channel_id, (interaction.data or {}).get('id'),
                  exc_info=(type(error), error, error.__traceback__))
        if interaction.type == discord.InteractionType.autocomplete:
            if not interaction.response.is_done():
                await interaction.response.autocomplete([])
            return
        message = 'Discord is showing an outdated command. Refresh Discord and select the command again.' if isinstance(error, (app_commands.CommandSignatureMismatch, app_commands.CommandNotFound)) else 'Command failed. Please try again or contact a bot manager.'
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    async def on_app_command_completion(self, interaction, command):
        log.info('Command completed: %s server_id=%s user_id=%s',
                 command.qualified_name, interaction.guild_id, interaction.user.id)


async def bootstrap_sync(bot, token):
    async with bot:
        await bot.login(token)
        commands_synced = await bot.tree.sync()
        AuditService(bot.repo).record('command_sync')
        log.info('Synchronized %d global commands', len(commands_synced))


def main():
    parser = argparse.ArgumentParser(description='SxS tournament bot')
    parser.add_argument('--sync', action='store_true', help='Sync global commands once and exit')
    args = parser.parse_args()
    level_name = os.getenv('LOG_LEVEL', 'DEBUG').upper()
    levels = {'DEBUG': logging.DEBUG, 'INFO': logging.INFO, 'WARNING': logging.WARNING,
              'ERROR': logging.ERROR, 'CRITICAL': logging.CRITICAL}
    if level_name not in levels:
        raise SystemExit('LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR, or CRITICAL.')
    logging.basicConfig(level=levels[level_name], format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    # discord.py debug logs can include interaction payloads. Keep library logs
    # at INFO so application debug logging does not expose user inputs or tokens.
    logging.getLogger('discord').setLevel(logging.INFO)
    build_version = installed_version()
    log.info('Starting bot version=%s LOG_LEVEL=%s', build_version, level_name)
    log.info('Running bot source: %s', __file__)
    token = os.getenv('DISCORD_TOKEN')
    if not token:
        raise SystemExit('Set DISCORD_TOKEN before starting the bot.')
    bot = TournamentBot(os.getenv('DATABASE_PATH', 'sxs-bot.sqlite3'), build_version=build_version)
    if args.sync:
        asyncio.run(bootstrap_sync(bot, token))
    else:
        bot.run(token, log_handler=None)


if __name__ == '__main__':
    main()
