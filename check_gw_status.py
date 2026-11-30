"""Track which gameweek reports the league has been told about.

--pending-notification asks, after the push: is there a narrative on disk
that has not been announced yet? The workflow gates the Teams card on it,
and --mark-notified records the send, so a card held back because GitHub
Pages had not caught up is retried by a later run instead of being lost.

Whether there is anything to build in the first place is decided by
check_new_numbers.py, which shares the state file.
"""

import argparse
import os
from pathlib import Path

from check_new_numbers import STATE_FILE, latest_locked_event, load_state, save_state
from fpl import FPL_API
from fpl.fpl_api_protocol import FPLAPIProtocol
from fpl.weekly_report import get_narrative_path, get_season_from_bootstrap

FPL_LEAGUE_ID = "848662"


def pending_notification(
    api: FPLAPIProtocol,
    state_path: Path,
    league_id: str,
    output_dir: str = ".",
) -> tuple[int | None, str]:
    """Return (event_id, season) for a narrative that still needs announcing.

    A gameweek is pending when it is locked, its narrative exists on disk,
    and it is not already in the state file's notified_events. Returns
    (None, "") when there is nothing to send.
    """
    bootstrap = api.get_bootstrap_static()
    event_id = latest_locked_event(bootstrap["events"])
    if event_id is None:
        return None, ""

    season = get_season_from_bootstrap(bootstrap)
    if not get_narrative_path(output_dir, league_id, season, event_id).is_file():
        return None, ""

    if event_id in load_state(state_path).get("notified_events", []):
        return None, ""

    return event_id, season


def mark_notified(state_path: Path, event_id: int) -> None:
    """Record that the Teams card for a gameweek has been sent."""
    state = load_state(state_path)
    notified = set(state.get("notified_events", []))
    notified.add(event_id)
    state["notified_events"] = sorted(notified)
    save_state(state_path, state)


def _set_github_output(name: str, value: str) -> None:
    """Write a step output variable for GitHub Actions."""
    output_file = os.environ.get("GITHUB_OUTPUT")
    if output_file:
        with open(output_file, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Track which gameweek reports have been announced.",
    )
    parser.add_argument(
        "--state-file", type=str, default=STATE_FILE,
        help=f"Path to the state file. Default: {STATE_FILE}",
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument(
        "--pending-notification", action="store_true",
        help="Report whether a narrative on disk still needs a Teams card. "
             "Sets pending_notification, pending_event and pending_season.",
    )
    action.add_argument(
        "--mark-notified", type=int, default=None, metavar="GW",
        help="Record that the Teams card for this gameweek has been sent.",
    )
    parser.add_argument(
        "-l", "--league_id", type=str, default=FPL_LEAGUE_ID,
        help=f"FPL league ID, for locating narratives. Default: {FPL_LEAGUE_ID}",
    )
    parser.add_argument(
        "--output-dir", type=str, default=".",
        help="Directory holding docs/narratives/. Default: current directory.",
    )
    parser.add_argument(
        "--cache-dir", type=str, default=None,
        help="Directory for file-based API response caching.",
    )
    args = parser.parse_args()

    state_path = Path(args.state_file)

    if args.mark_notified is not None:
        mark_notified(state_path, args.mark_notified)
        print(f"Marked GW {args.mark_notified} as notified.")
        return

    cache_dir = Path(args.cache_dir) if args.cache_dir else None
    event_id, season = pending_notification(
        FPL_API(cache_dir=cache_dir), state_path, args.league_id, args.output_dir
    )
    pending = event_id is not None
    _set_github_output("pending_notification", str(pending).lower())
    _set_github_output("pending_event", str(event_id) if pending else "")
    _set_github_output("pending_season", season)
    print(f"GW {event_id} is waiting to be announced." if pending
          else "No report is waiting to be announced.")


if __name__ == "__main__":
    main()
