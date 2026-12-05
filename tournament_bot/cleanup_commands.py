"""Remove this bot's duplicate server-specific command registrations."""
import argparse
import asyncio
import os

import discord
from discord import app_commands


class CleanupClient(discord.Client):
    def __init__(self, guild_ids):
        super().__init__(intents=discord.Intents.none())
        self.tree = app_commands.CommandTree(self)
        self.guild_ids = guild_ids

    async def setup_hook(self):
        global_commands = await self.tree.fetch_commands()
        global_keys = {(command.name, command.type) for command in global_commands}
        if not global_keys:
            raise RuntimeError('No global commands are registered; refusing to remove server commands.')
        print(f'Found {len(global_keys)} global command groups.')
        for guild_id in self.guild_ids:
            guild = discord.Object(id=guild_id)
            local_commands = await self.tree.fetch_commands(guild=guild)
            duplicates = [c for c in local_commands if (c.name, c.type) in global_keys]
            for command in duplicates:
                await command.delete()
                print(f'Removed server-specific /{command.name} from {guild_id}.')
            print(f'Server {guild_id}: removed {len(duplicates)} duplicate commands; kept {len(local_commands) - len(duplicates)} non-duplicates.')
        await self.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('server_ids', nargs='+', type=int, help='Discord server IDs to clean')
    args = parser.parse_args()
    token = os.environ.get('DISCORD_TOKEN')
    if not token:
        parser.error('DISCORD_TOKEN must be set in the environment')
    async def cleanup():
        async with CleanupClient(args.server_ids) as client:
            # Login runs setup_hook and cleanup. No Gateway connection is needed.
            await client.login(token)
    asyncio.run(cleanup())


if __name__ == '__main__':
    main()
