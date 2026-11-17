# Contributing

Thanks for your interest in PageRunner. This document describes how changes are
developed, tested and merged.

## Setup

```bash
make setup          # venv + dev dependencies + editable install
pre-commit install  # ruff, black, mypy, secret scanners
```

Requires Python 3.12+.

## Workflow

1. Create a feature branch: `vibe/<short-slug>`.
2. Commit with [Conventional Commits](https://www.conventionalcommits.org)
   (`feat:`, `fix:`, `chore:`, `docs:`, `test:`, `refactor:`).
3. Open a pull request against `main` using the PR template. CI (ruff, black, mypy,
   pytest incl. integration tests, coverage, gitleaks) must be green; `main` is
   protected and requires the `test` status check.
4. Merge via **squash** (keeps history linear; head branches are auto-deleted).

## Code style

- Python 3.12+, full type hints, mypy-clean (`make type`).
- ruff + black, line length 100 (`make lint`, `make format`).
- Small, single-purpose modules under `src/pagerunner/`; contracts are pydantic
  models in `models/`; no dead code paths.

## Tests

- `make test` — unit tests (no browser needed).
- `make test-all` — additionally runs the `integration` tests against `mocksite/`
  with a real chromium (`python -m playwright install chromium`); they auto-skip
  when chromium is unavailable. CI always runs them.
- Every behaviour change needs a test; error-taxonomy changes need a parametrized
  test in `tests/test_errors.py`.

## Security rules (non-negotiable)

- Never commit secrets, tokens, cookies, profile data, screenshots with personal
  content, or real personal data. Jobs use `value_ref` only; test fixtures are
  synthetic (`.invalid` domains).
- Stage C (login/banking/payment/credentials) stays rejected in
  `inbound/validator.py` — extend its tests when touching it.
- The runner stays outbound-only: no new listeners; health endpoint loopback-only.

## Dependency updates

Dependabot opens weekly PRs (`.github/dependabot.yml`); major bumps are ignored
until the current milestone is stable. Merge only green PRs.
