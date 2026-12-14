# CobolScope migration to Rust and TypeScript

14 December 2026 · Design for approval

## Product contract

One team generates a self-contained portal locally. A recipient can open it from disk, offline, with no server, WASM or installed toolchain. The native Rust CLI handles ingestion, batch work and exports. An optional browser worker can analyze edits and small inputs locally. For larger inputs the portal recommends the native CLI and keeps existing results available. Never upload source or silently truncate analysis.

Optimize for 100–1,000 programs. Preserve responsiveness for 1–10 and validate resources at 10,000. Larger enterprise runs are exploratory. A UI redesign, global index, cross-team synchronization and production job-stream semantics are separate projects. No legacy Python API, command spelling, cache format or artifact layout requires compatibility. Correct meaning, useful workflows and installation simplicity do.

Ship standalone native executables with built portal assets and optional matching WASM assets. Also package the same CLI as binary-only wheels via Maturin for `uv tool install cobolscope`. uv manages its own environment. Executing the standalone product needs no Python, Node, JVM or Rust installation. Keep Python temporarily as a frozen comparison implementation, then retire it from active verification once independent tests cover its responsibilities.

## Approaches and decisions

| Decision | Selected approach and reason | Alternatives considered |
| --- | --- | --- |
| Ownership | Rust analysis and CLI with TypeScript presentation and general graph exploration. One semantic implementation can serve both targets. | TS orchestration adds a native boundary and runtime. Rust producing every view couples analysis to UI changes. |
| Parser | Separate cobol-rs repository, Cargo Git dependency pinned to a full commit. Upgrade explicitly. | A submodule adds checkout management. A monorepo couples releases and audiences. |
| Browser | Equivalent semantics for shared operations. WASM is optional. | Full batch parity entails browser resource and filesystem work outside the team workflow. |
| Interactive analysis | Rust emits relationships and evidence. TS traverses these on demand. | Precomputing every query risks artifact growth. Requiring WASM for traversal breaks offline users without the module. |
| Scope | Established capabilities first. Reassess prototypes individually. | Porting everything entrenches speculative designs. Deleting everything experimental risks losing useful work. |

The scope and boundaries above reflect the discussion. The detailed checks, fixtures, thresholds policy and staging below are proposed engineering defaults for review. No speedup, capacity or library benchmark has yet been established.

## Proposed first-release checks

- Start with the CLI's FIXED default, VARIABLE and TANDEM. Capture the pinned parser's options, directive handling, copybook search order and strict versus tolerant diagnostics. Require a positive and negative example per format. Cover the documented COBOL-85 subset exercised by the fixtures and explicitly label IBM extensions. No blanket dialect certification. Use the selected dialect and options to determine the authoritative specification for each claim. Keep incompatible compiler modes in separate test vectors. If no mode is specified and interpretations disagree, report uncertainty and require a reviewed decision before asserting a value.
- Qualify standalone and uv installs on Linux x86-64, Windows x86-64 and macOS ARM64 as a starting matrix based on the three release jobs. Record exact OS images and architectures. Only advertise additional targets after equivalent checks.
- Gate static offline use from file URLs on Chromium, Firefox and WebKit. Test local search, graph navigation, source and copybook inspection, dictionaries and traversal with all network access blocked. Gate WASM-enabled preview on static HTTP hosting in those engines with local assets only. Require paste, edit, small multi-file upload including copybooks, diagnostics and standalone ZIP export. Unpack and open the ZIP offline with WASM disabled. Exercise local WASM where available. On restricted file origins require clear fallback to static viewing and native generation when workers cannot run. Record the change from the current main-thread fallback in the ledger and measure responsiveness before approving it.

## Ownership and inventory

Assign by audience before language. A reusable fact about the COBOL language belongs in cobol-rs. A conclusion drawn for a CobolScope user belongs in CobolScope. Keep UI state and view choices in the portal. Dependencies point from adapters to analysis to parser. The core takes data and options, returns facts and structured diagnostics, and knows nothing about browser APIs, files on disk, CLI flags or HTML.

| Existing area | Destination and disposition | Evidence before acceptance |
| --- | --- | --- |
| parser/runner, models including PIC, data, records and statements | Consume typed cobol-rs results directly. Audit preprocessing, copybooks, source mapping, symbols, PIC, OCCURS, REDEFINES and offsets upstream. Keep product projections in CobolScope. | Compiler listings, hand calculations, source spans, dialect diagnostics |
| dictionary, graph builders, classifier, cloning, termination, reachability | Established Rust core. Separate heuristics and their evidence from language facts. | Reviewed graph fixtures, independent small-graph solver, dictionary invariants |
| cli, pipeline, cache, assets, wasm_assets, portal, graph renderers, xlsx_writer | Native adapters and TS views. Retain team generation, dictionary and graph exports. Reassess formats separately before removing any. | Cold/warm/edit equivalence, decoded exports, CLI and browser workflows |
| frontend types, WASM IR adapter, routine classifier and worker | TS for display, navigation and generic traversal. Move duplicated semantic decisions into Rust. Bind selected core operations in a CobolScope WASM adapter. | Common query vectors, worker failure and offline tests |
| JCL parser, models and graph, portfolio linker, blast radius, subsystem enrichment, rules and rules_generator | Review individually after core. Preserve examples and evidence. JCL and cross-portfolio behavior are experimental. Confirm maturity of remaining items before assigning it. | Explicit retain, redesign, defer or retire decision per capability, with reasons and affected outputs |
| setup, packaging, scripts and tests | Replace product build steps and move durable checks to Rust, TS or external test harnesses. Archive reproducible Python reference. | Clean installs and independent verification without production Python |

Before porting, map every tracked Python module, CLI operation and generated output to an inventory row, owner, consumer, disposition, tests and status. Trace dependencies from established features into prototypes. Extract only the required facts. Review any capability loss explicitly. Keep harnesses, fixtures and cobc outside production code.

Use scoped identities and source provenance. Preserve ambiguous and unresolved references, including external calls. Test repeated program names across directories. Keep discovery separate from linking and load per-program detail on demand. No enterprise service is implied.

## Contracts and dependencies

Use direct Rust calls and typed values in-process. At external boundaries define small, versioned product records with identifiers, reference status, source locations, diagnostics and units. Specify ordering, absent versus null, encoding, index bases and safe handling of integers beyond JS precision. Never expose parser internals as the portal schema.

Retain local script loading of JSON-compatible unit data and a manifest so file URLs work without fetch. Escape embedded source safely. Test hostile strings, Unicode, corrupt data and unsupported versions. Generate TS definitions from Rust with ts-rs if it represents the wire contract accurately. Check regeneration in CI and validate actual serialized fixtures at runtime. Types alone cannot validate loaded data.

For example, Rust decides aliasing, call argument binding and propagation eligibility. TS can follow eligible edges with a visited set. Test cycles, disconnected components, ambiguous calls and excluded edges. If a query needs new domain reasoning, emit sufficient facts or scope it to optional analysis. Document and review any reduction in static capability.

Use wasm-bindgen in an optional worker. Compare JSON and serde-wasm-bindgen with the same payloads, measuring conversion, worker messaging, memory and total latency. Check maps, optional fields and integer round trips. Missing, blocked or failed WASM must leave the static portal usable, explain unavailable features and offer native processing. Keep analysis off the UI thread. Determine workload warnings from measured browser limits.

| Area | Starting choice | Decision test |
| --- | --- | --- |
| CLI and errors | clap with minimal features, thiserror, evaluate anyhow at CLI boundary | Actionable diagnostics, exit behavior and binary cost |
| Serialization and cache | serde and serde_json, evaluate blake3 for identity | Compare cold reads, changed copybooks and full invalidation. Consider binary formats only if profiling warrants it. |
| Discovery and parallelism | Standard library first, compare walkdir and rayon where useful | Correct traversal, bounded workers, deterministic output, memory and throughput |
| Graphs | Evaluate petgraph for standard algorithms | Compare domain fit, peak memory and correctness against simple reference graphs |
| Output | Compare MiniJinja and Askama, use csv for CSV, evaluate rust_xlsxwriter | Escaping, maintenance, decoded content, packaging and time |
| Portal | Existing strict TS, Vite, CodeMirror, fflate and visualization libraries | Reuse working behavior. Measure shipped bytes and responsiveness. |
| Verification | Criterion, proptest, Vitest, Playwright, optional insta | Development only. Snapshots require semantic assertions. |

Before adopting a dependency record the problem, existing alternatives, maintenance, license, transitive count, features, clean build time and stripped/compressed size delta per target. Separate native, shared, browser and development dependency trees. Zero native-only export dependencies in WASM. No new runtime, database or framework without measured need. Pin locks. Prefer maintained libraries for general problems. Keep domain policies visible and testable.

## Prerequisite before any performance baseline

Today scripts/build_native.py can install Git HEAD and scripts/build_wasm.py pins 2c9039d1fc7f31fc593c66105a32290b0178a6a2. Both prefer a sibling checkout and native staging can reuse an existing executable. Treat the WASM pin as a candidate pending verification.

1. Select a full SHA that passes the required native and browser correctness checks. Use one authoritative pin for both staging paths, later the Cargo workspace dependency with a committed lock. Check release, Pages, CI and local builds against it.
2. Require explicit development overrides. Report resolved SHA, dirty status, toolchain, target, features and artifact hash. Reject overrides, stale artifacts, mismatched revisions and dirty sources in release and baseline jobs. Build in clean directories with locked dependencies.
3. Exercise clean checkout, conflicting sibling, stale binary, deliberate mismatch and offline use of staged artifacts. Verify native and WASM provenance plus equivalent shared results. Resolve failures before timing.
4. Freeze the verified Python product, parser, frontend, lockfiles, fixtures and tools by revision and hash. Preserve reproduction instructions. If parser changes later, rerun both implementations against the new pin where possible and report original and matched comparisons separately. Isolate parser effects with captured inputs when interfaces diverge.

## Confirmation protocol

For each feature define expected facts, exclusions, error behavior and supported dialects before porting. Compare canonical facts including multiplicity, identifiers, locations and edge types in both directions. Normalize only reviewed representational differences such as timestamps or unordered collections. Never drop unknown fields, duplicates, errors or unresolved references to make comparisons pass.

| Claim | Independent check | Required negative case |
| --- | --- | --- |
| Language and layout | Applicable dialect documentation, hand-calculated records and versioned GnuCOBOL listings for GETCOMPY, GETSCODE and TEST-COMPLEX-LAYOUT. Record flags and limits of listing extraction. | Duplicate names, FILLER, overlays and a deliberately shifted offset |
| Graph and reachability | Hand-labelled edges and paths. Exhaustively enumerate bounded small cases with an independent reference interpreter for calls and returns. | Wrong return site, unreachable edge, infinite cycle and missing edge |
| Dictionary and exports | Independently decode CSV, workbook cells, graph data and rendered pages. Compare counts and representative content to source-derived expectations. | Dropped record, escaped text and broken link |
| Caching | Compare fresh, cached and incremental results after edits to source, copybooks, options and parser identity | Stale dependent, deletion, interrupted write and corrupted cache |
| Portal | Playwright opens generated file URLs offline with WASM absent, disabled, failed and enabled. Exercise search, traversal, navigation, editing where supported and recovery. | Missing unit, malformed contract and failed worker |
| Packaging | Install built wheel with uv in a clean environment and unpack standalone release on every supported target. Generate and open a portal. | Standalone run with no language toolchains on PATH |

Use property tests for invariants and semantics-preserving changes such as valid whitespace changes and consistent renaming. Demonstrate that the checks detect seeded faults. Python differential tests capture prior behavior. Native/WASM agreement detects target drift. Neither proves correctness when implementations share a defect. NIST inputs exercise coverage. Only independently asserted outcomes count as oracle evidence.

Require zero unexplained differences, zero missing required inputs, zero skipped mandatory cases, no unexpected crashes and passing negative controls. Report counts by workload and operation, including expected rejections. Investigate contradictions against the applicable dialect and primary evidence. Block the affected capability if unresolved.

## Benchmark protocol

Freeze a versioned manifest before candidate work. Include input hashes, options, expected outputs or independent checks, generator version and seeds, cache state, concurrency, timeouts, machine, memory limit, browser and tool versions. Assign each input to development or holdout by program family so related variants stay together. Keep an independently selected unseen corpus or sealed generator seeds outside tuning runs. Replace exposed holdouts for future tuning.

| Workload | Measurements |
| --- | --- |
| Single small fixture and largest supported real program by source bytes | Process startup, parse, analyze, export and total time |
| Bank of Z with 31 tracked COBOL files and 42 copybooks | Cold generation, repeat generation, single-program edit and shared-copybook edit |
| NIST source inventory of 459 CBL files and 51 CPY files | Per-file outcomes, throughput, memory and diagnostics. Record normalization and unsupported inputs explicitly. |
| Four JCL fixtures and portfolio examples | Characterization only until each feature is retained |
| Seeded 100, 1,000 and 10,000 program portfolios | Vary sizes, copybook sharing, fan-out, cycles, collisions and disconnected teams. Track scaling and peak memory. |
| Malformed, deeply nested and unresolved cases | Bounded failure time, diagnostics and partial output behavior |
| Browser on equivalent small and team portals | First usable view, unit load, search and traversal latency, long tasks, worker startup and edit-to-result time |

Run optimized locked builds on the same idle host with fixed worker counts. Measure defaults separately. Distinguish empty application cache from warm application cache and record OS cache conditions. Alternate paired run order. Include startup, I/O, boundary conversion and output writing in end-to-end time. Capture process-tree CPU and peak resident memory, throughput, raw and compressed bytes, installation time and separate allocation profiles. Verify every run outside the timed region against the declared workload. Retain failures, timeouts and raw samples.

Proposed minimums are three warm-ups for steady-state tests and 30 measured pairs per primary case. Use 100 observations for interactive p95 gates. Report median, p95 where supported, dispersion and paired bootstrap 95% intervals. Run five complete 10,000-program pairs for capacity and report all results without tail claims. For long runs split CI smoke checks from dedicated release measurements. Never substitute smoke results for qualification.

After baseline repeats and before implementing a replacement, commit numerical budgets per workload for latency, memory, artifact size and throughput, with units, rationale and noise estimates. Set absolute browser responsiveness and capacity limits on named reference hardware. For lower-is-better metrics require the upper confidence bound of candidate/reference to fit the registered ceiling, with inverse treatment for throughput. Use observed maxima for capacity caps. If inconclusive, repeat a predeclared larger sample or leave undecided. A new metric without a baseline needs an absolute target. Publish every result separately. No aggregate score can hide a failed gate.

Compare TS and Rust only where both meet the product contract. Use identical work and include transfer and rendering costs. If both pass and differences are immaterial, prefer fewer dependencies, less duplication and the simpler interface. Record the evidence. No fixture branching, selective output, benchmark-only fast paths, silent exclusions or post hoc threshold changes. Any methodology change requires review, versioning and rerunning both sides.

## Review, rollout and retirement

Maintain a versioned migration ledger in docs/migration/ alongside the inventory and benchmark manifests. Link raw reports by stable artifact location and checksum. Each entry records ID, stage, owner, old behavior or design, proposed change, reason, alternatives, trade-offs, independent evidence, affected targets, tests, before/after metrics, review status and follow-up. Include model-selected shortcuts, omitted features and representation changes. Mark unmeasured values explicitly.

Fix confirmed defects during the stage that uncovers them. First reproduce the failure, add an independent regression expectation, isolate the correction in a reviewable change, then rerun affected checks. Preserve the original comparison and link the exact expected difference to the ledger. Never regenerate goldens merely to accept candidate output. Block dependent migration work on unresolved correctness decisions.

1. Establish inventory, reproducible parser builds, independent checks, baseline and frozen budgets, in that order.
2. Prove one vertical slice from source through record layout, dictionary, native export and static portal. Validate the optional browser path against the same facts.
3. Move established graph and reachability functions, then batch orchestration, caching and remaining established exports. Validate contracts and offline behavior at each boundary.
4. Reassess experimental areas individually. Port retained capabilities through the same gates. Document deferred and retired workflows.
5. Confirm clean installations, complete holdout runs, no runtime Python dependencies, reviewed deviations and independent coverage for every retained claim. Preserve the last reproducible reference and rollback instructions before deleting active Python paths.

At each stage run ruff check cobolscope tests and pytest while Python remains. Add locked Cargo tests, formatting and linting, frontend typecheck, lint, Vitest, production build and browser checks as applicable. Explicitly verify required suites executed. Replace retired Python checks with equivalent independent coverage before changing repository verification instructions. Keep the last passing release available for rollback. Ship no hidden Python fallback.

The builder may choose internal module names, implementation order within a stage, test runners and equivalent library substitutions supported by recorded evidence. Changes to audience boundaries, mandatory capabilities, correctness criteria or approved budgets require explicit review.
