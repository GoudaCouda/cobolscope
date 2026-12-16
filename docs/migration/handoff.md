# Migration handoff · 2026-12-16

Stopped after STAGE2-023 on `2026-12-14-migration-stage-1a` (pushed to `origin`). See [the ledger](ledger.md#stage2-023--typed-stopexitcics-boundary-cleanup-and-slate-excel-theme-parity-across-non-overview-sheets) for evidence, measurements and scope decisions. Native and WASM pin `cobol-rs` `75a79b4`, pushed to `cobol-rs` `origin/master`.

Completed in native Rust and installed to `C:\Users\austi\.cargo\bin\cobolscope.exe`: dictionaries (`json`, `html`, `csv`, `markdown`, `record-csv`, `copybook`, Slate/Tailwind-themed `xlsx` across record, `Full_Dictionary`, and `IO_Diff` sheets with inline `REDEFINES` overlays, distinct `Overview` summary header, and no autofilter buttons), procedure graphs (`json`, `dot`, zero `raw_text`/`raw_payload` inspection), JCL parser and single-file `--graph` JSON (`rust/jcl.rs`), `-J/--jcl` `DSN` bindings in `record-csv` and `xlsx`, local flowcharts, team portals (`--portal`, `--zip`, `--include-xlsx`, `portfolio.copybook_usage`, JCL job views and scope selector), incremental cache (`--cache-dir`, `--clear-cache`, `--prune-cache`), bounded parallel generation (`-j, --jobs`), ordered telemetry (`-v, --verbose`), clickable output summaries, and opt-in YAML rules (`-r, --rules`).

Remaining planned work (per STAGE2-021):
1. Option C: standalone native release packaging & clean-checkout qualification (including hosted Linux/macOS CI checks and formal parser receipt refresh for `75a79b4`).

Leave the unrelated modified design spec and five untracked plans alone. Run formal release qualification from a clean checkout before release.

Verification passed for 27 `cobol-rs`, 65 Rust application, 58 frontend and 423 Python tests including differential JCL fixture parity (`4` multi-step fixtures) and `81` parser roster cases. The private TT35522 fixture was unavailable.
