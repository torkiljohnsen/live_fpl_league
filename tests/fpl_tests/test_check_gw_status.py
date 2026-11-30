"""Tests for check_gw_status module."""

from pathlib import Path
from typing import Any

from check_gw_status import mark_notified, pending_notification
from check_new_numbers import load_state, save_state


class StubAPI:
    """Stub API returning configurable bootstrap and fixtures data."""

    def __init__(
        self,
        finished_fixture_count: int = 0,
        total_fixture_count: int = 0,
        finished_event_count: int = 0,
        total_event_count: int = 1,
    ):
        # Build fixtures
        self._fixtures = []
        for i in range(finished_fixture_count):
            self._fixtures.append({"id": i + 1, "finished": True})
        for i in range(total_fixture_count - finished_fixture_count):
            self._fixtures.append({"id": finished_fixture_count + i + 1, "finished": False})

        # Build events
        events = []
        for i in range(total_event_count):
            events.append({
                "id": i + 1,
                "finished": i < finished_event_count,
                "data_checked": i < finished_event_count,
                "is_current": i == finished_event_count,
                "deadline_time": "2025-08-16T10:00:00Z",
            })
        self._bootstrap = {"events": events}

    def get_bootstrap_static(self) -> dict[str, Any]:
        return self._bootstrap

    def get_fixtures(self, event_id: int | None = None) -> list[dict[str, Any]]:
        return self._fixtures

    # Protocol stubs (unused by check_gw_status)
    def get_league_standings(self, league_id: str) -> dict[str, Any]:
        return {}

    def get_team(self, team_id: str) -> dict[str, Any]:
        return {}

    def get_team_history(self, team_id: str) -> dict[str, Any]:
        return {}

    def get_team_picks(self, team_id: str, event_id: str) -> dict[str, Any]:
        return {}

    def get_transfers(self, team_id: str) -> list[dict[str, Any]]:
        return []

    def get_event_live(self, event_id: str) -> dict[str, Any]:
        return {}


def _write_narrative(root: Path, season: str, league_id: str, gw: int) -> None:
    path = root / "docs" / "narratives" / season / league_id / f"gw{gw}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Reidar\n", encoding="utf-8")


class TestPendingNotification:
    """The Teams card is gated on a narrative existing but not yet announced."""

    SEASON = "2025-26"
    LEAGUE = "848662"

    def test_pending_when_narrative_exists_and_is_unannounced(self, tmp_path):
        api = StubAPI(finished_event_count=2, total_event_count=38)
        _write_narrative(tmp_path, self.SEASON, self.LEAGUE, 2)

        event_id, season = pending_notification(
            api, tmp_path / "state.json", self.LEAGUE, str(tmp_path)
        )

        assert event_id == 2
        assert season == self.SEASON

    def test_not_pending_once_marked_notified(self, tmp_path):
        api = StubAPI(finished_event_count=2, total_event_count=38)
        _write_narrative(tmp_path, self.SEASON, self.LEAGUE, 2)
        state_path = tmp_path / "state.json"
        save_state(state_path, {"notified_events": [1, 2]})

        assert pending_notification(
            api, state_path, self.LEAGUE, str(tmp_path)
        ) == (None, "")

    def test_not_pending_while_the_narrative_is_still_being_written(self, tmp_path):
        """The gameweek is locked but generate_narrative.py has not run yet."""
        api = StubAPI(finished_event_count=2, total_event_count=38)

        assert pending_notification(
            api, tmp_path / "state.json", self.LEAGUE, str(tmp_path)
        ) == (None, "")

    def test_not_pending_before_any_gameweek_locks(self, tmp_path):
        api = StubAPI(finished_event_count=0, total_event_count=38)

        assert pending_notification(
            api, tmp_path / "state.json", self.LEAGUE, str(tmp_path)
        ) == (None, "")

    def test_a_new_gameweek_is_pending_even_though_earlier_ones_were_sent(self, tmp_path):
        api = StubAPI(finished_event_count=3, total_event_count=38)
        _write_narrative(tmp_path, self.SEASON, self.LEAGUE, 3)
        state_path = tmp_path / "state.json"
        save_state(state_path, {"notified_events": [1, 2]})

        event_id, _ = pending_notification(
            api, state_path, self.LEAGUE, str(tmp_path)
        )

        assert event_id == 3


class TestMarkNotified:
    """Marking is what stops the next hourly run from sending a duplicate."""

    def test_records_the_gameweek(self, tmp_path):
        state_path = tmp_path / "state.json"
        save_state(state_path, {"numbers": "abc"})

        mark_notified(state_path, 2)

        assert load_state(state_path)["notified_events"] == [2]

    def test_keeps_the_numbers_it_shares_the_file_with(self, tmp_path):
        state_path = tmp_path / "state.json"
        save_state(state_path, {"numbers": "abc"})

        mark_notified(state_path, 2)

        assert load_state(state_path)["numbers"] == "abc"

    def test_is_idempotent(self, tmp_path):
        state_path = tmp_path / "state.json"
        mark_notified(state_path, 2)
        mark_notified(state_path, 2)

        assert load_state(state_path)["notified_events"] == [2]

    def test_accumulates_across_gameweeks_in_order(self, tmp_path):
        state_path = tmp_path / "state.json"
        for gw in (2, 1, 3):
            mark_notified(state_path, gw)

        assert load_state(state_path)["notified_events"] == [1, 2, 3]
