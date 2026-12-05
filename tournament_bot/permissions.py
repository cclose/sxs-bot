"""Bot administrator authorization, scoped to one Discord server."""
from .models import DomainError


def can_manage_settings(interaction):
    if not interaction.guild_id:
        return False
    if interaction.permissions.administrator or interaction.permissions.manage_channels:
        return True
    with interaction.client.repo.read() as db:
        row = db.execute('SELECT role_id FROM bot_admin_roles WHERE server_id=?', (interaction.guild_id,)).fetchone()
    return bool(row and any(role.id == row['role_id'] for role in interaction.user.roles))


def require_settings_manager(interaction):
    if not can_manage_settings(interaction):
        raise DomainError('You need the bot admin role, Manage Channel here, or server Administrator permission.')
