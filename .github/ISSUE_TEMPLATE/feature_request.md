---
name: Feature request
about: Propose a new capability or improvement
title: "feat: "
labels: enhancement
---

## Problem / use case

What should be possible that is not today?

## Proposed behaviour

## Autonomy stage / safety considerations

- Does this touch stage C (login/banking/payment/credentials)? Those are rejected by design.
- Does it touch captcha handling? Stage B fallback (`stage_b_required`) must stay intact.
- Outbound-only rule: no new inbound listeners.

## Acceptance criteria

- [ ]
