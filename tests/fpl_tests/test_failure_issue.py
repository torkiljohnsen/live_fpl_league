"""Tests for the failure notification, run against a stand-in gh CLI."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "failure_issue.py"

FAKE_GH = """#!{python}
import json, os, sys
with open(os.environ["GH_CALLS"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1:3] == ["issue", "list"]:
    print(os.environ["OPEN_ISSUES"])
"""


def _run(
    tmp_path: Path, action: str, flags: dict[str, str], open_titles: tuple[str, ...] = ()
) -> list[list[str]]:
    gh = tmp_path / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    calls = tmp_path / "calls.jsonl"
    issues = [{"number": 60 + i, "title": t} for i, t in enumerate(open_titles)]
    subprocess.run(
        [sys.executable, str(SCRIPT), action],
        check=True,
        env={
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "GH_CALLS": str(calls),
            "OPEN_ISSUES": json.dumps(issues),
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_REPOSITORY": "owner/repo",
            "GITHUB_REPOSITORY_OWNER": "owner",
            "GITHUB_RUN_ID": "42",
            **flags,
        },
    )
    made = [json.loads(line) for line in calls.read_text(encoding="utf-8").splitlines()]
    return [call for call in made if call[1] != "list"]


@pytest.mark.parametrize(
    ("flags", "title"),
    [
        ({"BUILD_REPORT": "true", "BUILD_DASHBOARDS": "true"}, "Reidar's report failed"),
        ({"BUILD_REPORT": "false", "BUILD_DASHBOARDS": "true"}, "Dashboard update failed"),
        ({"BUILD_REPORT": "true", "MEMORY_FAILED": "true"}, "Reidar's memory is incomplete"),
    ],
    ids=["report", "dashboards", "memory"],
)
def test_a_failure_opens_an_issue_that_reaches_the_owner(
    tmp_path: Path, flags: dict[str, str], title: str
):
    [call] = _run(tmp_path, "open", flags)

    assert call[:2] == ["issue", "create"]
    assert call[call.index("--title") + 1] == title
    assert call[call.index("--assignee") + 1] == "owner"
    assert "https://github.com/owner/repo/actions/runs/42" in call[call.index("--body") + 1]


def test_a_retry_that_fails_again_stays_quiet(tmp_path: Path):
    assert _run(tmp_path, "open", {"BUILD_REPORT": "true"}, ("Reidar's report failed",)) == []


def test_a_different_failure_still_notifies(tmp_path: Path):
    calls = _run(tmp_path, "open", {"BUILD_REPORT": "true"}, ("Dashboard update failed",))
    assert len(calls) == 1


def test_success_closes_only_what_it_completed(tmp_path: Path):
    calls = _run(
        tmp_path,
        "close",
        {"BUILD_REPORT": "false", "BUILD_DASHBOARDS": "true"},
        ("Reidar's report failed", "Dashboard update failed", "Reidar's memory is incomplete", "GGW"),
    )
    assert [call[:3] for call in calls] == [["issue", "close", "61"]]


def test_memory_issue_is_left_for_a_person_to_close(tmp_path: Path):
    calls = _run(
        tmp_path,
        "close",
        {"BUILD_REPORT": "true", "BUILD_DASHBOARDS": "true"},
        ("Reidar's memory is incomplete",),
    )
    assert calls == []
