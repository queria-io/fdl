# AGENTS.md

## FDL v2

The Rust CLI lives in `crates/fdl` on `main`. The root Python project is the legacy CLI. Read decision #76 in `design/decisions.md` before changing a public API or preparing 1.0.0.

- Before working on v2, read `design/overview.md` (goals, adopted standards and the whole design) and `design/decisions.md` (each decision and the open questions).
- Decide one question at a time. Record each decision in `design/decisions.md` and `design/decisions.ja.md` in the same change, and update the overview when the design changes.
- When the implementation needs something the decisions do not cover, record it as a decision or an open question instead of leaving it only in code.

- For packaging, version resolution, table access or retention, read [the package design](design/package-core.md) ([日本語](design/package-core.ja.md)) first. Separate the target contract from current writer behavior. Keep the remaining work and the two language versions in sync. Check [the pinned catalog acceptance criteria](design/package-core.md#first-acceptance-test) when changing the read path.
