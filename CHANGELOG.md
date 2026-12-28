# Changelog

This file follows [Keep a Changelog](https://keepachangelog.com) and
[Semantic Versioning](https://semver.org).

## Unreleased

### Added

- Plan: scope, targets, architecture, threat model, decisions and milestones.
- Experiments for added delay, spending caps and OpenAI compatibility.
- Five security demos based on real incidents.
- Plan for failover to a backup provider, an audit log and cost per app.
- Measurement of how long a reservation takes in Postgres.
- Order of work for the MVP, with rules for sessions that work at the same time.
- Plan for limits on use and for deleting an account, because anyone can sign up.
- Backend base: control API and gateway start, check their settings and report their health.
- Database changes that can be applied and undone, with tables for workspaces and keys.
- First complete call: gateway key, spending cap, OpenAI-compatible provider, streaming.
- Provider keys are locked with a key pair and tied to their owner.

### Fixed

- Tests wait until Postgres accepts work, not only until its port is open.
- The secret scan in CI covers the whole history and fails when the scan itself fails.
