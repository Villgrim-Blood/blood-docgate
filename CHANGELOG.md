# Changelog

## 0.2.0-rc.1 — 2027-01-01

- Check-only compatibility matrices across explicit, distinct Blood 0.0.29 and 0.0.30 executables.
- Single captured source/context snapshot with SHA-256 provenance and per-snippet lane diagnostics.
- Fail-closed gate for real typecheck drift, compiler protocol contradictions, executable changes, invalid toolchains, malformed fences and deferred tests (unless explicitly excluded).
- Added genuine ownership drift examples from the 0.0.30 release change, dedicated matrix integration tests and dual-toolchain CI job.
- Retained the original single-compiler CLI/report schema; malformed or contradictory compiler verdicts are now tool errors instead of source rejections.

## 0.1.0-rc.1 — 2027-01-01

- Native Blood fence scanner for Markdown and consecutive `///` doc comments.
- Explicit check, no_run, run, test, and ignore modes; deterministic line coordinates.
- Real compiler typechecks, explicit trusted execution, and remapped diagnostics.
- Check-only dependency-free source-context mode.
- Bounded inputs, subprocess deadlines, JSON reports, and exact-version CI matrix.
- Experimental Linux x86_64 release for Blood 0.0.29 and 0.0.30.
