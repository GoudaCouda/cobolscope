# Migration handoff · 2026-12-16

Stopped after STAGE2-019 on the existing CobolScope migration branch (`2026-12-14-migration-stage-1a`). See [the ledger](ledger.md#stage2-019--declarative-yaml-rules-configuration) for evidence and deviations. Native and WASM pin cobol-rs cea6762 (fast-forwarded onto local `cobol-rs` `master` as well as published `feature/typed-analysis-boundary`). Leave `feature/typed-analysis-boundary` reachable until `master` is pushed. Its separate worktree is in build/parser-boundary.

Option A (portfolio operations + declarative YAML rules `-r, --rules`, `-v, --verbose`, `--clear-cache`, `--prune-cache`, `-j, --jobs`) is complete and verified. Next up is Option B (keep / replace / retire review of remaining Python-only features: JCL, cross-program impact, DB2/Adabas, direct SVG, raw IR/transitions, demo packaging) or Option C (standalone native packaging & clean-checkout qualification).

Leave the unrelated modified design spec and five untracked plans alone. Run formal release qualification from a clean checkout before release.

Verification passed for 26 parser, 56 Rust application, 57 frontend and 423 Python tests including all 81 parser roster cases. The private TT35522 fixture was unavailable. Both strict artifact receipts verified.
