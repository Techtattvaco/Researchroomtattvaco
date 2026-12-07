# Software factory

Claude proposes, builds, reviews and repairs changes to Research Room in GitHub Actions. A person
makes two decisions: **which proposals to build** and **which pull requests to merge**. Claude
never merges and never pushes to `main`. This mirrors the product's own rule: agents only propose.

## How work flows

| Step | Who | What happens | Workflow |
|---|---|---|---|
| 1. Propose | Claude, Mondays 08:30 IST | Reads the code, changelog, tracker and reviews, and opens up to 3 issues labelled `agent-proposed` | `claude-planner.yml` |
| 2. Approve | **You** | Change the label of the issues you want built to `agent-ready`, or close the ones you don't want. You can also write your own issue and label it `agent-ready`. | — |
| 3. Build | Claude, weekdays 09:30, 13:30 and 17:30 IST | Takes the oldest `agent-ready` issue, builds it with tests on `claude/issue-<n>`, and opens a pull request that closes the issue. Never more than 2 Claude pull requests open at once. If the issue needs a decision, Claude asks on the issue and labels it `needs-decision`. | `claude-backlog.yml` |
| 4. Check | GitHub | Python tests on SQLite and on PostgreSQL, web types, lint and browser tests | `checks.yml` |
| 5. Repair | Claude | If checks fail on a `claude/` branch, Claude fixes the cause and pushes. After 2 attempts it asks a person on the pull request. | `claude-review.yml` (`fix-ci`) |
| 6. Review | Claude | Reviews every pull request against CLAUDE.md and comments. It never approves. | `claude-review.yml` (`review`) |
| 7. Merge | **You** | Read the review and merge when the checks are green | — |

Other ways in:
- Mention `@claude` in any issue or pull request comment to give Claude a task or a correction (`claude.yml`). Only people with write access can do this.
- Run **Claude backlog** by hand from the Actions tab, optionally with an issue number, to build something now.
- Dependabot opens grouped dependency updates every Monday (`.github/dependabot.yml`).

## One-time setup

1. **Install the Claude GitHub App and add the API key.** In Claude Code, run `/install-github-app`
   and choose this repository. It installs the app and adds the `ANTHROPIC_API_KEY` secret.
   The app matters: pull requests that Claude opens through it start the Checks workflow. Pull
   requests opened with the default GitHub Actions token would not.
2. **Protect `main`** (Settings → Branches → Add rule for `main`):
   - Require a pull request before merging, with 1 approval.
   - Require these status checks: *Python tests*, *Python tests (PostgreSQL)*, *Web app and browser tests*.
   - Do not allow bypassing these settings.
3. **Allow Actions to create pull requests** (Settings → Actions → General → Workflow permissions:
   "Read and write" and "Allow GitHub Actions to create and approve pull requests").

## Limits and cost

- Each Claude job has a turn limit (`--max-turns`) and a timeout.
- The build job runs at most 3 times a weekday and starts one issue per run. It starts nothing
  while 2 Claude pull requests are waiting for review.
- The planner runs once a week and files at most 3 issues.
- No job may run `pytest -m live` or call the product's AI providers. Claude's own usage is billed
  to the `ANTHROPIC_API_KEY` account. Set a monthly spend limit for that key in the Claude Console.

## Turning it off

- Disable a single workflow from the Actions tab (for example *Claude backlog*).
- To stop everything, delete the `ANTHROPIC_API_KEY` secret: every Claude job then fails at once
  and changes nothing.
