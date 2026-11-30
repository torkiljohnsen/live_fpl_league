"""Decide, cheaply, whether the FPL API has anything the dashboards lack.

Runs on the standard library alone, so the CI check job needs no package
installation. A fingerprint of the published numbers is kept in
.gw_state.json; a run is worth its cost only when the live fingerprint
differs, or when a locked gameweek has not been announced yet.
"""

import argparse
import gzip
import hashlib
import json
import os
import urllib.request
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

STATE_FILE = ".gw_state.json"
MODEL_CALL_LOG = "weekly_report/model_calls.jsonl"
BASE_URL = "https://fantasy.premierleague.com/api"

# The Teams card should land at lunch at the earliest, also when FPL locks
# the gameweek in the morning.
REPORT_OPENS_HOUR_OSLO = 11

# Every attempt that reaches the model costs money, so a failing report must
# not be retried as often as FPL is checked.
REPORT_RETRY_AFTER = timedelta(minutes=30)

# The backup cron may be hours late, so checking has to resume well before
# the deadline to be running when the first match ends.
RESUME_BEFORE_DEADLINE = timedelta(hours=24)


@dataclass(frozen=True)
class Decision:
    numbers: str
    new_numbers: bool
    has_locked_gameweek: bool
    report_due: bool
    keep_checking: bool


def load_state(state_path: Path) -> dict[str, Any]:
    if state_path.is_file():
        state: dict[str, Any] = json.loads(state_path.read_text(encoding="utf-8"))
        return state
    return {}


def save_state(state_path: Path, state: dict[str, Any]) -> None:
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def save_numbers(state_path: Path, numbers: str) -> None:
    notified = load_state(state_path).get("notified_events", [])
    save_state(state_path, {"numbers": numbers, "notified_events": notified})


def last_report_attempt(log_path: Path) -> datetime | None:
    if not log_path.is_file():
        return None
    calls = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    return max(
        (datetime.fromisoformat(c["time"]) for c in calls if "report" in c["purpose"]),
        default=None,
    )


def is_locked(event: dict[str, Any]) -> bool:
    """`finished` can flip before FPL's post-match review; `data_checked` marks the lock."""
    return bool(event.get("finished") and event.get("data_checked"))


def latest_locked_event(events: list[dict[str, Any]]) -> int | None:
    return max((int(e["id"]) for e in events if is_locked(e)), default=None)


def fingerprint(
    events: list[dict[str, Any]],
    fixtures: list[dict[str, Any]],
    standings: list[dict[str, Any]],
) -> str:
    # Played fixtures keep `finished: false` until the gameweek locks, so the
    # provisional flag is what signals full time.
    played = sorted(
        f["id"] for f in fixtures if f.get("finished") or f.get("finished_provisional")
    )
    content = {
        "events": [
            [e["id"], e.get("finished"), e.get("data_checked"), e.get("is_current")]
            for e in events
        ],
        "played": played,
        "standings": [s["standings"]["results"] for s in standings],
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def decide(
    bootstrap: dict[str, Any],
    fixtures: list[dict[str, Any]],
    standings: list[dict[str, Any]],
    state: dict[str, Any],
    now: datetime,
    last_attempt: datetime | None = None,
) -> Decision:
    events = bootstrap["events"]
    numbers = fingerprint(events, fixtures, standings)

    locked = latest_locked_event(events)
    unannounced = locked is not None and locked not in state.get("notified_events", [])
    attempted_recently = last_attempt is not None and now - last_attempt < REPORT_RETRY_AFTER
    oslo_hour = now.astimezone(ZoneInfo("Europe/Oslo")).hour

    started_but_unlocked = any(
        datetime.fromisoformat(e["deadline_time"]) - RESUME_BEFORE_DEADLINE <= now
        and not is_locked(e)
        for e in events
    )

    return Decision(
        numbers=numbers,
        new_numbers=numbers != state.get("numbers"),
        has_locked_gameweek=locked is not None,
        report_due=unannounced and oslo_hour >= REPORT_OPENS_HOUR_OSLO and not attempted_recently,
        keep_checking=started_but_unlocked or unannounced,
    )


def fetch(path: str) -> Any:
    request = urllib.request.Request(
        BASE_URL + path,
        headers={"User-Agent": "Mozilla/5.0", "Accept-Encoding": "gzip"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
        if response.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return json.loads(body)


def write_outputs(decision: Decision) -> None:
    lines = [
        f"{name}={str(value).lower()}" for name, value in asdict(decision).items()
    ]
    print("\n".join(lines))
    output_file = os.environ.get("GITHUB_OUTPUT")
    if output_file:
        with open(output_file, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-file", type=Path, default=Path(STATE_FILE))
    parser.add_argument(
        "-l", "--league_ids", help="Comma-separated league IDs shown on the dashboards.",
    )
    parser.add_argument(
        "--save", metavar="NUMBERS",
        help="Record the fingerprint the dashboards were just built for.",
    )
    args = parser.parse_args()

    if args.save:
        save_numbers(args.state_file, args.save)
        return
    if not args.league_ids:
        parser.error("-l/--league_ids is required unless --save is given")

    write_outputs(
        decide(
            bootstrap=fetch("/bootstrap-static/"),
            fixtures=fetch("/fixtures/"),
            standings=[
                fetch(f"/leagues-classic/{league_id}/standings/")
                for league_id in args.league_ids.split(",")
            ],
            state=load_state(args.state_file),
            now=datetime.now(UTC),
            last_attempt=last_report_attempt(Path(MODEL_CALL_LOG)),
        )
    )


if __name__ == "__main__":
    main()
