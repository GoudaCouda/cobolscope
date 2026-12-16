# Migration handoff · 2026-12-16

Stopped after STAGE2-018 on the existing CobolScope migration branch (`2026-12-14-migration-stage-1a`). See [the ledger](ledger.md#stage2-018--portfolio-telemetry-and-cache-retention) for evidence and deviations. Native and WASM pin cobol-rs cea6762 (now fast-forwarded onto local `cobol-rs` `master` as well as published `feature/typed-analysis-boundary`). Leave `feature/typed-analysis-boundary` reachable until `master` is pushed. Its separate worktree is in build/parser-boundary.

Portfolio operations (`-v, --verbose` ordered telemetry, safe `.unit`-only `--clear-cache` / `--prune-cache`, and opt-in `-j, --jobs <N>` bounded parallel generation) are implemented and verified. Next up in Option A is Slice 2: declarative YAML rules configuration (`--rules`).

Leave the unrelated modified design spec and five untracked plans alone. Run formal release qualification from a clean checkout before release.

Verification passed for 26 parser, 49 Rust application, 57 frontend and 423 Python tests including all 81 parser roster cases. The private TT35522 fixture was unavailable. Both strict artifact receipts verified.
