from dataclasses import dataclass, field


class DomainError(Exception):
    """An expected, user-facing failure."""


@dataclass
class Player:
    discord_id: int
    game_name: str = ""
    character_class: str = ""
    roles: str = ""
    power: str | None = None
    guild: str = ""
    server: str = ""


@dataclass
class Team:
    id: int
    tournament_id: int
    name: str
    captain_id: int | None
    max_size: int
    players: list[int] = field(default_factory=list)

    def add_player(self, player: Player) -> None:
        if player.discord_id in self.players:
            raise DomainError("That player is already on this team.")
        if len(self.players) >= self.max_size:
            raise DomainError("That team is full.")
        self.players.append(player.discord_id)


@dataclass
class Tournament:
    id: int
    server_id: int
    name: str
    team_size: int
    deadline: str | None = None
    status: str = "open"
