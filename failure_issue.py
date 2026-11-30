"""Tell the repository owner about a failed run through an assigned issue.

`open` does nothing while an issue for the same failure is already open, so
retries do not notify again. `close` closes the issues for the work this run
completed. Runs on the standard library and the gh CLI.
"""

import json
import os
import subprocess
import sys

REPORT = "Reidar's report failed"
MEMORY = "Reidar's memory is incomplete"
DASHBOARDS = "Dashboard update failed"

NEXT_STEP = {
    REPORT: (
        "The next checks retry it, about every 30 minutes, and every attempt that "
        "reaches Claude costs money. This issue closes by itself when the report "
        "is out.\n\n"
        "To stop the retries: `gh workflow disable scheduled-build.yml`"
    ),
    MEMORY: (
        "The report itself may be out; nothing retries the memory. Repair it by "
        "hand (see Failure recovery in README) and close this issue."
    ),
    DASHBOARDS: (
        "The next checks retry it. This issue closes by itself when the dashboards "
        "are updated."
    ),
}


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def open_issues() -> dict[str, int]:
    issues = json.loads(
        gh("issue", "list", "--state", "open", "--limit", "200", "--json", "number,title")
    )
    return {issue["title"]: issue["number"] for issue in issues}


def failure_title(env: dict[str, str]) -> str:
    if env.get("MEMORY_FAILED") == "true":
        return MEMORY
    return REPORT if env.get("BUILD_REPORT") == "true" else DASHBOARDS


def completed_titles(env: dict[str, str]) -> list[str]:
    titles = {REPORT: "BUILD_REPORT", DASHBOARDS: "BUILD_DASHBOARDS"}
    return [title for title, flag in titles.items() if env.get(flag) == "true"]


def main(action: str) -> None:
    env = dict(os.environ)
    run_url = f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}"
    existing = open_issues()

    if action == "open":
        title = failure_title(env)
        if title in existing:
            print(f"Already notified in #{existing[title]}.")
            return
        owner = env["GITHUB_REPOSITORY_OWNER"]
        gh(
            "issue", "create", "--title", title, "--assignee", owner,
            "--body", f"@{owner} {run_url}\n\n{NEXT_STEP[title]}",
        )
        return

    for title in completed_titles(env):
        if title in existing:
            gh("issue", "close", str(existing[title]), "--comment", f"Succeeded: {run_url}")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("open", "close"):
        sys.exit("usage: failure_issue.py open|close")
    main(sys.argv[1])
