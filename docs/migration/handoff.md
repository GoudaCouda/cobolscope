# Migration handoff · 2026-12-16

Stopped after STAGE2-016 on the existing CobolScope migration branch. See [the ledger](ledger.md#stage2-016--typed-parser-boundary-and-provenance) for evidence and deviations. Native and WASM pin cobol-rs cea6762 on the published feature/typed-analysis-boundary branch. Leave that branch reachable. Its separate worktree is in build/parser-boundary. Master is untouched.

Next up is bounded parallel portfolio generation. Start with the existing sequential path as the reference. Compare full output trees, ordering, failures, cache hits and ZIP contents, then measure elapsed time and peak memory on identical workloads. Keep parallelism optional until the evidence supports a default. No parallel implementation has started.

Leave the unrelated modified design spec and five untracked plans alone. Run formal release qualification from a clean checkout before release.

Verification passed for 26 parser, 37 Rust application, 57 frontend and 423 Python tests including all 81 parser roster cases. The private TT35522 fixture was unavailable. Both strict artifact receipts verified.
