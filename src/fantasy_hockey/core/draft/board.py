"""Draft board state transitions."""

from __future__ import annotations

from fantasy_hockey.core.draft.models import DraftPick, DraftPlayerProjection, DraftSession


class DraftBoardError(ValueError):
    """Raised when a draft board mutation is invalid."""


class DraftBoardService:
    """Apply and inspect draft picks for a session."""

    def apply_pick(self, session: DraftSession, pick: DraftPick) -> DraftSession:
        """Apply a pick idempotently to the draft session."""
        existing = self.find_pick_for_player(session, pick.player_key, pick.player_name)
        if existing:
            if existing.pick_number == pick.pick_number and existing.team_key == pick.team_key:
                return session
            raise DraftBoardError(f"{pick.player_name} has already been drafted")

        expected_pick = len(session.picks) + 1
        if pick.pick_number != expected_pick:
            raise DraftBoardError(
                f"Expected pick {expected_pick}, received pick {pick.pick_number}"
            )

        session.picks.append(pick)
        session.current_pick = expected_pick + 1
        session.current_round = self.round_for_pick(session, session.current_pick)
        session.status = "in_progress"
        session.touch()
        return session

    def undo_last_pick(self, session: DraftSession) -> DraftPick:
        """Remove and return the most recent pick."""
        if not session.picks:
            raise DraftBoardError("No picks to undo")

        removed = session.picks.pop()
        session.current_pick = len(session.picks) + 1
        session.current_round = self.round_for_pick(session, session.current_pick)
        session.touch()
        return removed

    def drafted_player_keys(self, session: DraftSession) -> set[str]:
        """Return drafted player keys."""
        return {pick.player_key for pick in session.picks if pick.player_key}

    def drafted_player_names(self, session: DraftSession) -> set[str]:
        """Return drafted player names for fallback matching."""
        return {pick.player_name.lower() for pick in session.picks if pick.player_name}

    def available_players(
        self,
        session: DraftSession,
        projections: list[DraftPlayerProjection],
    ) -> list[DraftPlayerProjection]:
        """Filter projections to players not yet drafted."""
        drafted_keys = self.drafted_player_keys(session)
        drafted_names = self.drafted_player_names(session)

        available = []
        for player in projections:
            if player.player_key and player.player_key in drafted_keys:
                continue
            if player.player_name.lower() in drafted_names:
                continue
            available.append(player)
        return available

    def next_team_key(self, session: DraftSession) -> str:
        """Return the team key for the current pick in snake order."""
        if not session.draft_order:
            return ""
        index = self._snake_index(session.current_pick, session.num_teams)
        return session.draft_order[index]

    def round_for_pick(self, session: DraftSession, pick_number: int) -> int:
        """Return the one-indexed round for a pick number."""
        if session.num_teams <= 0:
            return 1
        return ((pick_number - 1) // session.num_teams) + 1

    def round_pick_for_pick(self, session: DraftSession, pick_number: int) -> int:
        """Return the one-indexed round pick for a pick number in snake order."""
        if session.num_teams <= 0:
            return pick_number

        round_number = self.round_for_pick(session, pick_number)
        offset = (pick_number - 1) % session.num_teams
        if round_number % 2 == 1:
            return offset + 1
        return session.num_teams - offset

    def find_pick_for_player(
        self,
        session: DraftSession,
        player_key: str,
        player_name: str,
    ) -> DraftPick | None:
        """Find an existing pick by player key or fallback player name."""
        normalized_name = player_name.lower()
        for pick in session.picks:
            if player_key and pick.player_key == player_key:
                return pick
            if normalized_name and pick.player_name.lower() == normalized_name:
                return pick
        return None

    def _snake_index(self, pick_number: int, num_teams: int) -> int:
        round_number = ((pick_number - 1) // num_teams) + 1
        offset = (pick_number - 1) % num_teams
        if round_number % 2 == 1:
            return offset
        return num_teams - offset - 1

