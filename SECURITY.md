# Security policy

## Reporting a vulnerability

Open the repository's [Security tab](https://github.com/AIZEN-Hado/Fisherman/security)
and choose **Report a vulnerability**. If that button is not there, open an issue
that asks for a private contact and leaves out the details.

Include the version (`fisherman --version`), what an attacker controls, and the
smallest example that shows the problem.

Fixes go to the latest version on `main`.

## What counts

Fisherman is a merge gate, so a way for the agent under test to make itself pass
is a vulnerability here, not only a bug. Examples are steering the judge or hiding
changes from an assertion.

These are by design:

- **A cases file is executable code.** `command_exit` runs its shell commands, and
  `--agent` imports a Python module. Only run suites and agents you trust, as you
  would a CI config.
- **The dashboard has no login.** It is read-only and `fisherman serve` listens on
  `127.0.0.1`, but traces can hold private prompts and data. Put it behind
  authentication before exposing it.

[docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md) lists past findings and their fixes.
