"""Tests for the thin check that decides whether a run has anything to do."""

import copy
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from check_new_numbers import (
    decide,
    last_report_attempt,
    latest_locked_event,
    load_state,
    save_numbers,
    save_state,
)

REPO = Path(__file__).resolve().parents[2]

MID_GAMEWEEK = datetime(2026, 11, 29, 20, 0, tzinfo=UTC)
NOON_OSLO = datetime(2026, 11, 30, 11, 0, tzinfo=UTC)
MORNING_OSLO = datetime(2026, 11, 30, 9, 30, tzinfo=UTC)


def _event(event_id: int, deadline: str, *, locked: bool = False, current: bool = False) -> dict[str, Any]:
    return {
        "id": event_id,
        "deadline_time": deadline,
        "finished": locked,
        "data_checked": locked,
        "is_current": current,
    }


def _bootstrap(*, gw12_locked: bool = False) -> dict[str, Any]:
    return {
        "events": [
            _event(11, "2026-11-21T11:00:00Z", locked=True),
            _event(12, "2026-11-27T18:30:00Z", locked=gw12_locked, current=True),
            _event(13, "2026-12-04T18:30:00Z"),
        ]
    }


def _fixtures() -> list[dict[str, Any]]:
    return [
        {"id": 1, "finished": False, "finished_provisional": True},
        {"id": 2, "finished": False, "finished_provisional": False},
    ]


def _standings(event_total: int = 6) -> dict[str, Any]:
    return {
        "last_updated_data": "2026-11-29T20:00:00Z",
        "standings": {
            "results": [
                {"entry": 1, "entry_name": "Back2back", "event_total": event_total, "total": 700 + event_total},
            ]
        },
    }


def _decide(state: dict[str, Any], now: datetime = MID_GAMEWEEK, **overrides: Any):
    inputs: dict[str, Any] = {
        "bootstrap": _bootstrap(),
        "fixtures": _fixtures(),
        "standings": [_standings()],
    }
    inputs.update(overrides)
    return decide(**inputs, state=state, now=now)


def _state_matching(**overrides: Any) -> dict[str, Any]:
    return {"numbers": _decide({}, **overrides).numbers, "notified_events": [11]}


class TestNewNumbers:
    def test_nothing_published_yet_counts_as_new(self):
        assert _decide({"notified_events": [11]}).new_numbers

    def test_same_numbers_as_published_are_not_new(self):
        assert not _decide(_state_matching()).new_numbers

    def test_points_moving_without_a_match_finishing_are_new(self):
        """FPL publishes league points hours after full time."""
        assert _decide(_state_matching(), standings=[_standings(event_total=46)]).new_numbers

    def test_a_change_in_the_second_league_is_new(self):
        state = _state_matching(standings=[_standings(), _standings()])
        assert _decide(state, standings=[_standings(), _standings(event_total=46)]).new_numbers

    def test_a_match_reaching_full_time_is_new(self):
        fixtures = _fixtures()
        fixtures[1]["finished_provisional"] = True
        assert _decide(_state_matching(), fixtures=fixtures).new_numbers

    def test_the_gameweek_locking_is_new(self):
        assert _decide(_state_matching(), bootstrap=_bootstrap(gw12_locked=True)).new_numbers

    def test_finishing_before_the_lock_is_new(self):
        """The asterisk on the dashboard follows `finished`, not the lock."""
        bootstrap = _bootstrap()
        bootstrap["events"][1]["finished"] = True
        assert _decide(_state_matching(), bootstrap=bootstrap).new_numbers

    def test_a_refreshed_timestamp_alone_is_not_new(self):
        standings = _standings()
        standings["last_updated_data"] = "2026-11-29T21:00:00Z"
        assert not _decide(_state_matching(), standings=[standings]).new_numbers

    def test_fixture_order_is_irrelevant(self):
        assert not _decide(_state_matching(), fixtures=_fixtures()[::-1]).new_numbers


class TestReportDue:
    @pytest.mark.parametrize(
        ("locked", "now", "notified", "due"),
        [
            (True, NOON_OSLO, [11], True),
            (True, MORNING_OSLO, [11], False),
            (True, NOON_OSLO, [11, 12], False),
            (False, NOON_OSLO, [11], False),
        ],
        ids=["locked", "held-until-11", "already-announced", "not-locked"],
    )
    def test_due(self, locked: bool, now: datetime, notified: list[int], due: bool):
        decision = _decide({"notified_events": notified}, now, bootstrap=_bootstrap(gw12_locked=locked))
        assert decision.report_due is due

    @pytest.mark.parametrize(("minutes_ago", "due"), [(15, False), (31, True)])
    def test_a_failing_report_is_retried_less_often_than_fpl_is_checked(self, minutes_ago: int, due: bool):
        decision = _decide(
            {"notified_events": [11]},
            NOON_OSLO,
            bootstrap=_bootstrap(gw12_locked=True),
            last_attempt=NOON_OSLO - timedelta(minutes=minutes_ago),
        )
        assert decision.report_due is due
        assert decision.keep_checking

    def test_a_recent_attempt_does_not_hold_back_the_dashboards(self):
        assert _decide({}, NOON_OSLO, last_attempt=NOON_OSLO).new_numbers

    def test_the_hold_follows_oslo_summer_time(self):
        locked = _bootstrap(gw12_locked=True)
        nine_utc_in_august = datetime(2026, 8, 25, 9, 0, tzinfo=UTC)
        assert _decide({}, nine_utc_in_august, bootstrap=locked).report_due

    def test_not_due_before_any_gameweek_locks(self):
        bootstrap = _bootstrap()
        bootstrap["events"][0] = _event(11, "2026-11-21T11:00:00Z")
        decision = _decide({}, NOON_OSLO, bootstrap=bootstrap)
        assert not decision.report_due
        assert not decision.has_locked_gameweek


class TestKeepChecking:
    @pytest.mark.parametrize(
        ("locked", "now", "notified", "keep"),
        [
            (False, MID_GAMEWEEK, [11], True),
            (True, MORNING_OSLO, [11], True),
            (True, NOON_OSLO, [11, 12], False),
            (True, datetime(2026, 12, 4, 8, 0, tzinfo=UTC), [11, 12], True),
        ],
        ids=["gameweek-open", "report-held", "between-gameweeks", "deadline-within-a-day"],
    )
    def test_keep_checking(self, locked: bool, now: datetime, notified: list[int], keep: bool):
        decision = _decide({"notified_events": notified}, now, bootstrap=_bootstrap(gw12_locked=locked))
        assert decision.keep_checking is keep

    def test_stops_after_the_season(self):
        bootstrap = {"events": [_event(38, "2027-05-23T14:00:00Z", locked=True, current=True)]}
        after = datetime(2027, 6, 1, 12, 0, tzinfo=UTC)
        assert not _decide({"notified_events": [38]}, after, bootstrap=bootstrap).keep_checking


class TestState:
    def test_saving_numbers_keeps_the_announced_gameweeks(self, tmp_path: Path):
        path = tmp_path / "state.json"
        save_state(path, {"notified_events": [10, 11]})
        save_numbers(path, "abc")
        assert load_state(path) == {"numbers": "abc", "notified_events": [10, 11]}

    def test_saving_numbers_drops_keys_nothing_reads(self, tmp_path: Path):
        path = tmp_path / "state.json"
        save_state(path, {"finished_fixtures": 120, "notified_events": [11]})
        save_numbers(path, "abc")
        assert "finished_fixtures" not in load_state(path)

    def test_missing_file_is_empty(self, tmp_path: Path):
        assert load_state(tmp_path / "nope.json") == {}


class TestLastReportAttempt:
    def test_ignores_calls_that_are_not_for_the_report(self, tmp_path: Path):
        log = tmp_path / "calls.jsonl"
        log.write_text(
            '{"time": "2026-11-30T12:00:00+00:00", "purpose": "GW12 report"}\n'
            '{"time": "2026-11-30T12:05:00+00:00", "purpose": "GW12 report (rewrite)"}\n'
            '{"time": "2026-11-30T12:09:00+00:00", "purpose": "GW12 memory"}\n',
            encoding="utf-8",
        )
        assert last_report_attempt(log) == datetime(2026, 11, 30, 12, 5, tzinfo=UTC)

    def test_no_log_yet(self, tmp_path: Path):
        assert last_report_attempt(tmp_path / "nope.jsonl") is None


def test_latest_locked_event_needs_the_lock_not_just_the_finish():
    events = copy.deepcopy(_bootstrap()["events"])
    events[1]["finished"] = True
    assert latest_locked_event(events) == 11


def test_runs_without_installed_packages(tmp_path: Path):
    """The check job runs on the runner's own Python, with nothing installed."""
    state = tmp_path / "state.json"
    script = tmp_path / "check_new_numbers.py"
    script.write_text((REPO / "check_new_numbers.py").read_text(encoding="utf-8"), encoding="utf-8")
    subprocess.run(
        [sys.executable, "-I", "-S", str(script), "--state-file", str(state), "--save", "abc"],
        check=True,
        cwd=tmp_path,
    )
    assert json.loads(state.read_text(encoding="utf-8"))["numbers"] == "abc"
