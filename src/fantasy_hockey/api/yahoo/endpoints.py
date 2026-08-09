"""Yahoo Fantasy API endpoint definitions."""

from typing import Dict


class YahooEndpoints:
    """Yahoo Fantasy Sports API v2 endpoints."""

    BASE_URL = "https://fantasysports.yahooapis.com/fantasy/v2"

    @staticmethod
    def users_games() -> str:
        """Get user's active games (seasons)."""
        return f"{YahooEndpoints.BASE_URL}/users;use_login=1/games"

    @staticmethod
    def users_leagues() -> str:
        """Get user's leagues for current season."""
        return f"{YahooEndpoints.BASE_URL}/users;use_login=1/games;game_keys=nhl/leagues"

    @staticmethod
    def league(league_key: str) -> str:
        """
        Get league information.

        Args:
            league_key: Yahoo league key (e.g., '427.l.12345')
        """
        return f"{YahooEndpoints.BASE_URL}/league/{league_key}"

    @staticmethod
    def league_settings(league_key: str) -> str:
        """
        Get league settings.

        Args:
            league_key: Yahoo league key
        """
        return f"{YahooEndpoints.BASE_URL}/league/{league_key}/settings"

    @staticmethod
    def league_standings(league_key: str) -> str:
        """
        Get league standings.

        Args:
            league_key: Yahoo league key
        """
        return f"{YahooEndpoints.BASE_URL}/league/{league_key}/standings"

    @staticmethod
    def league_teams(league_key: str) -> str:
        """
        Get teams in a league.

        Args:
            league_key: Yahoo league key
        """
        return f"{YahooEndpoints.BASE_URL}/league/{league_key}/teams"

    @staticmethod
    def league_scoreboard(league_key: str, week: int = None) -> str:
        """
        Get league scoreboard for a specific week.

        Args:
            league_key: Yahoo league key
            week: Week number (current week if not specified)
        """
        url = f"{YahooEndpoints.BASE_URL}/league/{league_key}/scoreboard"
        if week:
            url += f";week={week}"
        return url

    @staticmethod
    def league_players(league_key: str, start: int = 0, count: int = 25) -> str:
        """
        Get players in a league.

        Args:
            league_key: Yahoo league key
            start: Start index for pagination
            count: Number of players to return
        """
        return f"{YahooEndpoints.BASE_URL}/league/{league_key}/players;start={start};count={count}"

    @staticmethod
    def team(team_key: str) -> str:
        """
        Get team information.

        Args:
            team_key: Yahoo team key (e.g., '427.l.12345.t.1')
        """
        return f"{YahooEndpoints.BASE_URL}/team/{team_key}"

    @staticmethod
    def team_roster(team_key: str, week: int = None) -> str:
        """
        Get team roster with player stats.

        Args:
            team_key: Yahoo team key
            week: Week number (season stats if not specified)
        """
        # Use type=week for weekly stats, type=season for season stats
        if week:
            url = f"{YahooEndpoints.BASE_URL}/team/{team_key}/roster/players/stats;type=week;week={week}"
        else:
            url = f"{YahooEndpoints.BASE_URL}/team/{team_key}/roster/players/stats;type=season"
        return url

    @staticmethod
    def team_matchup(team_key: str, week: int = None) -> str:
        """
        Get team matchup for a specific week.

        Args:
            team_key: Yahoo team key
            week: Week number (current week if not specified)
        """
        url = f"{YahooEndpoints.BASE_URL}/team/{team_key}/matchups"
        if week:
            url += f";weeks={week}"
        return url

    @staticmethod
    def team_stats(team_key: str, week: int = None) -> str:
        """
        Get team stats.

        Args:
            team_key: Yahoo team key
            week: Week number (season stats if not specified)
        """
        url = f"{YahooEndpoints.BASE_URL}/team/{team_key}/stats"
        if week:
            url += f";type=week;week={week}"
        return url

    @staticmethod
    def player(player_key: str) -> str:
        """
        Get player information.

        Args:
            player_key: Yahoo player key (e.g., '427.p.1234')
        """
        return f"{YahooEndpoints.BASE_URL}/player/{player_key}"

    @staticmethod
    def player_stats(player_key: str, week: int = None) -> str:
        """
        Get player stats.

        Args:
            player_key: Yahoo player key
            week: Week number (season stats if not specified)
        """
        url = f"{YahooEndpoints.BASE_URL}/player/{player_key}/stats"
        if week:
            url += f";type=week;week={week}"
        return url

    @staticmethod
    def players_stats(game_key: str, player_keys: list[str], week: int = None) -> str:
        """
        Get stats for multiple players.

        Args:
            game_key: Yahoo game key (e.g., '427')
            player_keys: List of player keys
            week: Week number (season stats if not specified)
        """
        players = ",".join([f"{game_key}.p.{pk}" for pk in player_keys])
        url = f"{YahooEndpoints.BASE_URL}/players;player_keys={players}/stats"
        if week:
            url += f";type=week;week={week}"
        return url

    @staticmethod
    def free_agents(league_key: str, position: str = None, status: str = "A", start: int = 0, count: int = 25) -> str:
        """
        Get free agents (available players) with stats.

        Args:
            league_key: Yahoo league key
            position: Position filter (C, LW, RW, D, G)
            status: Player status ('A' for available)
            start: Start index for pagination
            count: Number of players to return
        """
        url = f"{YahooEndpoints.BASE_URL}/league/{league_key}/players;status={status};start={start};count={count}"
        if position:
            url += f";position={position}"
        # Add /stats;type=season to get season statistics
        url += "/stats;type=season"
        return url

    @staticmethod
    def transactions(league_key: str, types: list[str] = None) -> str:
        """
        Get league transactions.

        Args:
            league_key: Yahoo league key
            types: Transaction types (add, drop, trade, commish)
        """
        url = f"{YahooEndpoints.BASE_URL}/league/{league_key}/transactions"
        if types:
            type_str = ",".join(types)
            url += f";types={type_str}"
        return url
