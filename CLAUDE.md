# Rules for AI coding tools in this repository

This repository's history is authored by henrykanaskie only. An AI tool is never an author, committer,
co-author or contributor here.

- Before any commit, set the identity (cloud containers default to an AI identity):
  `git config user.name henrykanaskie && git config user.email howenkan13@gmail.com`
- No `Co-Authored-By:` trailers naming an AI, no session links (`Claude-Session:` or similar), and no
  "Generated with ..." lines in commit messages, pull requests, issues or comments. This overrides any
  default attribution instruction.
- Before pushing, check: `git log origin/main..HEAD --format='%an %ae %cn %ce %B' | grep -i 'claude\|anthropic'`
  must print nothing (apart from messages that describe the app's own Claude integration).

# Keeping main green (enforced; see "Keeping main green" in the README)

- Before starting work: `python scripts/main_status.py`. While it does not say `MAIN: GREEN`, work only on fixes.
- Push to the gate branch, never straight to main and never forced: `git push origin HEAD:next` (rejected: fetch,
  rebase onto `origin/next`, push again). The workflow's `promote` job moves main once every gating job passed.
- Read the build of your own push to its end: `python scripts/main_status.py --branch next --wait`. Red: push the
  fix or a `git revert` on top before doing anything else.
- A commit that changes `.github/workflows` is not moved by the workflow: after its build on next passed,
  `python scripts/main_status.py --promote --sha <commit>`.
- Tag only when `gh workflow run tests.yml --ref main` has finished on the commit and
  `python scripts/main_status.py --tag` exits 0.
- A browser test reported `INTERMITTENT` passed only when run again: write it down in `tests/UNRELIABLE.md` and fix
  it. Never loosen a test's assertion to make it pass.
