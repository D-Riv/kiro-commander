# Security policy

## Reporting a vulnerability
Please report security problems privately, not in a public issue: open a
[private vulnerability report](https://github.com/D-Riv/kiro-commander/security/advisories/new) on GitHub.
Include what you found, how to reproduce it, and the version (`git rev-parse --short HEAD`).

## Scope
This is a local tool that runs AI agents with shell access as the person using it. In scope: a way around the agents'
deny rules or guard hooks, a secret leaking into logs, chat or a PR, the installer or `kc update` doing something it
does not say, or a script that can be made to run attacker-controlled input. See "Security model" in the README.

## Never post secrets
Do not paste tokens, `.env` files or `secrets.env` into an issue, even to show a bug. Rotate anything you did.
