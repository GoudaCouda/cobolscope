# Migration handoff · 2026-12-16

Stopped after STAGE2-017 on the existing CobolScope migration branch (`2026-12-14-migration-stage-1a`). See [the ledger](ledger.md#stage2-017--bounded-parallel-portfolio-generation) for evidence, measurements and deviations. Native and WASM pin cobol-rs cea6762 on the published feature/typed-analysis-boundary branch. Leave that branch reachable. Its separate worktree is in build/parser-boundary. Master is untouched.

Bounded parallel portfolio generation (`-j, --jobs <N>`, default `1`, `2 * workers` in-flight window, pure `std`) is implemented and verified byte-for-byte against sequential output across directories, ZIPs, partial failures, duplicate IDs and cold/warm caches. Keep parallelism opt-in for now.

Leave the unrelated modified design spec and five untracked plans alone. Run formal release qualification from a clean checkout before release.

Verification passed for 26 parser, 43 Rust application, 57 frontend and 423 Python tests including all 81 parser roster cases. The private TT35522 fixture was unavailable. Both strict artifact receipts verified.
