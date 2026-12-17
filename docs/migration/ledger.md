# Migration ledger

## Remaining work by workflow

The [reference inventory](inventory.json) covers every tracked Python file at the field-navigation integration, 56 CLI flags and 16 artifact categories. Keep its original dispositions intact. This map groups remaining responsibilities by the user outcome that warrants integration testing. Legacy formats and experimental features still need a keep, replace or retire decision before removing their Python implementation.

| Workflow | Existing native coverage and remaining Python responsibilities | Evidence at integration |
| --- | --- | --- |
| Inspect a program | Rust provides layout, direct routine links, reachability, local flow, mapped copybook tabs and opt-in YAML terminal/abend rules (`-r, --rules`). Typed procedure roles and per-expansion directive lines come from cobol-rs. Resolve remaining parser ambiguities, full include chains, derived field impacts, condition names, dynamic target heuristics, complexity, grouped blocks, clustering and clones. Keep grammar and symbol resolution in cobol-rs, analysis in CobolScope and rendering in TS. | Qualified and ambiguous fixtures, independent control paths, layout oracle, source and field round trips |
| Export and share a team portal | Native JSON, HTML, field CSV, Markdown, structural DOT, script-loaded units, offline ZIP, record CSV, reconstructed file copybooks and themed XLSX (with inline REDEFINES overlays) exist. Direct SVG, raw IR/transition dumps and multiple asset modes are retired. Public demo/WASM live workspace stays a separate static frontend build. `--jcl` and portal `.jcl`/`.job` discovery populate JCL `DSN` bindings in `record-csv` and XLSX `Overview`. | Compare artifact contents and open extracted output offline |
| Generate and refresh a portfolio | Native recursive generation, literal links, partial parse failures, opt-in incremental portal builds (`--cache-dir`, `--clear-cache`, `--prune-cache`), opt-in bounded parallel generation (`-j, --jobs`), ordered `-v, --verbose` progress/timing and opt-in YAML rules (`-r, --rules`) exist. Address CLI defaults and diagnostics. | Cold, warm and edited inputs, clean rebuild equality, equivalent-work timings |
| Trace impact across programs | Native shared-copybook index (`portfolio.copybook_usage` in `manifest.json`) and native JCL parser (`EXEC PGM=` + `DD DSN=` + `PROC` expansion + `IKJEFT01` `SYSTSIN` + portal `data/job_{i}.js`, `manifest.jobs`, `jcl_invocations` and `DSN` bindings) exist. Defer deep LINKAGE, DB2/Adabas datastore lineage and utility-specific JCL heuristics beyond TSO `SYSTSIN`. | Hand-labelled caller, copybook and dataset paths with negative cases |
| Install and run without Python | Standalone native `cobolscope` binary packaging (`scripts/package_native.py` with `.tar.gz`/`.zip`, `.sha256`, provenance receipt, isolated `--verify-run` smoke check, zero Python files) and cross-OS CI/Release workflows (`ci.yml` `native-cli` across Linux/Windows/macOS; `release.yml` `build-native-cli` across `musl`/Windows/macOS arm64+x64) exist alongside Python wheel/sdist/WASM artifacts. `qualify_parser.py` includes `rust/`, `Cargo.toml`, and `Cargo.lock` in `product_sha256` while retaining the frozen Python oracle independently. | Clean native install, local generation without Python or WASM, optional browser build on the same pin |

Use focused tests while editing. Run the relevant end-to-end comparisons and full repository checks at an integrated workflow boundary. Record intentional changes here. Leave the benchmark definitions and independent oracles intact.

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
| Independent evidence | [Source resolution tests](../../tests/test_parser_source.py) use a two-commit Git origin and verify that the resolver fetches the older pinned commit. The candidate pin also resolved cleanly from a local mirror. See STAGE1A-005 for the independent build and runtime checks. |
| Affected targets | Local native and WASM builds, wheel and source packaging, CI, Pages and releases |
| Tests | Source resolution covers a conflicting sibling, a reused work directory, malformed pins, a missing lock file, a failed fetch, a dirty development override and offline mirror selection. Stale executable, modified loader and real native/WASM equivalence checks belong to later tasks. |
| Before/after metrics | Unmeasured. Performance baseline after qualification. |
| Review status | Verified locally in STAGE1A-005. |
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
| Before/after metrics | Coverage currently includes the public model-level regression and conditionally includes the private parser integration. The public source covers three independently labelled PERFORM edges on lines 5, 6 and 9. Performance unmeasured. |
| Review status | Public wrapper source now exercised by test_public_single_section_wrapper. The original private case remains optional. |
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
| Review status | Verified locally in STAGE1A-005. |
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
| Review status | Qualified locally at aa5ed8b on Windows x64. Fresh strict native and WASM builds used 2c9039d1fc7f31fc593c66105a32290b0178a6a2. All 81 required serial cases passed in the clean checkout. The Windows wheel, source archive and WASM archive passed verification. Hosted Linux and macOS checks remain outstanding. |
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

## STAGE1B-001 · Repeated PERFORM returns

Commit 4cc0755 changes the Python reference behavior after the frozen aa5ed8b checkout. Two PERFORM calls from MAIN to WORKER formerly merged because both had the same return boundary. The second return to statement 2 disappeared. The visited key now includes the caller and next statement for each bounded frame. This costs potentially more states and memory. Depth and step limits remain in place. The failing reproduction and subsequent pass are in test_repeated_perform_returns_to_each_continuation. Graph measurements must identify the reference revision and account for this correction explicitly. No performance claim is made for the change.

## STAGE1B-002 · Layout comparison

The former name-keyed listing map discarded duplicate names and FILLER. Count qualified fields in both directions, using section, definition line where available, level, offset and length. The GnuCOBOL 3.2.0 IBM-mode listings were left unchanged. They establish storage facts, without establishing CICS behavior or explaining entries outside the listing. Hand-derived expectations cover FILLER positions, overlays and OCCURS. The public wrapper and decoded CSV, workbook, HTML and graph checks complement those listings. The bounded interpreter covers up to four nodes with one outgoing call per node and depth two. Seven fault injections check rejection sensitivity.

## STAGE1B-003 · First measurements

Use the clean Windows aa5ed8b reference and its strict artifacts for the first dictionary measurements. Keep the unchanged checkout independent of newer harness and graph fixes. Freeze raw corpus hashes and normalized NIST hashes separately. Preserve unsupported outcomes, including missing copybooks. The secret seed is stored outside Git. Its digest alone cannot establish holdout success. Test-only psutil collects sampled process-tree metrics. Short-lived processes and peaks between samples can be missed. No nominal capacity or browser performance claim follows from a smoke run.

## STAGE1B-004 · Measurement review

Initial sets A and B included temporary setup and up to a polling interval of exit detection delay. A separate blocking wait now records child completion while resource sampling proceeds independently. This change justified repeating only the affected dictionary timings. CPU remains a sampled lower bound. Review found a duplicated run could pass a count-only check, so the two replacement archives are bound to distinct hashes and the registered measurement conditions. Replacing one set with the other is a regression case. See [reference results and review limits](reference.md). The limits are pending review. No Rust replacement was measured.

## STAGE2-001 · Native JSON dictionary comparison

The first Rust executable handles one source per invocation. Use cargo build --release --locked, then target/release/cobolscope --dict input.cbl -o dictionary.json. Output must be a new file to prevent accidental source replacement. JSON is the only native dictionary format so far. The no-cache flag describes the only available behavior. Keep the Python CLI for other workflows. The Cargo lock test checks the Git source against scripts/cobol-rs.rev. Clap handles CLI validation with minimal features. Serde writes the typed rows directly. No Python runtime or parser subprocess is used.

Use the parser's typed data extraction for layout. Procedure extraction currently returns JSON values. Only the reference index traverses those values. Keep symbol resolution in cobol-rs. CobolScope projects group moves onto overlapping elementary fields and matches corresponding names. An initial comparison missed DB2 references in XFRFUN. The added SQL host and indicator scan skips quoted text and resolves names with the parser symbol table. This is limited to references. DB2 access semantics, Adabas bindings and precise nested COPY inclusion sites remain open. COPY lines are display hints from the first simple source match.

On the frozen inputs, all decoded fields matched on TEST-DATA-DICT, TEST-COMPLEX-LAYOUT, TEST-GRAPH-EDGE-CASES, NATIVE-ALIASES, NATIVE-SLICE, QUALIFIED-FLOW, COPY-TREE, COPY-FORMS, SECTION-DISPATCH, GETCOMPY, GETSCODE, CRDTAGY1, INQACC and XFRFUN. Use the fixture folder as the include path for probes and bank_of_z/copy for bank programs. Compare entire decoded JSON objects in fresh output directories with --dict --dict-format json --no-cache. This is differential evidence only. The comparison version inherits incorrect main-file and same-stem copybook classification and mislabels underscore-form packed and floating usages as binary. Preserve it for measurement and isolate corrections separately.

The dictionary-only command omits the Python pipeline's automatic parser IR and source copies. This avoids publishing extra source and keeps standalone export independent of portal generation. The timed reference wrote 61,862 dictionary bytes plus 41,063 IR bytes and 2,625 source bytes. The registered artifact metric includes all three. It cannot measure dictionary compression or isolate language runtime cost.

## STAGE2-002 · Source identity and File Manager codes

Two new tests failed on a42d87b. The comparison implementation treated a different PROGRAM-ID as evidence of a copybook and a matching stem as evidence of main source. Use the parser's primary filename including extension instead. GETCOMPY.cbl includes GETCOMPY.cpy at line 31. The same correction restores inclusion lines 33, 199 and 265 in GETSCODE, INQACC and XFRFUN. Identical basenames in separate directories remain ambiguous with the parser's filename metadata.

The parser emits COMP_3, COMP_1 and COMP_2. Checking only hyphen spellings sent these through the general binary branch. Map packed decimal to PD and floating point to FP, retaining BI for ordinary binary. Storage sizes and offsets are unchanged. On TEST-COMPLEX-LAYOUT the intended delta is 48 main-source flags and four packed codes. No frozen output, metric, runner or threshold was updated to accommodate either correction.

The untimed differential compares every row against the reference with only the specified expected corrections. It passed for 597 fields across the 14 listed programs, including the independent compiler layout check for TEST-COMPLEX-LAYOUT. The original benchmark requires exact frozen facts. Review the corrections before introducing any revised performance comparison. Python remains available.

The unchanged paired runner stopped on pair zero in build/migration/layout-native-corrected-1. Both commands exited successfully and passed the compiler layout check. The candidate fingerprint 1e34777661b16c0bf2452ed10cbbc49d2db695d1a1973209f37c138e08176006 differs from the frozen one as expected. No timing result was accepted for this build.

## STAGE2-003 · Offline dictionary view

Use cargo build --release --locked and run the command below with a fresh output path. The HTML contains the main COBOL source, including comments, so treat it as source code when sharing. JSON remains the default and contains no separate source or parser artifact.

~~~sh
target/release/cobolscope tests/fixtures/TEST-COMPLEX-LAYOUT.cbl --dict --dict-format html -o layout.html
~~~

The native command embeds the existing TypeScript portal bundle and CSS. Rebuild them with npm run build in frontend before compiling Rust when the frontend changes. This adds about 491 KB of uncompressed assets per standalone page and avoids a separate frontend build configuration. Use the same dictionary rows for both formats. The parser supplies storage totals and paragraph spans. TypeScript derives the filter lists and display counts. No WASM, server or network request is required. This is a single-program view. It omits workbook and copybook downloads, separate copybook sources, graph navigation and the batch manifest. Copybook clicks fall back to the main source. Repeated paragraph names across sections remain ambiguous in the existing name-keyed viewer.

Local file smoke checks on Chromium, Firefox and WebKit blocked network access, compared all 48 embedded fields with native JSON, filtered to WS-STANDALONE-COUNT and opened the source pane. Wait for filtering to finish before counting rows. The first check read the count before the debounce elapsed. Firefox required browser execution outside the sandbox. The untimed 14-program differential still passed.

For review, applying only STAGE2-002 to the frozen layout JSON independently produced fingerprint 1e34777661b16c0bf2452ed10cbbc49d2db695d1a1973209f37c138e08176006. The 52 changes were exactly 48 main-source flags from true to false and four packed codes from BI to PD. The benchmark still requires the original fingerprint. No corrected timing has been accepted.

## STAGE2-004 · Approved dictionary corrections and output scope

On 2026-12-15 the owner approved both STAGE2-002 corrections and standalone exports writing only the requested file. JSON omits the source and parser sidecars. HTML includes main source for navigation.

Before timing, derive corrected layout facts from the frozen reference using expected_dictionary in tests/harness/native_dictionary.py. The result changes only the 52 values listed above. The new corrected mode checks each reference against its original full fingerprint and each candidate against the corrected full fingerprint. The paired mode still requires the original on both sides. Retain the prior runner hash for historical reports. Timing, compiler checks, workload, thresholds and statistical comparison remain unchanged. The measurement covers the JSON command only.

## STAGE2-005 · Native team source and dictionary portal

Use the [native preview commands](../../README.md#native-rust-preview). Rust processes sorted input paths sequentially, writes a program script immediately and retains the roster for the manifest. This bounds parser state to one source at a time. The existing TypeScript loader fetches local scripts on selection and caches visited units. No new runtime or template dependency is required. Static sidebar and viewer markup is shared with the Python portal. The JCL selector stays with the Python template. An explicit graph availability flag prevents the viewer from assuming that every script contains a graph.

Each output directory must be new. Numeric filenames keep program IDs out of filesystem paths. Case-insensitive duplicate IDs abort before index publication because the current portal indexes by program ID. An aborted build may leave partial files. Ordinary parse errors use relative filenames for failed entries and yield a nonzero exit after writing the portal. Report failures even when other programs succeed. Do not share output outside the source audience. Scripts contain source and the manifest can include parser diagnostics.

Compared with the Python batch workflow this increment omits graphs, JCL, separate copybook source tabs, workbook export, incremental caching, parallel parsing and ZIP output. Copybook navigation uses the main COPY line when available. No batch speed or capacity claim follows. Keep the existing graph-inclusive timing workload unchanged.

Checked the Bank of Z roster of 20 programs from disk with HTTP blocked in Chromium, Firefox and WebKit. Starting with no program scripts loaded, search for GETCOMPY, check three fields, switch to source, select XFRFUN and check 257 fields. Exactly two scripts loaded. The 100-program generated workload matched the expected roster, source and ordered field names and widths. The untimed native_dictionary harness exercises smaller generated inputs, a nested duplicate and a missing copybook alongside valid inputs. Vitest exposed a live editor timer surviving test teardown. Test cleanup now calls the existing workspace destroy method.

## STAGE2-006 · Structural procedure graphs

The optional --graph flag generates a JSON graph for one program or adds graphs to --portal. Use the pinned parser's typed ASG visitor to collect statements and nested branches. Rust owns routine identity, resolution, transfer sites and program bindings. TypeScript derives Cytoscape elements from the graph, avoiding a second serialized graph. The existing vendor bundle is included once in graph portals only. The dictionary module now exposes its layout through a callback so portal packaging can share it without making the dictionary responsible for graph output.

Keep individual PERFORM and GO TO sites, including repeated and recursive sites. The Python presentation can merge edges, collapse exits, group by section and classify error branches. This version keeps the lexical paragraphs and direct section statements. A section without direct statements aliases its first paragraph. The original operand stays on the edge. Names without a unique resolution and invalid ranges stay in the unresolved list. The pinned parser supplies computed GO TO operands as a phrase. The adapter supports whitespace-separated unqualified labels. Qualified names, duplicate names across sections and complex dialects need further work. Quoted CALL targets provide static links. Identifier calls stay dynamic. CICS LINK, alternate ENTRY dispatch and runtime target inference are outside this slice.

A fallthrough edge describes a possible sequential transition, including a computed GO TO selector outside the valid range. The visitor preserves THRU endpoints without adding fixed return edges. No stack, exit classification, dead code, field-use badges, cloning or detailed CFG is inferred from this structural view. The viewer omits missing field-use details. Do not use the graph as proof of reachability. The optional WASM adapter still has separate graph semantics and needs comparison before claiming parity.

All 20 Bank of Z programs produced 242 nodes and 429 edges. The bounded fixed-format check in tests/harness/native_dictionary.py compared statement-leading PERFORM and GO TO sites by line, verb, operand and multiplicity against the qualified source. It matched 214 sites and checked graph endpoints. It does not independently establish each destination or the 215 fallthrough edges. Hand-labelled Rust tests cover dispatch, direct section statements, recursion, duplicate sites, range endpoints, missing symbols and declaratives. The generated 100-program workload matched 260 literal bindings and ordered CALL sites as well as source, fields and counts. Browser checks opened XFRFUN from disk with external access blocked on Chromium, Firefox and WebKit, confirmed 20 routines and 57 edges, opened a node inspector and source, then switched to the dictionary and back.

No portfolio timing claim follows. The registered Python runner requires physical files for artifact paths. The native manifest links to portal views backed by a shared unit script. The two graph representations and completeness also differ. Retain the existing gate until comparable work and independent expected facts are registered.

## STAGE2-007 · PERFORM continuation and reachability analysis

The Rust graph now exports analysis alongside the structural nodes and edges. A return records the caller and performed end as zero-based node positions, the statement line and column, and the resume line. A null resume line means completion of the calling routine body. The fallthrough pairs use the same node positions. Keep these facts separate from structural adjacency. The inspector reports possible returns and routine status. A missing return means no completing path was found in the model.

The analysis starts at the first non-declarative routine plus explicit ENTRY sites. It does not apply Python's naming heuristics. It explores both sides of conditions and the out-of-range case of computed GO TO. Ordinary PERFORM returns at the named paragraph, section calls at the final paragraph of that section, and THRU at the specified range end. Each performed range has a set of waiting continuations. Completion enables those continuations. Re-entering a range cannot manufacture a return at a depth cutoff. The finite summary intentionally omits concrete stack traces. The independent deterministic stack test enumerates 700 graphs with one to four routines and zero or one unconditional call per routine. It stops recursion on a repeated active routine. The earlier Python test uses a depth-two cutoff and makes a different claim.

The SECTION-DISPATCH fixture illustrates the difference between a structural edge and a feasible transition. The section reaches CHOICE-A and GOBACK before it can return. MAIN-PARA cannot then execute its computed GO TO. A first test expectation included that lexical fallthrough incorrectly. The structural test still requires the edge and the reachability check excludes it. The other regression exposed adjacent EXEC CICS blocks combined by the parser. Check each command position so HANDLE ABEND does not mask a subsequent RETURN.

Limits remain. This is a path-insensitive model without data-value evaluation. Loops approximate skipped and executed bodies. Statement exception handlers are optional branches. External calls may return. CONTROL transfers outside an active range, unresolved jumps and unsupported constructs including HANDLE, XCTL and ALTER can leave unreached nodes unknown. Declaratives have no implicit exception roots. EXIT PROGRAM is treated as terminal as in the Python rules. Runtime abend heuristics and the complete CICS environment are outside the model. Unreachable is a review signal, never permission to delete code.

INQCUST contains a recursive PERFORM in GLCV010 within GET-LAST-CUSTOMER-DB2. A plain EXIT in GLCDE999 does not end that section. The old depth bound permits continuation past this recursion. XFRFUN has GO TO transfers leaving a performed range. Neither program provides an independent proof of all possible runtime paths. Preserve differences and report partial analysis rather than forcing the previous counts.

On the 20 Bank of Z programs, the source check matched 214 explicit transfers. Of 242 graph nodes, the model marked 180 reachable, 38 unknown and 24 unreachable. It reported 113 return sites and 72 fallthroughs. These counts describe this run and are not acceptance thresholds. The source check covers explicit transfers only. Reviewing XFRFUN exposed repeated warnings on each subsequent statement after leaving a performed range. A regression test now checks that the warning identifies the crossing. The final XFRFUN partial analysis flags lines 272, 1282 and 1479.

With HTTP blocked, Chromium, Firefox and WebKit opened the generated portal from disk, displayed XFRFUN return details and partial analysis, navigated to source and the 257-field dictionary, and reopened the graph. No performance gate or benchmark workload changed. This check does not establish a graph speedup.

## STAGE2-008 · Routine roles and operation counts

Rust gathers operation counts during the existing statement visit, including nested branches. The TypeScript portal formats the role and counts in node labels and the inspector. No new dependency or parser change was needed. Neither role nor operation counts influence reachability, binding or graph structure.

The classifier follows the priority in cobolscope/graph/classifier.py. The native entry always gets MAIN_DRIVER, using the classifier's entry protection which the Python graph builder did not pass through. Name and section conventions such as a 99 suffix and the ten-statement limit for short stopping routines remain heuristics. Only a plain EXIT qualifies for the single-statement exit shortcut. STOP RUN and GOBACK supply the short-stop evidence. START also provides file evidence. These roles do not prove that control returns or terminates. Manual cases cover precedence, section context, nested operations and quoted text. The role vocabulary does not imply cluster layout or complete Python classification parity.

The Python builder groups CICS and SQLIMS under SQL and REWRITE under WRITE. Native counts distinguish these and include OPEN, CLOSE, START and DELETE. Counts include unreachable statements. They describe parsed sites, not execution frequencies. Adjacent CICS blocks can share one parser statement. Count recognized commands in that payload, falling back to one for a typed CICS statement without a recognized command. Other verbs use parser statement counts. The inspector may therefore show more operations than statements.

The fixed-format Bank of Z source comparison found 326 CICS sites versus 330 commands before this correction. The extended check_bank_sites rejected that build on CREACC and passed the corrected build per program across 20 programs, covering 330 CICS commands, 46 SQL commands and 214 explicit procedure transfers. It checks statement-leading EXEC lines in the procedure division and cannot establish command ownership inside each routine. Two DELETE FROM lines belong to SQL. A direct comparison removing only node_type and io_summary recovered all 20 previous graphs exactly. Chromium, Firefox and WebKit displayed XFRFUN's entry role and CICS count from disk with HTTP blocked. No benchmark or threshold changed.

## STAGE2-009 · Local routine flowcharts

Rust exports local instructions from the same compiled control flow used for reachability. The optional graph payload includes line, column, verb and labelled destinations. Index zero is the routine entry. An index equal to the instruction count denotes completion. A null target leaves the chart via GO TO. The TypeScript viewer builds Cytoscape elements only for the selected routine and shows straight-line code as a table. It uses the existing source lines for excerpts. Multiple statements on a line can share an excerpt. Source excerpts show the first line only and can be incomplete for expanded copybooks.

Compared with the Python view, individual statements replace grouped basic blocks. The chart omits complexity scores, postdominator grouping and dead-block classification. A local PERFORM continuation assumes a possible return. Whole-program return evidence stays separate. Counted loops model mandatory entry for a positive literal and allow repetition without enforcing the exact count. Conditional loops approximate zero or more trips, including for TEST AFTER. A literal zero bypasses the body. Handlers are optional branches. The chart does not evaluate data values or model all dialect-specific exits.

The first run changed INQCUST's continuation at line 250 to the loop retest instead of line 255 after the PERFORM. Separating the next instruction from the source continuation fixed this and a regression covers it. Comparing every graph after removing only the new flow field now matches the prior 20 graphs. All 2,740 branch destinations across 2,620 instructions in 242 routines passed structural checks. Hand-labelled tests cover terminal paths, IF, EVALUATE, READ AT END, computed jumps and both kinds of loop. Structural checks alone cannot establish the correctness of every destination.

Bank of Z program scripts grew from 3,195,677 to 3,375,358 bytes (5.6%) with graph output enabled. This is an artifact size comparison, not a timing result. No benchmark workloads or thresholds changed. Chromium, Firefox and WebKit opened the XFRFUN chart offline and verified the two targets of the line 289 condition at lines 290 and 296, then opened the linear A999 view. Chromium repeated this after correcting the INQCUST continuation.

## STAGE2-010 · Inspect fields across a program

Rust uses one resolved data division for the portal dictionary and routine roles. The graph lists direct parser source and target IDs from nested statements, including possible mutations through reference arguments. The dictionary retains its broader projection of overlapping storage for group moves. A projected leaf is not necessarily a named operand. SQL hosts have a separate list with unknown direction. No inferred SQL writes, CICS directions or cross-program mutation guarantees follow.

The public parser extractor omits procedure statements preceding the first named block. The adapter supplies just those statements as a temporary paragraph to the same extractor. This adds previously missing dictionary references to (procedure entry) and makes the entry navigable. Named routines use their source start line and name for matching. Repeated names on one mapped source line can still collide. The pinned symbol resolver can fall back to the first declaration. The portal flags repeated visible field names for review, including qualified references. This warning cannot detect every unresolved qualifier. Keep general symbol resolution in cobol-rs.

The TS inspector uses dictionary IDs to select qualified rows. Where-used navigation now selects the routine when its guarded view finishes mounting, replacing a fixed delay. Fields without a visible row retain source highlighting. The 20 Bank of Z units have 773 read, 1,052 possible write and 257 SQL host links. All resolve to rows with matching reverse references. Removing just these role lists recovers the previous unit payloads. This checks consistency, not direction. Hand-labelled cases check both WS-CODE declarations, nested reads, a MOVE before a named routine and quoted SQL text. Chromium opened DFHCOMMAREA.COMM-AMT from XFRFUN A010 offline and returned via the PREMIERE reference. The dictionary test covers a duplicate leaf beyond row 250.

## STAGE2-011 · Follow declarations and procedures across source files

The native HTML dictionary and team portal now embed original UTF-8 member text. Only files contributing source-map entries qualify. Look up the reported filename within the configured include roots, reject paths outside those roots and omit ambiguous or unreadable matches with a warning. Unlike the Python dictionary-row scan this includes procedure members and avoids searching the process working directory. The JSON dictionary stays source-free. Share generated HTML and portal folders with the source audience only.

Cobol-rs retains responsibility for expansion and source locations. The pinned API supplies display filenames without the resolved paths or raw snapshots. Source collection reopens files after parsing. Use stable inputs. Same-name files and wrappers with no mapped lines may lack a tab. COPY REPLACING displays the original text alongside expanded dictionary names. Where-used source selection searches the named routine and falls back to its start when the original spelling is absent. A range spanning files has only a start filename. Exact end highlights across files and expanded source views remain open.

The graph, dictionary and source viewer use mapped members for routine jumps. Charts use each instruction's file. The field lookup now includes filename, line and section-qualified routine name. Two copied paragraphs named WORK-PARA at line one in distinct sections retained separate field sets and locations. The portal embeds each member once per program so shared members repeat across program units. This keeps lazy loading and works on disk without a server. No parser fork, new dependency or benchmark change.

Across 20 Bank of Z programs, all 100 embedded member instances matched original bytes. All 1,644 copied rows pointed to an embedded member and a valid start line. Existing dictionary rows, main source and graph data matched the previous outputs. Program scripts grew from 3,439,985 to 3,623,044 bytes (5.3% including the new location metadata). Chromium offline opened GETCOMPY.cpy line 8 and returned to GETCOMPY.cbl line 38 in both exports. A separate procedure member check followed a graph node to its copybook, confirmed the IF excerpt in the chart and returned from the dictionary to that member.

## STAGE2-012 · Export and share a team portal

Native --portal --zip writes the same generated filenames and streams as folder generation, including local graph assets only when requested. It never enumerates a staging folder or uses program IDs as filenames. Extract before opening. Existing output paths are refused. Per-program parse failures still finish the package and report a failing exit status. Fatal errors can leave incomplete output. This path is independent of the existing TS live-workspace ZIP using fflate. Native ZIPs ship neither WASM nor Python.

Field CSV preserves all 20 Python columns and the reviewed STAGE2-002 File Manager corrections. Browser CSV changed from a ten-column subset to the same logical table for all filtered rows, including rows outside the render window. Compare decoded cells because quoting differs. Raw values are preserved. Import as text when using a spreadsheet. This is separate from the record layout CSV which depends on direction, file and dataset bindings.

Markdown uses the Rust dictionary and parser file controls. It retains qualified paths, 88 conditions and full lists of references, uses bytes for the span and escapes table delimiters and HTML. It omits author and written date, which the typed program does not expose. Plain streaming writes suffice for these fixed tables without adding a second template runtime or maintaining Python templates in Rust. DOT uses generated node IDs, quoted labels and separate unresolved endpoints. It is a structural export without collapsed exits, clones or semantic clusters. Graphviz remains optional for rendering SVG outside the application.

Native dependencies are locked. The zip 9.9.0 crate (MIT, zip-rs/zip2) supplies ZIP metadata, checksums, compression and finalization. Only deflate-flate2-zlib-rs is enabled, with defaults disabled. The csv 1.4.0 crate (MIT or Unlicense, BurntSushi/rust-csv) handles quoting and record boundaries. Both ship upstream tests and document CI. Using fflate in the CLI would require a JS runtime. Shell archivers introduce an external platform dependency and an extra staging step. These native crates do not enter the browser parser build. Counting distinct package versions in cargo tree for Windows normal and build edges, including CobolScope, gives 36 before and 54 after, two direct additions and 16 indirect. The existing TS bundle gained 512 bytes raw and 197 bytes at gzip level 6.

The stripped Windows release executable grew from 17,462,784 bytes at e708811 to 17,732,608 bytes (gzip level 6 from 3,572,334 to 3,706,536). This measures the entire change including embedded assets. The offline four-job clean builds overlapped with each other and tests (14m57s before and approximately 15m16s for the initial candidate). The final CLI validation change was rebuilt incrementally. These timings cannot establish a build speed difference.

The frozen Python comparison covered 20 columns across 24 fields. An invalid-option check caught --dict --zip silently writing JSON. Explicit conflicts now reject ZIP and graph format options in dictionary mode. Graphviz parsed three DOT samples with 19 edges, preserving repeated transfers, THRU and an unresolved destination against the graph JSON. This checks serialization. The Bank of Z source check independently covered 214 explicit transfers in 20 programs.

The Bank of Z graph portal ZIP contained 25 files matching directory output byte for byte (6,414,983 bytes compressed to 1,139,683). Offline Chromium loaded the extracted graph and downloaded all 257 XFRFUN rows and a single filtered field. Both matched decoded CLI CSV. Integration checks passed with 28 Rust tests, 57 frontend tests, type checking, frontend build, rustfmt, Clippy, Ruff and 423 Python tests. The private TT35522 fixture remained unavailable and its test skipped.

## STAGE2-013 · Export record layouts and reconstructed copybooks

Native record-csv (alias record_csv) and copybook share one file layout selection. The pinned cobol-rs extractor supplies field IDs, hierarchy, storage and procedure blocks, including the existing adapter for unnamed entry statements. Python missed I/O in that entry. OPEN and DELETE currently require inspecting the parser expression for file names and modes. READ INTO associates every record ID supplied by the parser for that file. WRITE and REWRITE use resolved target IDs. Direct buffers take precedence over whole-group MOVE fallback per record. Keep distinct FD associations and suppress only elementary records with their own structured replacement. Python could hide unrelated records in the same file. Ambiguous IDs and incomplete parser operands limit inference. No JCL direction or DSN inference yet. DSN stays empty. A nested associated buffer starts at byte one of its own layout.

CSV retains the 17-column table, parser condition strings and corrected STAGE2-002 File Manager codes. Copybooks normalize COMP_3 to COMP-3 and analogous usage spellings, retain fillers even under --hide-fillers, and emit each root ID once with its first file comment. An overlay without its base in the export becomes a standalone record. As in Python, omit level 66 aliases and initializers within overlays. Fixed-format wrapping rejects oversized tokens instead of losing data past column 72. A failed export may leave partial output. Literal quoting, sign position, references to external counters and compiler alignment need human review because extracted declarations lack full source fidelity. These are layout templates. No new dependencies or changes to the parser, browser, benchmark corpus or gates.

The existing native_dictionary harness compares both outputs on TEST-RECORD-IO against frozen Python with only the packed type and usage spelling corrections. GnuCOBOL compiled the reconstructed COPY and matched all 11 retained symbols by name, level, size, picture, usage, REDEFINES and OCCURS against the original, excluding the two replaced buffers. Rust checks also cover entry and nested statements, multi-record FDs, directional MOVE, REWRITE, wrapping, overlays and filler storage. Rust 31 passed, Python 423 passed with the private TT35522 test skipped. Ruff, Clippy, rustfmt, dictionary differentials and portal smoke passed.

Local Windows measurement on 2026-12-16 used one fixed-format input FD with 500 sequential level-05 PIC X(10) fields, a named paragraph with OPEN INPUT, READ and CLOSE, and fresh CLI processes with --no-cache. Time includes startup through exit, excluding validation. Alternate order each pair, one warmup pair then five measured pairs per format. An extensionless trial invoked Python portal mode and was discarded before timing equivalent .csv and .cpy outputs. Every paired output matched after newline decoding. All 500 names, positions and lengths matched arithmetic expectations and every copybook had 500 pictures and lines within 72 columns.

| Export | Frozen Python ms, median (range) | Rust release ms, median (range) |
| --- | --- | --- |
| Record CSV | 1408.16 (1394.42–1429.19) | 96.11 (90.51–100.43) |
| Copybook | 1419.21 (1409.31–1435.40) | 89.37 (87.18–94.61) |

These numbers cover a single synthetic invocation with substantial startup cost. They cannot establish portfolio throughput or isolated writer speed.

## STAGE2-014 · Excel dictionary and record reports

Rust writes standalone XLSX and optionally embeds a workbook in each native HTML dictionary or portal unit with --include-xlsx. Default generation avoids workbook processing and base64 growth. The viewer uses its existing download handler. The complete workbook reflects generation-time filler selection. Browser filtering still applies to CSV. No new browser or WASM dependencies. This covers single-program reporting. JCL bindings, Python's interactive record comparisons and browser-only WASM generation of workbooks remain separate decisions.

Workbook data uses the existing dictionary, file bindings and procedure extraction. Retain the resolved statements only for workbook requests with file records. The writer holds the workbook in memory and an embedded download also requires a byte buffer and base64 text. Creation metadata uses the ZIP epoch for reproducible exports. Length (Bytes) stays blank without a file record, correcting the previous field count. STAGE2-002 type corrections apply. Frozen headers, filters, tree labels, group and overlay highlighting replace Python's hand-built XML, rich text runs and per-cell palette. All source strings use explicit text cells. Excel format limits can fail an export.

Record tabs group more than three layouts per FD. Byte spans start at the selected buffer. Slack uses the declared overlay and target lengths, independent of hidden fillers. IO_Diff ranks direct MOVE destinations first, using equal length to break ties. Absent a transfer it accepts a sole candidate or unique equal length and labels the inference. It skips ties and same-root comparisons. Python could select the first similar length or suppress outputs based on report-like filenames. This is structural comparison with limited evidence of transfers. It does not establish lineage. The overlap sweep has no 25-field cutoff. OCCURS groups count once at their total span. Literal PIC spelling differences can register as type changes. JCL DSNs remain empty.

The locked native writer rust_xlsxwriter 0.106.0 (MIT or Apache-2.0) shares zip 9.9.0. The base64 0.22.1 crate handles embedded downloads. Windows normal and build packages increased from 54 to 60, including four indirect additions through compression features. The release executable grew from 17,819,648 to 19,373,056 bytes for the whole batch. The viewer bundle gained 26 bytes raw and 8 bytes gzip level 6. The tradeoff is maintaining a small reporting layer over an established spreadsheet writer instead of a custom OOXML serializer.

The existing differential decodes inline and shared strings, compares sheet order, populated cell addresses, types and values, checks CRCs and rejects formulas. TEST-RECORD-IO matched 365 cells across seven sheets and TEST-DATA-DICT matched 291 across two after the documented type and length corrections. Independent openpyxl 3.1.5 inspection found filters and frozen headers on all seven fixture sheets. Offline Chromium downloads from standalone HTML and extracted ZIP matched the CLI workbook byte for byte. Repeated exports and ZIP versus folder contents matched. Additional cases checked grouped tabs, ambiguous ties, a short overlay, formula-like text, hidden fillers, and tab-name collisions. Rust 33 and Python 423 passed, with one missing private TT35522 fixture. Frontend tests, type checking and build, rustfmt, Clippy, Ruff, native dictionary and portal smoke checks passed.

Local Windows XLSX measurement, 2026-12-16. Same 500-field CLI workload and timing protocol as STAGE2-013. Five paired runs after warmup, alternating order. Median Python 1599.84 ms (1592.49–1893.73), Rust 145.94 ms (139.18–178.09). Files measured 60,047 and 46,031 bytes respectively. Every pair matched decoded cells and all 500 names and start and end positions matched independent arithmetic checks outside timing. These figures include process startup and do not measure bulk portal throughput.

## STAGE2-015 · Incremental portal generation

Use --cache-dir with a trusted private directory and a fresh output path. --no-cache overrides it. Native portals remain uncached by default. Unlike Python's cache under the output path, one external cache serves both folders and ZIPs. Only successful program scripts and their typed summary facts are stored. Each build rediscovers and sorts paths, checks IDs and rebuilds the manifest, ordinal URLs, literal call links, HTML and assets. Parse failures still produce a partial portal with nonzero status. Standalone dictionary and graph generation remain uncached.

The locked BLAKE3 1.8.9 crate fingerprints the executable, rendering and parse settings, raw main source, expanded text, mapped copybook snapshots and line mappings. Use cobol-rs preprocessing on each lookup so nested COPY and SQL includes, missing files and resolution ambiguity follow the parser. Include paths and extensions affect the result through expansion, source maps and member text. The public analyzer does its own preprocessing on misses. A second fingerprint before storage rejects changed inputs. Use stable inputs throughout, since this provides no global snapshot. A failed preflight falls back to normal analysis without caching. No copied grammar or resolver. The Windows release binary grew from 19,373,056 to 20,005,376 bytes. Cargo.lock gained six packages including the hash library and build dependencies.

One slot per absolute source path means a configuration switch replaces the previous variant. A truncated or changed entry misses the content check. A local temporary file and rename keep partial writes out of valid entries. Cache writes can warn and continue after successful generation. An inaccessible cache directory at startup fails the request. The digest checks accidental corruption and stale inputs. It cannot authenticate untrusted executable scripts. Old paths leave source on disk until the private cache is removed. No implicit deletion or --clear-cache. Cached builds buffer one unit at a time. The default path still streams.

The native differential compares complete output trees and exit status to clean builds. It covers nested copybook edits including comment-only edits, edited CALL, changed ordering, removed programs, missing and restored members, workbook and filler flags, cache corruption, bypass and archived output. Rust 33 and Python 423 passed, with the same private TT35522 skip. Ruff, rustfmt, Clippy, dictionary and workbook differentials, GnuCOBOL checks and portal smoke passed. No benchmark threshold, corpus, holdout, or reference change.

Local Windows CLI measurements on 2026-12-16 include process startup, input checks and full folder publication with --portal --graph. Three runs per state, median milliseconds. Each repetition starts with a new empty cache and alternates clean-first versus cached-first for the unchanged input. Edited builds run before the corresponding clean comparison. No warmup or exclusions. Every file and relative path matched the corresponding --no-cache output outside timing.

| Workload | Clean ms | Cached ms | Reused |
| --- | ---: | ---: | ---: |
| 100 generated programs, seed 42, cold | 4960 | 6146 | 0 |
| Same programs, warm | 4960 | 4841 | 100 |
| Changed CALL in one program | 4864 | 4825 | 99 |
| Then changed SHARED.cpy from X(5) to X(9) | 4932 | 5856 | 33 |
| 20 Bank of Z programs, cold | 9992 | 10936 | 0 |
| Same Bank of Z programs, warm | 9992 | 8475 | 20 |

The generated roster, widths and calls passed the existing generator oracle. The Bank of Z source check verified 214 explicit transfer sites on each warm build. The cache saved about 15% on warm Bank of Z builds. Benefits were small on the synthetic programs, with cold builds and widespread edits slower than clean builds. Keep reuse opt-in. Rechecking expansion and writing every output are real costs. These measurements compare native refresh policies only.

## STAGE2-016 · Typed parser boundary and provenance

The parser work is on feature/typed-analysis-boundary in the separate cobol-rs repository. The primary parser checkout remains on master. The final Cargo dependency, lock and native/WASM build pin are cea6762a16e916c6cd6cc07d9ee0d63dfefa237e. No new dependency. The feature branch must remain fetchable until the revision is reachable from an enduring upstream branch.

The earlier design used the JSON procedure extractor, a fabricated entry paragraph, a source scan for COPY, and text splitting for OPEN and DELETE. Native references and file reporting now consume typed, flattened procedure blocks, resolved field IDs and operands. Entry statements, nested branches and host extraction belong to cobol-rs. DELETE already exposed a file operand. OPEN now uses grammar contexts. The parser reuses its internal statement mapping. Other verbs still expose names and field roles, and the optional browser IR retains its existing JSON schema. The SQL scan handles hosts and indicators outside quotes and comments. It does not parse full SQL or establish read/write direction. General COBOL symbol resolution can still choose the first declaration in ambiguous cases. Unsupported or absent ordinary field operands are not exhaustively diagnosed.

Ruling: keep direct routine roles, storage overlap, file associations and File Manager classification in CobolScope. Keep only typed file-relevant statements when producing workbooks. Report unresolved SQL hosts, unknown field IDs and missing file/buffer bindings through CLI warnings. Cached summaries replay these analysis warnings. There is no new diagnostics protocol or in-browser warning panel.

Ruling: carry the outermost directive line for each expansion through source maps and include it in cache validation. This fixes repeated and nested navigation. Member display names alone still cannot identify every physical path. In native JSON, copy_line is null for main-file rows. Store parent_id in place of group_ancestors, retain depth and overlay depth, and drop redefines_ancestors, initial_value and occurs_str. The viewer derives tree_guides and is_05_break from complete preorder before pagination or filtering. CSV and workbook presentation stay in their exporters. There is no compatibility adapter for legacy native JSON.

Evidence rules for reviewed differences apply to subsequent migrations. Keep original reference artifacts intact. Require both the known old value and independent evidence for the new value, demonstrate the correction on additional inputs and fail on unexpected differences. The native differential checks aliases before projecting the new schema. COPY sites are derived from frozen fixed-format source and enclosing declarations. COPY-TREE locates LEAF via WRAPPER on line 6 and directly on line 8. COPY-FORMS uses lines 8 and 12 and XFRFUN uses ACCOUNT on 125 and 128. The parser test also covers a comment decoy and SQL INCLUDE. File Manager corrections require original BI for COMP_1, COMP_2 and COMP_3. The TEST-DATA-DICT listing and a second GnuCOBOL compilation establish storage types and widths. For the independent RATE-A, RATE-B, WS-U-TIME and CNT-BIN case GnuCOBOL reports 4, 8, 8 and 4 bytes. FP, PD and BI are application labels. The workbook comparison requires the old no-record length to equal the actual field count before accepting a blank cell.

Review found that a6adb6d exposed CORRESPONDING only on MOVE. With a two-field source and only its second name in the destination, both ADD and SUBTRACT linked the wrong source field. The previous executable and the direct source example reproduced this regression. The final parser exposes the modifier on the resolved statement and tests cover all three verbs. An in-flight build of the earlier commit failed the receipt check after the pin advanced. No gate or benchmark baseline was relaxed.

Both strict parser receipts verified against cea6762 with identical lock digests. The 26 parser, 37 Rust application and 57 frontend tests passed. All 597 fields in the 14-program comparison matched the reviewed projection. Browser CSV, XLSX downloads, cache warning replay and 214 Bank of Z transfer sites passed. The final executable matched the previous one on the reordered arithmetic example.

Local Windows XFRFUN dictionary comparison against 555169f used --no-cache, one warmup and five alternating pairs with 10 ms process sampling. Every run matched its expected schema outside timing. Median wall time 702.0 to 697.6 ms, sampled CPU 640.6 to 671.9 ms, sampled peak RSS 39,309,312 to 39,518,208 bytes. JSON shrank from 327,207 to 270,650 bytes. No throughput improvement claimed.

## STAGE2-017 · Bounded parallel portfolio generation

Added opt-in `-j, --jobs <N>` (`NonZeroUsize`, default `1`, requires `--portal`, conflicts with `--dict`) using only Rust `std` (`thread::scope`, 16 MiB worker stacks, bounded `sync_channel` queues, `AtomicBool` cancel). No new crate dependency or parser change. `--jobs 1` stays on the existing sequential streaming path and remains the default until broader evidence supports changing it.

Worker count clamps to `jobs.min(paths.len())`. In-flight programs are bounded to `window = 2 * workers` via a sliding dispatch/commit window on the main thread, which drains results strictly in sorted `paths` order. Directory files, ZIP entries, `manifest.json`, call bindings, parse failure counts, cache reuse counts, warning diagnostics and duplicate-ID aborts match `--jobs 1` byte-for-byte. On commit error or duplicate program ID, `cancel` is set and channel endpoints drop before `thread::scope` joins workers so remaining work stops cleanly without deadlock. Cache temp filenames include an atomic counter alongside the process ID.

Unit tests in `rust/portal.rs` verify real concurrency, the `<= window` in-flight bound, out-of-order completion committed in strict order, early cancellation, and byte-for-byte parity across directories, ZIPs, partial failures, duplicate IDs and cold/warm caches (`jobs = 1, 4, 16`). `portal_parallel` in `tests/harness/native_dictionary.py` exercises the compiled release binary across 12 generated programs, and a 20-program Bank of Z check verified byte-for-byte directory and ZIP parity plus all 214 explicit transfer sites. No frozen benchmark, runner or threshold changed.

Local Windows CLI measurements on 2026-12-16 used the release binary (`--portal --graph`), three alternating-order runs per setting with 10 ms `psutil` RSS sampling, and byte-for-byte output tree verification against `--jobs 1` outside timing:

| Workload | `--jobs 1` ms (RSS MiB) | `--jobs 2` ms (RSS MiB) | `--jobs 4` ms (RSS MiB) | `--jobs 8` ms (RSS MiB) |
| --- | ---: | ---: | ---: | ---: |
| Bank of Z (20 programs), uncached | 2169.9 (51.5) | 1378.8 (58.9) | 1201.2 (63.7) | 801.2 (74.0) |
| Bank of Z (20 programs), warm cache | 850.4 (17.2) | 715.2 (18.4) | 427.3 (22.8) | 363.2 (30.4) |
| 100 generated programs, seed 42, uncached | 933.4 (18.7) | 373.8 (19.0) | 276.4 (18.9) | 246.1 (20.8) |
| 100 generated programs, seed 42, warm cache | 633.0 (8.4) | 352.5 (11.6) | 268.4 (11.7) | 215.6 (10.0) |
| 500 generated programs, seed 42, uncached | 991.8 (18.0) | 506.9 (18.8) | 356.0 (19.9) | 388.9 (20.3) |

Wall time improved 1.8x–3.8x at `--jobs 4`–`8` while peak RSS stayed bounded (~20 MiB across 500 generated programs and 74 MiB at `--jobs 8` on Bank of Z). On tiny synthetic programs, `--jobs 8` regressed slightly vs `--jobs 4` due to single-threaded disk writes and thread overhead; keep `--jobs 1` as the default for now.

## STAGE2-018 · Portfolio telemetry and cache retention

Added `-v, --verbose`, `--clear-cache` and `--prune-cache` to the native Rust CLI with zero new dependencies. `--clear-cache` and `--prune-cache` require `--cache-dir` and conflict with `--no-cache`.

`Cache::clear` and `Cache::prune` inspect `entry.file_type()?.is_file()` and restrict deletion strictly to regular `.unit` files in `--cache-dir`, preserving subdirectories, symlinks and non-`.unit` files. `--clear-cache` runs before portal generation; `--prune-cache` removes `.unit` files not referenced by the current run only when `failures == 0` so a transient failed build cannot wipe a healthy cache. `-v, --verbose` emits ordered `[i/N] <reused|rebuilt|failed> <id> (<relative>)` lines on the main commit thread (matching `--jobs 1` order under `--jobs > 1`) plus a final `Portal completed: ... in <ms> ms` summary.

Unit tests in `rust/main.rs` and `rust/portal.rs` cover CLI flag validation, `.unit`-only clearing, orphan pruning across `--jobs 1` and `--jobs 2`, non-pruning on parse failures, and progress/summary formatting. `portal_ops` in `tests/harness/native_dictionary.py` verifies identical ordered `--verbose` lines between `--jobs 1` and `--jobs 4`, sentinel preservation under `--clear-cache` and `--prune-cache`, and orphan removal on the release binary. No frozen benchmark, runner or threshold changed.

## STAGE2-019 · Declarative YAML rules configuration

Added opt-in `-r, --rules <FILE>` for `--graph` and `--portal --graph` (conflicts with `--dict`). Without `--rules`, `EffectiveRules::conservative()` preserves the exact prior built-in termination semantics (`STOP RUN`, `GOBACK`, `EXIT PROGRAM`, `EXEC CICS RETURN`/`ABEND`) with no naming or runtime-module heuristics.

With `--rules`, `rust/rules.rs` parses the `cobolscope-rules.yaml` schema (`runtime_modules`, `paragraph_names.strict` and case-insensitive regex `patterns`, `statement_rules.syntax_primitives`, and case-insensitive `programs.<ID>` overrides for `terminal_paragraphs`, `non_terminal_paragraphs` and `runtime_modules`). Unknown YAML fields from existing Python configs are tolerated; missing files, invalid YAML and invalid regexes fail fast at startup. `non_terminal_paragraphs` takes highest precedence. Literal `CALL '<MOD>'` matching `runtime_modules` terminates control flow in `falls_through` and `flow::analyze`; terminal routines terminate at `Op::End` without returning or falling through and classify as `ERROR_HANDLING` (unless entry). `Cache::open` hashes the canonical rules digest into the build key so editing `--rules` invalidates cached portal units.

Locked native dependencies added: `serde_yaml_ng 0.10.0` (MIT) and `regex 1.13.2` (MIT or Apache-2.0, minimal `std`/`perf`/`unicode-case` features), adding six packages total to `Cargo.lock` (`cargo tree` distinct lines grew from 75 to 83). Neither crate enters the browser WASM parser build. The Windows release binary grew from 19,968,512 to 21,425,664 bytes (+1.46 MB).

Unit tests in `rust/rules.rs`, `rust/main.rs` and `rust/tests.rs` cover conservative defaults, YAML loading, per-program overrides, `non_terminal_paragraphs` precedence, invalid YAML/regex rejection, runtime-module termination, `syntax_primitives` toggles and `ERROR_HANDLING` classification. `rules_cli` in `tests/harness/native_dictionary.py` verifies `--graph --rules`, `--portal --graph --cache-dir --rules` cache invalidation and fail-fast error handling on the release binary. No frozen benchmark, runner or threshold changed.

## STAGE2-020 · Inline REDEFINES overlays in native Excel record sheets

Owner-approved UX simplification over the legacy Python workbook layout (`STAGE2-014`): native Excel record tabs now render `REDEFINES` overlays inline in COBOL declaration order with overlay row shading, a `REDEFINES` column populated for the overlay root and all descendants (so Excel AutoFilter `(Blanks)` isolates the base layout), and inline `TRAILING SLACK BYTES (unmapped)` warning rows when an overlay is shorter than its target. The separate `Redefines_Overlays` sheet and redundant `[Alt: REDEFINES ...]` badges were removed. Legacy Python workbook comparison (`compare_workbook` in `tests/harness/native_dictionary.py`) retains the original Python layout check and is not silently relaxed.

## STAGE2-021 · Scope disposition for remaining Python features (Option B)

Owner-approved keep / separate / retire decisions recorded before porting further legacy features:

- **Retire (do not port to Rust):** Direct SVG export (use `--graph-format dot` with external Graphviz), raw IR and transition JSON dumps (`--save-transitions`, `--cfg-format`), multiple `--asset-mode` variants, graph cloning / postdominator basic-block grouping / McCabe complexity scores, and dynamic `CALL` target heuristics.
- **Keep separate from native CLI:** Public demo and WASM live workspace (`--demo`, `--enable-wasm`) remain a static `frontend/` + GitHub Pages build pinned to the same `cobol-rs` revision so `cobolscope` stays strictly offline and lightweight.
- **Keep and port next:** Lightweight JCL `EXEC PGM=` + `DD DSN=` extraction (populating `DSN` in `record-csv`/XLSX and basic Job → Program → Dataset portal links, without brittle utility-specific heuristics) and a portfolio shared-copybook index (`copybook → [programs]` in `manifest.json`).
- **Defer:** Deep cross-program `LINKAGE` argument dataflow and full DB2/Adabas table lineage until a concrete need warrants a dedicated parser.

## STAGE2-022 · Portfolio shared-copybook index and native JCL parser / DSN bindings

Implemented both STAGE2-021 "Keep and port next" items cleanly in native Rust without adding new crate dependencies:

- **Portfolio shared-copybook index (`rust/portal.rs`):** Every analyzed program collects normalized copybook names into `Summary.copybooks`, and `manifest["portfolio"]["copybook_usage"]` records sorted `copybook -> [programs]` arrays across the portfolio.
- **Native JCL parser (`rust/jcl.rs`):** Ports `cobolscope/parser/jcl_parser.py`, `cobolscope/models/jcl.py` and `cobolscope/graph/jcl_graph.py` while keeping all non-ASCII character classes out of `regex` crate calls (`unicode-perl` stays disabled): JCL card continuations across `//*` comments and open quotes, instream `DD */DATA`, `&SYM`/`&&TEMP` symbol resolution (`SET`, `EXEC`, `PROC` defaults), `PROC`/`PEND` expansion and step/DD overrides, 3-positional `DISP` parsing and `active_passed_datasets` propagation, GDG base/`gdg_generation` extraction, `STEPLIB`, TSO `IKJEFT01`/`1A`/`1B`/`1C` `SYSTSIN` `RUN PROGRAM(...)` extraction, and Cytoscape elements with both `"type"` and `"node_type"` (`"step"` / `"dataset"`) plus collision-safe step/dataset/edge IDs. `JclJob::job_card` uses `BTreeMap` so serialization and cache digests stay deterministic across processes.
- **CLI, portal & DSN bindings (`rust/main.rs`, `rust/portal.rs`, `rust/portal/cache.rs`, `rust/dictionary.rs`, `rust/dictionary/records.rs`, `rust/dictionary/records/xlsx.rs`):** Added repeatable `-J, --jcl <PATH>` for `--dict` (`record-csv` and `xlsx` `Overview` `DSN` column matched via `SELECT`/`ASSIGN TO`, skipping `DUMMY`/`SCRATCH`/`INLINE`/`SYSOUT` and carrying concatenated `CONCAT` DDs) and `--portal` (with canonical path deduplication and pre-output duplicate job checks); single-file `.jcl`/`.job` `--graph` `JclJob` JSON export; portal JCL discovery (`data/job_{i}.js`, `manifest["jobs"]`, `program["jcl_invocations"]` `{job_name, step_name}`, conditional `assets/vendor.bundle.js` and `.sidebar-scope-selector`); and `Cache::open` build-key invalidation when `include_xlsx` pairs with JCL datasets.

`jcl_differential` and `jcl_portal_and_dsn` in `tests/harness/native_dictionary.py` verify exact field-for-field differential parity against Python `parse_jcl_file` across all 4 multi-step fixtures (`AMLCHK12_12step.jcl`, `BILLCL01_3step.jcl`, `BNKCYC20_20step.jcl`, `EOMP7001_7step.jcl`), portal job artifacts, and `record-csv`/`xlsx` `DSN` population on the release binary. No frozen benchmark, runner or threshold changed.

## STAGE2-023 · Typed STOP/EXIT/CICS boundary cleanup and Slate Excel theme parity across non-overview sheets

- **Typed parser boundary (`cobol-rs` `75a79b4`):** Added `StopKind` (`Run | Literal`), `ExitKind` (`Plain | Program | Other`), and `cics_commands: Vec<String>` on `StatementDetails` in `cobol-rs/src/asg/statement_asg.rs` (`origin/master` `75a79b4be5f53b0f23a5f2ba152ad21c31d660f3`) and updated `scripts/cobol-rs.rev`, `Cargo.toml`, and `Cargo.lock`.
- **Zero `raw_text` / `raw_payload` inspection in native Rust (`rust/graph.rs`, `rust/graph/flow.rs`, `rust/graph/profile.rs`):** Removed `cics_commands(&StatementAsg)` and all `stmt.raw_text` / `stmt.details.raw_payload` string checks, consuming `stmt.details.stop_kind`, `stmt.details.exit_kind`, and `stmt.details.cics_commands` directly.
- **Slate/Tailwind Excel format across non-overview sheets (`rust/dictionary/records/xlsx.rs`, `rust/dictionary/records/xlsx/comparison.rs`):** Extracted shared `add_slate_sheet`, `tree_guide`, and `write_structure_cell` helpers so `Full_Dictionary` and `IO_Diff` share the white `#FFFFFF`/`#2563EB`-accent Slate header, 20px row height, Consolas tree guides, `LVL`/type/status pill badges, and overlay/filler styling of per-record layout tabs (while keeping `Overview` with its dark `#1E293B` summary header and zero autofilter dropdowns on any sheet). Verified by `non_overview_sheets_use_slate_tailwind_format_without_autofilters`.

## STAGE2-024 · Standalone native CLI release packaging, CI matrix & clean-checkout qualification (Option C)

- **Standalone native CLI packaging ([scripts/package_native.py](../../scripts/package_native.py), [rust/main.rs](../../rust/main.rs)):** Added `--version` (`#[command(version)]`) to `Cli` and built `package_native.py` to enforce `scripts/cobol-rs.rev` == `Cargo.lock`, build `cobolscope` cleanly via Cargo, bundle only the standalone binary plus `LICENSE`/`NOTICE`/`README.md` into `.zip` (Windows) or `.tar.gz` (POSIX) + `.sha256` + provenance JSON, and verify archive hashes, zero Python contamination, optional macOS Mach-O deployment minimums, and isolated `--verify-run` execution (`--version`, `--dict`, `--dict-format xlsx --jcl`, `--portal --graph`) from an empty working directory. Covered by `tests/test_native_packaging.py` (7 unit tests).
- **Hosted Linux/Windows/macOS CI & Release workflows ([.github/workflows/ci.yml](../../.github/workflows/ci.yml), [.github/workflows/release.yml](../../.github/workflows/release.yml)):** Added `native-cli` CI matrix (`ubuntu-latest`, `windows-latest`, `macos-latest`) running `cargo fmt --check`, `cargo clippy --locked --all-targets -- -D warnings`, `cargo test --locked`, and `scripts/package_native.py --strict --verify-run`; added `build-native-cli` release matrix (`x86_64-unknown-linux-musl`, `x86_64-pc-windows-msvc`, `aarch64-apple-darwin`, `x86_64-apple-darwin`) cross-checked in `verify-release` and published alongside Python wheels, sdist, and `cobol-rs-wasm.tar.gz`.
- **Clean-checkout qualification (`scripts/qualify_parser.py` on detached worktree `81e546a`):** Included `rust/`, `Cargo.toml`, and `Cargo.lock` in `PRODUCT_INPUTS` and executed the full clean-checkout qualification suite on `cobol-rs` `75a79b4be5f53b0f23a5f2ba152ad21c31d660f3`: `build_native.py --strict`, `build_wasm.py --strict` (`cobol_rs.js` + `cobol_rs_bg.wasm`), `qualify_parser.py` (`81 passed in 30.35s` across `test_native_parser.py`, `test_gnucobol_parity.py`, and Chromium Playwright `test_wasm_portal_e2e.py`; `product_sha256` `5d2cb281...`), `build_wasm.py --verify-archive`, and `package_native.py --strict --verify-run` (`cobolscope-0.1.0-x86_64-pc-windows-msvc.zip` `4d37ee50...`, binary `8d1b40ff...`). No frozen benchmark, runner or threshold changed.

## STAGE2-025 · Grammar source inclusion & `tableCall` SLL disambiguation (`cobol-rs` `348cd4a`)

- **ANTLR4 grammar sources (`cobol-rs` `0df14c8`):** Committed `crates/cobol-grammar/grammar/Cobol.g4` (`77,212` bytes) and `CobolPreprocessor.g4` (`16,765` bytes) into `cobol-rs`.
- **`tableCall` SLL lookahead disambiguation (`cobol-rs` `348cd4a`):** Added `next_paren_is_ref_mod` in `CobolParser::tableCall` (scanning top-level `:` inside `(...)` before entering `(subscript)` iterations) plus `table_subscript_followed_by_reference_modifier_parses_strictly` in `cobol-rs/tests/typed_analysis.rs` (`28` `cobol-rs` tests passing). Eliminates unnecessary Stage 1 SLL -> Stage 2 LL fallback on `table(idx)(start:len)` constructs without changing parse semantics.
- **Pin bump & qualification (`9e6209c`):** Updated `scripts/cobol-rs.rev`, `Cargo.toml`, and `Cargo.lock` to `348cd4ad7b47b96fe5269e902563d1d827a29350`. Clean-checkout qualification (`build_native.py --strict`, `build_wasm.py --strict`, `qualify_parser.py`) passed `81/81` cases in `19.23s` with verified native and WASM receipts. Local CLI benchmark on a `11,427`-line workload dropped from `38.91s` (`HTML`) / `39.34s` (`XLSX`) to `2.01s` (`HTML`) / `1.42s` (`XLSX`).
