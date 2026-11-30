# live_fpl_league
A static HTML dashboard generator for Fantasy Premier League mini-leagues, showing live standings, gameweek history, and rank progression.

See [Live standings](https://torkiljohnsen.github.io/live_fpl_league/)

## Table of Contents

- [Usage](#usage)
  - [Quick Start](#quick-start)
  - [Command-Line Options](#command-line-options)
  - [Output Files](#output-files)
- [Weekly Report (Reidar's Rapport)](#weekly-report-reidars-rapport)
  - [Setup](#setup)
  - [Usage](#usage-1)
  - [Output](#output)
- [GitHub Actions (Hourly Workflow)](#github-actions-hourly-workflow)
  - [How it works](#how-it-works)
  - [Required secrets](#required-secrets)
  - [Failure recovery](#failure-recovery)
- [Development Setup](#development-setup)
  - [Environment Setup](#environment-setup)
  - [Running Tests](#running-tests)
  - [Development Mode and Sample Data](#development-mode-and-sample-data)

## Usage

### Quick Start

Generate all dashboard views for the default league:
```bash
python generate_html.py
```

Generate for a specific league:
```bash
python generate_html.py -l 848662
```

### Command-Line Options

View all available options:
```bash
python generate_html.py --help
```

**Basic options:**
- `-l, --league_id` - FPL league ID(s). Can be comma-separated or repeated. Default: 848662
- `-o, --output` - Which view to generate: `standings`, `gw_history`, `ranking_progression`, or `ALL` (default)
- `-j, --join_code` - Optional league join code to display
- `--dev` - Use sample data instead of live FPL API (outputs have `-dev.html` suffix)

**Examples:**
```bash
# Generate all views for default league
python generate_html.py

# Generate all views for specific league
python generate_html.py -l 848662

# Generate only ranking progression chart
python generate_html.py -o ranking_progression

# Multiple leagues (comma-separated)
python generate_html.py -l 848662,538233

# Multiple leagues (repeated flag)
python generate_html.py -l 848662 -l 538233

# Use sample data (dev mode)
python generate_html.py --dev
```

### Output Files

Generated HTML files are saved to the `docs/` directory:
- `league_standings_{league_id}.html` - Current league standings table
- `league_gameweek_history_{league_id}.html` - Historical performance grid
- `ranking_progression_{league_id}.html` - Rank progression chart over time

When using `--dev` mode, files are suffixed with `-dev.html` (e.g., `league_standings_848662-dev.html`)

## Weekly Report (Reidar's Rapport)

The weekly report system generates entertaining Norwegian-language narratives for each FPL gameweek, written in the voice of "Reidar" — a fictional commentator with strong opinions.

### Setup

The narrative generator requires an Anthropic API key:

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
```

On Windows (PowerShell):
```powershell
$env:ANTHROPIC_API_KEY = "sk-ant-..."
```

The model and token limits live in [`fpl/claude_api.py`](fpl/claude_api.py) (currently `claude-sonnet-5`). Each gameweek costs two calls — the narrative (~33k input, ~2k output) and the memory update (~25k input, ~6k output) — which works out to roughly $0.30 per gameweek, or $10-12 for a full 38-gameweek season.

### Usage

```bash
# Generate report + narrative for a specific gameweek
python generate_weekly_report.py -l 848662 -e 10 --narrative

# Generate report only (no narrative, no API key needed)
python generate_weekly_report.py -l 848662 -e 10

# Skip if report already exists (used in CI to avoid duplicates)
python generate_weekly_report.py -l 848662 --narrative --skip-existing

# Generate narrative with Teams notification
python generate_weekly_report.py -l 848662 -e 10 --narrative --notify-teams

# Dev mode with sample data
python generate_weekly_report.py --dev
```

The `--narrative` flag writes a Markdown narrative to `docs/narratives/{season}/{league_id}/gw{N}.md`, viewable at `reidars_rapport.html?gw={N}` on GitHub Pages.

The `--notify-teams` flag posts a Teams Adaptive Card with a teaser and link to the article. Requires the `TEAMS_WEBHOOK_URL` environment variable.

### Output

All weekly report artifacts are stored under `weekly_report/`:

- `weekly_report/reports/{league_id}/{season}/gw{N}.json` — Structured gameweek data
- `weekly_report/narratives/{league_id}/{season}/gw{N}.md` — Generated narratives
- `weekly_report/reidar_memory/{league_id}/{season}/` — Persistent memory (manager profiles, season arc, GW summaries)

Narrative Markdown files are written to `docs/narratives/{season}/{league_id}/gw{N}.md`, rendered client-side at `reidars_rapport.html?gw={N}`.

## Seasons and Leagues

Rolling the project over to a new season: [`docs/SEASON_ROLLOVER.md`](docs/SEASON_ROLLOVER.md).

The leagues followed each season are listed in [`leagues.json`](leagues.json), newest season first. `generate_index.py` uses it to group the dashboards on `docs/index.html` under a heading per season, so previous seasons stay published as an archive below the current one.

Current season (2026-27): `848662` (Sinkaberg The Office — the league Reidar writes about) and `538233` (Sinkaberg Superliga).

**Starting a new season:**
1. Add a season entry at the top of `leagues.json` with the new league IDs.
2. Update the league IDs in `.github/workflows/scheduled-build.yml` (dashboards take both leagues, report/narrative/notification take the report league).
3. Update `SEASONS` and `CURRENT_SEASON` in [`docs/reidars_rapport.html`](docs/reidars_rapport.html).
4. Reset `.gw_state.json` to `{}` — gameweek numbers restart each season, so last season's `notified_events` would suppress every Teams card.
5. Re-enable the `schedule:` block in the workflow if it was commented out for the off-season.
6. Optionally seed `weekly_report/reidar_memory/{league_id}/{season}/` with carried-over manager profiles and a season arc, so Reidar keeps his history of returning managers.

Archived seasons stay readable: `reidars_rapport.html?season=2025-26&gw=30` serves last season's narratives from `docs/narratives/`.

## GitHub Actions (Hourly Workflow)

The workflow `.github/workflows/scheduled-build.yml` checks FPL for new numbers and builds only when there are some. It can also be triggered manually via `workflow_dispatch`.

### How it works

1. **`check`** — `check_new_numbers.py` runs on the runner's own Python with nothing installed. It fingerprints the league standings, played fixtures and gameweek status, and compares with `.gw_state.json`. Nothing new: the run stops here.
2. **`update-dashboard`** — runs only when needed:
   - *New numbers:* rebuilds and publishes the dashboards and index.
   - *Locked gameweek not announced yet, after 11:00 Oslo:* report JSON, narrative and Teams card. The dashboards are published first, so a failing report cannot hold them back.
3. **`next-check`** — queues the next check while a gameweek is open (from 24 hours before the deadline until the report is announced). The wait is the wait timer on the `next-check` environment, which does not occupy a runner.

The cron is a backup that restarts the chain, since GitHub may delay or drop scheduled runs.

Manual dispatch rebuilds everything unconditionally, including the report before 11:00. Choose `mode: check` to build only what is new. Either way the run shows as *waiting* afterwards, while its `next-check` timer runs.

### Required environment

`next-check` must have a wait timer, which also sets how often FPL is checked. Without it the `next-check` job fails rather than loop.

```bash
gh api -X PUT repos/:owner/:repo/environments/next-check -F wait_timer=15
```

### Required secrets

- `ANTHROPIC_API_KEY` — Claude API key (for narrative generation)
- `TEAMS_WEBHOOK_URL` — Power Automate Workflows webhook URL (for Teams notifications)

No personal access token is needed. The workflow pushes with the built-in `GITHUB_TOKEN` (`contents: write`). Because pushes made with that token don't trigger the `pages-build-deployment` workflow, the run asks for the Pages rebuild explicitly via `POST /pages/builds` (`pages: write`).

### Failure recovery

The fingerprint in `.gw_state.json` is saved with the dashboards it belongs to, and a gameweek is marked as announced only once its Teams card is sent. If a step fails, the next check finds the same work outstanding and retries it.

A failed run opens an issue assigned to the repository owner (`failure_issue.py`), once per kind of failure. Report and dashboard issues close when a later run succeeds; a memory issue is closed by hand. A failing report is retried at most every 30 minutes, without a cap.

Every model call is appended to `weekly_report/model_calls.jsonl` (tokens, of which thinking, stop reason, duration), including calls that fail. If Reidar's memory update fails, the report and card still go out and the run is marked failed at the end; nothing retries it, so repair the memory by hand from `debug/gw{N}_memory_response.txt`.

For a full manual re-run, use the **Run workflow** button on GitHub (workflow_dispatch) — this bypasses the check entirely and runs all steps.

## Development Setup

### Environment Setup

1. Create a virtual environment:
```bash
python -m venv venv
```

2. Activate the virtual environment:
   - **Windows (Git Bash)**: `source venv/Scripts/activate`
   - **Windows (Command Prompt)**: `venv\Scripts\activate`
   - **Unix/macOS**: `source venv/bin/activate`

3. Install dependencies:
```bash
pip install -r requirements.txt
```

### Running Tests

Run all tests:
```bash
pytest
```

Run tests with coverage:
```bash
pytest --cov=fpl
```

Run a specific test file:
```bash
pytest tests/fpl_tests/test_chart_generator.py
```

Run a specific test:
```bash
pytest tests/fpl_tests/test_chart_generator.py::test_empty_chart_has_proper_axes
```

### Development Mode and Sample Data

The project supports a development mode that uses cached sample data instead of making live API calls. This is useful for:
- Testing without hitting FPL API rate limits
- Working offline or with consistent test data
- Faster development iteration

#### How It Works

When `--dev` flag is used with `generate_html.py`, the FPL_API class operates in dev mode:

1. **First run**: If sample data doesn't exist, it automatically fetches from the live API and saves it to `fpl/sample_data/`
2. **Subsequent runs**: Uses the cached sample data without making API calls

Sample files follow the naming pattern: `{endpoint}_sample.json`
- `bootstrap-static_sample.json` - Global FPL data (events, chips, teams)
- `leagues-classic_{league_id}_standings_sample.json` - League standings
- `entry_{team_id}_history_sample.json` - Team gameweek history

#### Generating Sample Data

```bash
# First run generates sample data for league 848662
python generate_html.py -l 848662 --dev
# Output: [dev_mode] API called and sample generated: fpl/sample_data/leagues-classic_848662_standings_sample.json

# Subsequent runs use cached data
python generate_html.py -l 848662 --dev
# Output: [dev_mode] Sample read: fpl/sample_data/leagues-classic_848662_standings_sample.json
```

#### Refreshing Sample Data

To update sample data with fresh API data, delete the sample files and rerun with `--dev`:

```bash
rm fpl/sample_data/*_sample.json
python generate_html.py -l 848662 --dev
```