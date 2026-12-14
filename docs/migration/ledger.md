# Migration ledger

## STAGE1A-001 · Implicit parser selection

| Field | Record |
| --- | --- |
| Stage | 1A · Parser qualification |
| Owner | CobolScope build and release |
| Old behavior | Both scripts prefer a sibling cobol-rs checkout. The native script can reuse its existing executable or install from Git HEAD. WASM uses `2c9039d1fc7f31fc593c66105a32290b0178a6a2` when it needs a remote checkout. |
| Proposed change | Require the same full parser SHA for both builds, make development overrides explicit and verify staged artifact receipts. Treat the old WASM SHA as a provisional candidate. |
| Reason | Native and browser comparisons require attributable parser inputs and staged bytes. |
| Alternatives | Keep separate defaults and compare after staging, or vendor the parser in this repository. |
| Trade-offs | Fresh locked checkouts add build work and avoid changing existing checkouts. An optional bare Git mirror at `<work>/offline.git` supplies the pinned object without network access. A present mirror that lacks the object causes resolution to fail. |
| Independent evidence | [Source resolution tests](../../tests/test_parser_source.py) use a two-commit Git origin and verify that the resolver fetches the older pinned commit. The candidate pin also resolved cleanly from a local mirror. Independent build and runtime evidence is pending. |
| Affected targets | Local native and WASM builds, wheel and source packaging, CI, Pages and releases |
| Tests | Source resolution covers a conflicting sibling, a reused work directory, malformed pins, a missing lock file, a failed fetch, a dirty development override and offline mirror selection. Stale executable, modified loader and real native/WASM equivalence checks belong to later tasks. |
| Before/after metrics | Unmeasured. Performance baseline after qualification. |
| Review status | Open. Locked source resolution verified by resolver tests. Builder integration and qualification pending. |
| Follow-up | Wire both builders to the resolver, bind receipts to staged bytes and run qualification from a clean checkout. Link qualification reports and checksums when available. |

## STAGE1A-002 · Private TT35522 graph coverage

| Field | Record |
| --- | --- |
| Stage | 1A · Reference coverage inventory |
| Owner | CobolScope graph verification |
| Old behavior | The regression reads TT35522.cbl from a private machine-local checkout and skips when absent. It checks that parsing a single wrapper section preserves multiple nodes, including 0000-MAIN and 1000-GET-DSN, a forward successor and reciprocal caller entry after exit collapse, and a total of 14 edges. |
| Proposed change | Add `tests/grammar_probe/fixtures/SINGLE-SECTION-WRAPPER.cbl` as a public fixed-format COBOL fixture with one wrapper section, direct PERFORM THRU calls into worker paragraphs, EXIT endpoints and a nested worker call. Use a hand-labelled graph for the public source and run it through the native parser and graph builder. |
| Reason | A clean checkout must be able to verify section classification and parser-to-graph integration. |
| Alternatives | Use the existing model-only synthetic check alone, or distribute the private source subject to permission. |
| Trade-offs | A small public program provides independently reviewable semantics and its own edge count. The private sample retains value as additional corpus characterization. |
| Independent evidence | [Private check and public synthetic model](../../tests/test_single_section_collapse.py) document the asserted behavior. The synthetic model has the matching wrapper/worker/EXIT structure and can supply the scenario for the public source. The public SECTION-DISPATCH fixture has multiple sections and serves a different scenario. |
| Affected targets | Native parser reference and call graph qualification |
| Tests | Require the public source-based regression after it asserts paragraph-level classification, wrapper entry, surviving worker nodes, successor and caller links, collapsed EXIT endpoints and the independently counted edges for its own source. |
| Before/after metrics | Coverage currently includes the public model-level regression and conditionally includes the private parser integration. Post-change coverage is pending. Performance unmeasured. |
| Review status | Open. Replacement scenario identified. |
| Follow-up | Add and review the public source, verify it in a clean checkout, then require it for qualification. |

## STAGE1A-003 · Staged parser provenance

| Field | Record |
| --- | --- |
| Stage | 1A · Parser qualification |
| Owner | CobolScope build and release |
| Old behavior | Native staging could reuse a host executable already on disk. WASM staged bindgen output directly. Neither path bound the staged bytes to the selected source or toolchain. |
| Proposed change | Build both targets from the shared pin in fresh Cargo target directories, record the target and toolchain, and verify SHA-256 hashes of every staged file. A strict receipt requires a clean pinned source and both browser assets for the WASM build. |
| Reason | The parser binaries and browser loader can change independently of the Git revision and must be checked before packaging and qualification. |
| Alternatives | Reuse Cargo output and record the resulting files, or record the source SHA alone. |
| Trade-offs | Each build recompiles with locked dependencies. Receipts include the exact Cargo.lock byte hash, so pinned checkouts disable Git automatic CRLF conversion. The Windows cleanup handles read-only Git objects only within owned checkouts. The stage plan called for invalidation before compilation. Invalidation now occurs under the publication lock just before replacing staged bytes. A failure during compilation preserves the last known good bytes and receipt, and the failed command still stops strict workflows. A failure during replacement leaves no receipt for the partial set. |
| Independent evidence | Artifact mutation and mismatched revision and target tests exercise rejection via strict verification. A real WASM build compared the archive members byte-for-byte with the staged files and exposed the Windows cleanup issue. |
| Affected targets | Native executable, browser loader and module, WASM archive and qualification consumers |
| Tests | Receipt verification covers exact file membership, file changes, malformed pins, incomplete metadata, duplicate names and development builds. Builder tests cover explicit targets, fresh target directories, a concurrent failed build preserving a valid receipt and a partial WASM replacement leaving no receipt. Source tests cover malformed pins, Git newline configuration and read-only checkout cleanup. |
| Before/after metrics | Unmeasured. Performance baseline after qualification. |
| Review status | Open. Artifact provenance is implemented. Package and runtime qualification remain pending. |
| Follow-up | Verify the packaged bytes and run native and browser runtime qualification against the pinned revision. |

## STAGE1A-004 · Python package verification

| Field | Record |
| --- | --- |
| Stage | 1A · Parser qualification |
| Owner | CobolScope build and release |
| Old behavior | Source distributions shipped the native build entry point alone. Wheel builds reused an executable based on the host filename and could package stale bytes or the wrong target. |
| Change | Include the pin, verifier and build helpers in source distributions. Parse the archived pin and checkout pin using the same rule as source resolution and receipt verification, then compare their revisions. Release wheel builds use the same target as staging. Strict wheel builds verify the active target and receipt before packaging, then check the single executable and platform tags against that receipt. On universal2 Python, a default macOS wheel tag follows the single-architecture parser. Explicit platform tags still undergo verification. |
| Reason | A release wheel built from an extracted source distribution needs the same verified parser as a checkout build. |
| Alternatives | Check for the executable after installation or retain host-based detection. Neither verifies the packaged artifact against its source and target. |
| Trade-offs | Wheels depend on a valid staged receipt or an available pinned Rust build. An explicit development skip remains available outside strict builds. A static musl release retains its combined manylinux and musllinux tags. GNU receipts cannot claim musllinux support. macOS wheels advertise one architecture matching the executable, with macOS 11 as the minimum for arm64. Supporting both Mac architectures in one wheel would require a verified universal parser binary. |
| Independent evidence | [Packaging regressions](../../tests/test_parser_packaging.py) build minimal archives, run setup in isolated directories and verify that only the active parser is copied when both target filenames exist. Real offline Windows wheel verification used the bundled parser to parse HELLO. The universal2 regression simulates the setuptools default while running the wheel command. |
| Affected targets | Source distributions, platform wheels and local Python builds |
| Tests | Missing pin or helper, substituted pin, LF and CRLF pin endings, stale wheel bytes, absent and multiple native members, duplicate ZIP entries, strict skip, unverified existing parser, active-target selection, Linux ABI and architecture mismatches, the release musl tag set, both macOS architectures from a universal2 default and rejection of an explicit universal2 tag. |
| Before/after metrics | Unmeasured. Performance baseline after qualification. |
| Review status | Packaging review findings addressed. Windows wheel verified locally. Real macOS and Linux release builds remain part of release qualification. |

## STAGE1A-005 · Native and browser runtime qualification

| Field | Record |
| --- | --- |
| Stage | 1A · Parser qualification |
| Owner | CobolScope build and release |
| Old behavior | Browser smoke coverage could skip, publication could proceed without runtime evidence, and staged evidence did not follow the packages. |
| Change | Require a clean checkout, compare strict native and WASM receipts, check the actual runtime artifacts and require the complete serial JUnit roster to pass. Release jobs verify their packaged bytes, compare pin and lock digests and preserve receipts separately from publishable files. The ARM64 macOS job checks the Mach-O deployment minimum against the wheel tag. |
| Reason | A release or benchmark needs the build and runtime evidence linked to the exact checkout and parser revision. |
| Trade-offs | Each CI OS, Pages and release qualification needs Chromium and locked WASM builds. Qualification rejects test and parser overrides and fails on a changed tracked frontend bundle. The product fingerprint uses only committed product paths. The CobolScope commit also binds tests, fixtures and workflow sources. The two Vite outputs use LF on checkout to match the generator on Windows. |
| Independent evidence | The browser fixture checks v3 `hello`, the source declarations and reference spans in NATIVE-SLICE with SAMPLE.cpy, and the missing END-EXEC category. Full IR is compared for both successful cases. Compiler goldens independently check three layout fixtures. |
| Format scope | Native FIXED, VARIABLE and TANDEM each have an acceptance and a rejection case. The browser portal exercises FIXED. VARIABLE and TANDEM are outside this browser qualification roster and have no browser support claim. |
| Tests | [Qualification gate](../../tests/test_parser_qualification.py) covers exact case identities, zero skips, overrides, clean tree requirements and committed blob fingerprinting. Regression cases verify Git cannot select another worktree via the environment, ignored root-level pytest inputs are rejected, and concurrent writers cannot replace staged parser files during runtime checks. [Package tests](../../tests/test_parser_packaging.py) cover deployment versions above the macOS wheel tag and invalid Mach-O metadata. |
| Before/after metrics | Unmeasured. Performance baseline after qualification. |
| Review status | The 81-case Windows serial runtime suite passed with Chromium 151.0.7922.34. Clean-checkout qualification and matching packaged bytes are pending. The pin remains provisional until that run succeeds. |
| Recovery | Follow the strict commands in the [README](../../README.md). Inspect parser.xml and the strict receipts after a failure. Resolve the discrepancy or select a new full SHA, then build and qualify again from a clean checkout. |

## STAGE1A-006 · Strict build inputs and wasm-bindgen cache

| Field | Record |
| --- | --- |
| Stage and owner | Stage 1A, parser build and qualification |
| Previous behavior | The workflows cached a Cargo-home executable while fallback installs used a disposable target directory. Inherited Cargo profiles, Rust flags, target settings and config could change binary code generation while receipts still named the release profile. |
| Change | Persist the lock-versioned fallback CLI under build/wasm-bindgen and cache the strict binaries using runner OS, architecture and parser build inputs. Check a selected CLI's version at every build. Reject inherited Cargo code-generation overrides and config files in strict builds and qualification. Schema 2 receipts distinguish strict builds from local builds. |
| Reason | Reuse the actual fallback executable and establish that strict artifacts used the pinned Cargo build settings. |
| Alternatives | Install the fallback in Cargo home or parse and whitelist selected Cargo config keys. |
| Trade-offs | Strict builds reject inherited Cargo configuration and keep Cargo dependency caches. The parser's pinned checkout contains a WASM stack size setting. A checkout-local configuration must be a regular file whose bytes match the pinned Git blob. The CI cache action's incremental setting is removed to let the pinned profile decide. Strict receipts require both artifacts to be rebuilt. Tool binaries, system SDKs and linkers still come from the host. Local wheel builds can verify the bytes of their non-strict staging receipt. |
| Independent evidence and tests | [Build regressions](../../tests/test_build_wasm.py) check cached CLI reuse and replacement, persistent cache paths, blocked Cargo inputs and preservation of developer flags. [Parser source tests](../../tests/test_parser_source.py) exercise the tracked WASM stack setting and reject an ignored legacy config that Cargo would otherwise prefer. [Qualification tests](../../tests/test_parser_qualification.py) reject Cargo overrides. [Receipt and packaging tests](../../tests/test_parser_receipt.py) reject old or non-strict receipts in strict verification and cover local receipt verification. |
| Affected targets | Native, WASM, packaging, qualification, CI, Pages and release |
| Metrics | Build time and artifact size unmeasured. |
| Review status | Two branch review findings addressed. Fresh strict build and qualification evidence tracked with STAGE1A-005. |
