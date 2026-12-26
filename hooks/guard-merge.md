# guard-merge: the full rules

Reference for the `guard-merge` row in [README.md](README.md). The code is `hooks/guard-merge.py`.

## Stops when

- The PR cannot be identified (name its number)
- it is closed or a draft
- any check on its latest commit is not green or there are no checks at all (example-app also requires `gates` and `ci-required`, a release to main must be a merge commit and a feature a squash; other repos: every check green)
- the PR has no `review` and `qa` record for its exact head, in every repo (see `stage-record`; `qa` is not needed when the PR is docs-only, which `guard-merge` recomputes at merge from `gh api repos/<repo>/pulls/<n>/files` through `hooks/lane.py`: every path incl. both sides of a rename and deletions must be an allowed doc that no non-doc file references by full path, never `hooks/`, `skills/`, `station/`, `installer/templates/`, `patches/`, `.github/`, SKILL.md, CLAUDE.md, AGENTS.md, GEMINI.md; a repo adds globs with `docs_lane: {allow, never}` in `reference/projects.json`, never removing a built-in never; the check cannot see a path built in pieces in code; any error keeps `qa` required)
- a release PR (example-app: base `main`; a project whose policy sets `release_head` (for example `release/`): a matching branch into `release_base`) has no owner approval for its exact head (see `owner-approve`)
- `--admin` or `--auto` is used
- the merge goes through `gh api`
- the PROD deploy gate has not passed for the release commit
- the PR number is a shell variable (`$1`)
- the merge does not carry `--match-head-commit` with the head it checked (otherwise a commit pushed after the check could be merged)
- a command runs `owner-approve.py` as a program, or writes an `owner` record with `put(...)` (naming, diffing, compiling and testing them is fine)
- the merge command itself contains `$( )` or backticks outside single quotes (write a message as `--body "..."` or `--body-file`)

## How it reads the command and the project rules

- The merge is read as the shell reads it: quoted text with `;` `&` `|` or newlines stays one value, redirects (`2>/dev/null`, `&>x`) anywhere are understood, and a merge used as an `if`/`while` condition is checked too.
- Text inside a heredoc body that is not fed to a shell (a test or note being written) is data: only `--admin`, `--auto` and writing an `owner` record with `put(...)` still apply there (the approval hook's path written in a script is not a run of it).
- Per-repo rules (required checks, release branch, stages, deploy bases, PROD service names) live in `reference/projects.json`, one central reviewed file read by `guard-merge`, `stage-record` and `guard-prod` (a missing, malformed, duplicate-key, unknown-key or empty-stages file blocks every merge, and guard-prod blocks any command naming `prod` (case-insensitive) even with a go, other commands pass: fail closed, stage-record refuses; the judge then lists no deploy/PROD step, so fix the file first; a repo not listed gets the generic rule); a repo with no `release_base` has no release PRs.

## What to do when it stops you

Run every stage on the exact head and record it. Development PR: `gh pr merge <n> <method> --match-head-commit <head sha>`, where `<method>` depends on the project (a project whose policy sets `release_base` and no `release_head` needs `--squash` for a feature PR; a project with `release_head` merges everything with a merge commit (`--merge`); any other repo may use either). Release PR: report every gate green with the head SHA and run `stage-record.py ask <n> --sha <head>`, ask the owner, and wait for `approve release #<n>`. A project whose policy sets `release_head` (for example `release/`) in `reference/projects.json` counts only a PR from that head-branch prefix into `release_base` as a release PR needing the owner's typed approval; every other PR into `release_base` stays a development PR the manager merges.
