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

### Fixed

- Tests wait until Postgres accepts work, not only until its port is open.
- The secret scan in CI covers the whole history and fails when the scan itself fails.
