# AGENTS.md

## FDL v2

FDL v2 is designed in `design/` and implemented in `crates/fdl` on the `v2` branch.

- Before working on v2, read `design/overview.md` (goals, adopted standards and the whole design) and `design/decisions.md` (each decision and the open questions).
- Decide one question at a time. Record each decision in `design/decisions.md` and `design/decisions.ja.md` in the same change, and update the overview when the design changes.
- When the implementation needs something the decisions do not cover, record it as a decision or an open question instead of leaving it only in code.

- For packaging, version resolution, table access or retention, read [the package design](design/package-core.md) ([日本語](design/package-core.ja.md)) first. Separate the target contract from current writer behavior. Keep the remaining work and the two language versions in sync. Check [the pinned catalog acceptance criteria](design/package-core.md#first-acceptance-test) when changing the read path.
