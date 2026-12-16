# Migration handoff · 2026-12-16

Stopped after STAGE2-021 on `2026-12-14-migration-stage-1a` (pushed to `origin`). See [the ledger](ledger.md#stage2-021--scope-disposition-for-remaining-python-features-option-b) for evidence, measurements and scope decisions. Native and WASM pin `cobol-rs` `cea6762`, now pushed to `cobol-rs` `origin/master`.

Completed in native Rust and installed to `C:\Users\austi\.cargo\bin\cobolscope.exe`: dictionaries (`json`, `html`, `csv`, `markdown`, `record-csv`, `copybook`, Slate/Tailwind-themed `xlsx` with inline `REDEFINES` overlays and no autofilter buttons), procedure graphs (`json`, `dot`), local flowcharts, team portals (`--portal`, `--zip`, `--include-xlsx`), incremental cache (`--cache-dir`, `--clear-cache`, `--prune-cache`), bounded parallel generation (`-j, --jobs`), ordered telemetry (`-v, --verbose`), clickable output summaries, and opt-in YAML rules (`-r, --rules`).

Remaining planned work (per STAGE2-021):
1. Portfolio shared-copybook index (`copybook -> [programs]` in `manifest.json`) and lightweight JCL `EXEC PGM=` + `DD DSN=` bindings.
2. Option C: standalone native release packaging & clean-checkout qualification (including hosted Linux/macOS CI checks).

Leave the unrelated modified design spec and five untracked plans alone. Run formal release qualification from a clean checkout before release.

Verification passed for 26 parser, 57 Rust application, 57 frontend and 423 Python tests including all 81 parser roster cases. The private TT35522 fixture was unavailable. Both strict artifact receipts verified.
