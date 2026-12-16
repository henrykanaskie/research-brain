## Engineering Principles

    - Replace broken foundations; do not patch around them. If a fix requires adding retry loops,
    guard processes, OS-specific hacks, or >150 lines of defensive scaffolding to work around an
    existing design, STOP and propose a simpler architecture instead.
    - Question expensive constraints. If preserving backward compatibility (e.g., an in-place
    updater) is causing most of the complexity, explicitly ask whether a clean break (e.g., a one-time
    reinstall) is acceptable before writing workarounds.
    - Prefer deletion over addition. Measure progress by simplicity and lines removed as much as
    features added. Never build meta-tooling (flake trackers, custom test-ordering scripts, impact maps,
    retry harnesses) to manage symptoms of slow or flaky code/CI — fix the root cause or cut the
    complexity.
    - Diagnose flakes to their root cause. If a test times out or fails intermittently, inspect the
    exact race (e.g., stale async callbacks, service workers, shared state) rather than retrying or
    documenting it as unreliable.
    - Keep one source of truth and a clean repo. One version definition, one dependency list,
    standard package layout, no leftover worktrees or stale branches, and one cohesive change per commit
    verified by tests.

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

# Testing and CI

- Run unit/API tests locally before committing: `python scripts/run_tests.py tests -- --ignore=tests/e2e`
- CI (`.github/workflows/tests.yml`) runs two tiers:
  - **Every push / PR:** full unit & API tests (Linux + Windows), curated Chromium E2E smoke suite, and a clean slot-install smoke test.
  - **Nightly & release tags (`v*.*.*`):** full Playwright E2E suite (Chromium + WebKit), macOS & Python 3.10 platform tests, and Windows slot-installer verification.
- Never loosen a test's assertion to make a flaky test pass; fix the underlying race or isolation bug.
