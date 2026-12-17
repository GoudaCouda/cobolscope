# Migration handoff · 2026-12-16

Stopped after STAGE2-025 on `main` (pushed to `origin`). See [the ledger](ledger.md#stage2-025--grammar-source-inclusion--tablecall-sll-disambiguation-cobol-rs-348cd4a) for evidence, measurements and scope decisions. Native and WASM pin `cobol-rs` `348cd4a` (including `Cobol.g4` / `CobolPreprocessor.g4` and `tableCall` SLL disambiguation), pushed to `cobol-rs` `origin/master`.

Completed in native Rust and installed to `C:\Users\austi\.cargo\bin\cobolscope.exe`: standalone release packaging and CI/release workflows (`scripts/package_native.py`, `native-cli` and `build-native-cli` matrices for Linux/Windows/macOS), dictionaries (`json`, `html`, `csv`, `markdown`, `record-csv`, `copybook`, Slate/Tailwind-themed `xlsx` across record, `Full_Dictionary`, and `IO_Diff` sheets with inline `REDEFINES` overlays, distinct `Overview` summary header, and no autofilter buttons), procedure graphs (`json`, `dot`, zero `raw_text`/`raw_payload` inspection), JCL parser and single-file `--graph` JSON (`rust/jcl.rs`), `-J/--jcl` `DSN` bindings in `record-csv` and `xlsx`, local flowcharts, team portals (`--portal`, `--zip`, `--include-xlsx`, `portfolio.copybook_usage`, JCL job views and scope selector), incremental cache (`--cache-dir`, `--clear-cache`, `--prune-cache`), bounded parallel generation (`-j, --jobs`), ordered telemetry (`-v, --verbose`), clickable output summaries, `--version`, and opt-in YAML rules (`-r, --rules`).

Status:
- Option B (shared copybook index + JCL parser/DSN bindings), `cobol-rs` typed `STOP`/`EXIT`/`EXEC CICS` boundary cleanup, Slate Excel sheet consistency, and Option C (standalone native packaging, cross-OS CI/Release workflows, and Windows clean-checkout qualification of pin `75a79b4`) are complete. Hosted Linux/macOS CI runs trigger automatically once merged or pushed to `main`/`dev` (or on tag/workflow_dispatch for `release.yml`).

Leave the unrelated modified design spec and five untracked plans alone.

Verification passed on clean checkout `9e6209c` (`cobol-rs` `348cd4a`, Chromium + native strict receipts) and final repo checks for 28 `cobol-rs`, 66 Rust application, 58 frontend and 430 Python tests including all 81 parser qualification cases and differential JCL fixture parity (`4` multi-step fixtures). The private TT35522 fixture was unavailable.
