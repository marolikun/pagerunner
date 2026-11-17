## Summary

- What changes and why (one or two sentences per change).

## Type of change

- [ ] `feat` — new functionality
- [ ] `fix` — bug fix
- [ ] `chore` — tooling, dependencies, CI
- [ ] `docs` — documentation only
- [ ] `security` — security-relevant change

## Verification

- [ ] `ruff check .` and `black --check .` clean
- [ ] `mypy` clean
- [ ] `pytest` green locally (unit); CI runs unit + integration + coverage + gitleaks
- [ ] No secrets, tokens, personal data or real screenshots committed (synthetic fixtures only)
- [ ] Docs updated when behaviour or contracts change (`README.md`, `docs/architecture.md`)

## Notes for reviewers

- Anything non-obvious about the approach, trade-offs, or follow-ups.
