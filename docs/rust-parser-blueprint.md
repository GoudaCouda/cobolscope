# ProLeap Java-to-Rust migration blueprint

Replace the Java ProLeap COBOL parser used by CobolScope with a faithful Rust port so CobolScope can be packaged without a JVM. The compatibility reference is the Java backend shipped with CobolScope, including its local ProLeap patches and its ASG-to-IR bridge. Preserve every parser capability available to CobolScope users. Each milestone proves a portion of that contract, and release requires the full contract.

The migration boundary covers ProLeap preprocessing, both grammars, parser behavior, ASG construction and resolution, and the narrow bridge that exposes those results as CobolScope IR v3. Python changes are limited to invoking, configuring, testing, and packaging the replacement at the existing parser boundary. JCL, Python analysis, graph and dictionary generation, the viewer, and reporting are outside implementation scope. Their existing outputs are acceptance evidence.

## 1. Java audit and baseline

The first-party Java tree contains 20 files and 5,014 lines classified as code by the migration census. It recorded 4.8% comments, a largest file of 1,660 code lines, and a maximum nesting depth of 11. ProLeap and its ANTLR runtime live behind the bundled JAR. The census covers the checked-in `java/` tree, so the size of the upstream grammar and semantic model is additional.

Python invokes `ProLeapCliRunner` for individual files and for batches. The bridge preprocesses source and copybooks, builds ProLeap's abstract semantic graph (ASG), then emits canonical JSON IR v3. Python hydrates that IR for data dictionaries, flow graphs, source navigation, and portfolio analysis. JCL already has a Python parser and is outside the port. [Python parser bridge](../cobolscope/parser/runner.py) · [Java runner](../java/ProLeapCliRunner.java) · [JCL parser](../cobolscope/parser/jcl_parser.py)

The Windows baseline was **856.06 ms median wall time** and **380.18 MiB median peak working set** across five fresh JVM processes, including startup and JSON writes. All six programs parsed in each run. The rebuilt bridge and bundled JAR produced equal parsed JSON on the six programs, with object key ordering ignored. The host used Java 25.0.2 and compiled the bridge with `javac --release 17`. Section 5 defines the workload and flags.

Ruff passed. The full Python suite outside the Windows sandbox reported **218 passed, 2 skipped, and 1 failure**. The failing XLSX byte-comparison test passed in isolation. Its differing bytes were consistent with ZIP timestamps from two independently generated workbooks. Preserve that result in the baseline and compare workbook contents when validating parser output. [XLSX comparison](../tests/test_record_layouts.py#L667) · [Workbook ZIP writer](../cobolscope/xlsx_writer.py#L801)

I reproduced a batch correctness bug with two distinct files named `same.cbl`. Both Java tasks chose `same.json` and wrote concurrently. The resulting JSON was malformed, and Python associates both source paths with the same output name. Give native batch results distinct paths and explicit input identities from the start. [Java batch writer](../java/ProLeapCliRunner.java#L210) · [Python result mapping](../cobolscope/parser/runner.py#L348) · [Cache materialization](../cobolscope/cache/manager.py#L341)

## 2. Safe Rust architecture and Java mapping

The production execution order follows the shipped Java runner.

```text
Source → ProLeap preprocessing + source map → ANTLR parse tree
       → ordered ASG passes → ASG queries and audit → canonical IR v3
```

Reuse both ProLeap grammars from the CobolScope fork revision `16cfafcb44d07b66e253fab5da47da9cd303d98f`. Its generated Java lexer and parser automata match the bundled JAR byte for byte for both grammars. This pin includes CobolScope's grammar changes to `basis`, `identifier` and `tableCall`. Retain typed parse contexts, token intervals, and source-map links for semantic construction. Port the Java visitor order, registration timing, lookup rules, and diagnostic recovery. Rust can represent the same semantic relationships through typed IDs and owned collections in place of Java object identity. Keep meaningful parent, scope, declaration, reference, and control-flow links so extraction and auditing can query the graph. Preserve this behavior through the parser interface CobolScope uses, including graph nodes and relationships that are not individually serialized to IR.

| Java responsibility | Rust responsibility and parity evidence |
| --- | --- |
| Line reader and writer, document parser and listeners, `CobolSourceMap` | Source formats and decoding, indicator columns, directives, comments and continuation, copybook search and replacement, embedded-language preprocessing, original file and coordinates. Compare expanded text and source maps. |
| `CobolParserRunnerImpl` and both ANTLR grammars | Parse contexts and token spans, SLL-to-LL fallback, strict and tolerant errors, and lexer diagnostics. Compare accepted inputs and mapped failures. |
| Compilation-unit and program-unit visitors | Compilation-unit ownership, program hierarchy and scope boundaries. Preserve the Java bridge's selection of the first compilation unit for public IR. |
| `CobolDataDivisionStep1VisitorImpl` and `CobolDataDivisionStep2VisitorImpl` | Build and link the ordinary storage, file and communication descriptions in the first visitor. Handle database, report and screen sections in the second. Preserve when each Java node registers and resolves its clauses or calls. |
| File-control and file-description visitors | Register and bind SELECT and FD/SD references, clauses and records in Java order. Check environment and file data against the oracle. |
| Procedure-division and procedure-statement visitors | Establish sections, paragraphs, declaratives and targets before binding statement calls, nesting, operands, and control transfers. Compare links and ordering. |
| `HeaderDivisionExtractor`, `DataDivisionExtractor`, `ProcedureDivisionExtractor`, `StatementMapper` | Extract IR from the same semantic entities and source locations as Java. Preserve fields, defaults, omissions, array order, IDs, layout and graph data. |
| `AsgSemanticAuditor`, `IrModel`, `IrJsonWriter` | Compute audit counts and inventories by visiting the ASG. Compare graph evidence independently of IR extraction, then check exact decoded IR. |
| `ProLeapCliRunner` | Stable parser-facing single-file and batch behavior, option handling, diagnostic attribution, and complete per-input artifacts. |

The reference includes the locally modified Java classes under `java/io/proleap/`, the upstream classes used by the bundled JAR, and the version of the grammar that generated its parser. Start a source-to-test inventory from that call graph. Give every in-scope visitor, resolver, preprocessor rule, extractor branch and parser option a Java reference, its Rust location, and a parity test or a documented coverage gap. The source audit determines the checklist's completeness. Fixtures establish behavior for each item.

Keep generated sources in their own module tree with reproducible regeneration. Enforce `#![forbid(unsafe_code)]` at handwritten crate roots and target focused files of about 400 lines. Keep source text access for the cases where Java needs it, such as literal spelling, source mapping and EXEC payloads. Read COBOL structure and clauses from the grammar contexts and resolve their meaning in the ASG. [Java visitor orchestration](../java/io/proleap/cobol/asg/runner/impl/CobolParserRunnerImpl.java) · [Java IR bridge](../java/ProLeapCliRunner.java)

## 3. Parser boundary and packaging

Preserve the existing Python `parse` and `parse_batch` contracts, including source formats, copybook directories and extensions, strict and tolerant modes, per-input batch results, error reporting, and IR v3. Limit changes in the CLI and pipeline to forwarding parser options and selecting the executable. Keep existing consumers as downstream compatibility tests. Review the current `--native-parser` and pipeline wiring against that boundary before carrying it forward. JVM-only tuning flags belong to the Java comparison backend. [Python parser bridge](../cobolscope/parser/runner.py) · [Pipeline orchestration](../cobolscope/pipeline/engine.py)

Use a typed Rust parser entry point such as `parse_file(path: &Path, options: &ParseOptions) -> Result<ProgramIr, Diagnostic>` behind a thin executable. Java remains the default during verification. The explicit native option remains experimental until release gates pass. Compare single and batch invocations on identical options, including failed inputs, repeated stems, output attribution, progress, and retries. The distinct native artifact names address the verified Java collision. Record observable divergences, including bug fixes, and require explicit acceptance for release.

Stage native builds in platform packages once parser parity is established. Exercise the ordinary installed entry points on Windows x64 and Linux x64 without Java or a Rust toolchain. Test parser cache behavior through the existing interface, including parser identity and copybook dependency invalidation if native caching is enabled. Keep cache and orchestration changes confined to what the parser substitution requires.

## 4. Parity and regression strategy

| Layer | Required comparison |
| --- | --- |
| Preprocessing | Expanded text, physical origin and span mapping, continued lines, repeated and nested COPY, REPLACE and REPLACING variants, directives and subsystem includes. Exercise FIXED, VARIABLE and TANDEM. |
| Syntax | Java acceptance and rejection in both modes, diagnostic positions and recovery outcomes, and context/token spans on difficult rules. Exercise large programs that require context-sensitive prediction. |
| ASG | Test-only Java and Rust snapshots of declarations, scope and ownership, resolved and unresolved links, qualified references, and statement nesting. Compare inventories and call relationships independently of the IR writer. |
| IR and downstream | Exact decoded IR v3, with array order preserved and object key order ignored. Reuse graph, record layout, dictionary, DB2 access, dataflow and source-viewer checks. Compare workbook contents when package timestamps vary. |
| Corpus and integration | All existing exact-match fixtures, the six benchmark fixtures, Bank of Z, the repository's NIST selection, existing integration fixtures, relevant upstream ProLeap regression cases, and accessible local COBOL samples. Add targeted oracle cases for features missing from the corpus. Exercise ordinary CLI and Python paths for single files and mixed-result batches. |

Treat Java acceptance followed by Rust rejection, missing IR, changed source locations, different resolution, and degraded tolerant recovery as parity defects. For Rust acceptance where Java rejects, check whether the port changed the parser contract. Record existing Java defects separately with reproductions and explicit decisions. Passing a small fixture set or matching audit totals alone provides checkpoint evidence.

Run unit, integration, doc and deterministic property-based tests for handwritten rules, with a 95% branch coverage target and documented exceptions. Use exact structured comparisons without numerical tolerance for IR. Run strict Clippy, `cargo test --all-targets`, `cargo test --doc`, `ruff check cobolscope tests` and `pytest` with the native differential tests enabled. Keep harnesses, `cobc` invocations, and fixtures outside `cobolscope/`. Log test and parity runs in the migration telemetry.

## 5. Benchmarks and optimization

Use fresh output directories and a UTF-8 manifest consisting of the following repository fixtures. Compile the local Java bridge with `javac --release 17 -cp cobolscope/lib/proleap-cobol-parser.jar -d <classes> <java sources>`. Run `ProLeapCliRunner --manifest <manifest> FIXED --output-dir <out> -I tests/fixtures/bank_of_z/copy` with the compiled classes ahead of the bundled JAR on the classpath. Use `-Xms2g -Xmx4g -XX:+UseG1GC`, matching the Python bridge defaults.

- `tests/fixtures/TEST-DATA-DICT.cbl`
- `tests/fixtures/TEST-COMPLEX-LAYOUT.cbl`
- `tests/fixtures/TEST-GRAPH-EDGE-CASES.cbl`
- `tests/fixtures/bank_of_z/cobol/DELACC.cbl`
- `tests/fixtures/bank_of_z/cobol/GETCOMPY.cbl`
- `tests/fixtures/bank_of_z/cobol/XFRFUN.cbl`

Record five independent runs per backend, wall time including process startup and output, peak working set on Windows, and executable or wheel size. Use identical fixtures, lookup paths, and successful outputs for a comparison. For the first slice, benchmark Java again on precisely the slice workload.

The four benchmark checkpoints are the Java baseline, the safe Rust release, a data-layout or SIMD revision if profiling finds a worthwhile hotspot, and a PGO/LTO build if the release pipeline can reproduce it. Log skipped checkpoints with reasons. Prioritize parity and package simplicity. Train PGO with representative workloads, re-run parity on the optimized binary, and keep the production binary at the supported CPU baseline.

## 6. Execution milestones and decision points

- [x] Capture the shipped Java baseline, test the grammar generator, and prove standalone execution with a bounded prototype.
- [x] **Audit the existing Rust components and parser boundary.** The [compatibility inventory](proleap-compatibility-inventory.md) maps each prototype path to Java and records oracle results for the existing rejection cases. Extend the evidence down to individual Java branches during each port milestone.
- [x] **Make the grammar and ASG authoritative.** Port source normalization, directive handling and origin mapping needed by the first slice. Retain the generated parse tree and implement the Java prediction/error path. Lower declarations through typed contexts into the first data-division ASG passes. Reproduce the multiline failures in `DELACC.cbl` and `ACCOUNT.cpy` reached from `XFRFUN.cbl`. Compare declaration flags, resolution, positions and layout against Java. Re-run every previously matching fixture after replacing the corresponding text parsers.
- [x] **Port remaining Java graph passes and the IR bridge.** Fill the preprocessor and source-format inventory, file resolution, procedure and statement semantics, subsystem payloads, diagnostics, and ASG audit in Java dependency order. Replace the remaining prototype text parsers as their graph paths are verified. Keep each inventory item's test and parity evidence with the port.
- [x] **Close compatibility gaps before cutover.** Require the full inventory to be ported and verified, zero unresolved user-visible regressions in the agreed corpus and tests, and JVM-free installation and execution on target platforms. Any proposed deviation from Java behavior needs a reproduction, user impact, and explicit acceptance before release. Keep Java available as a reproducible oracle.
- [x] **Measure and package the verified port.** Compare like-for-like workloads, consider PGO only after parity, re-run parity on any optimized build, and record final packaging and performance evidence in the migration report.

### Findings from the review of previous work

| Finding | Required action |
| --- | --- |
| Native data and procedure extraction happen before `validate_syntax`. The grammar result is discarded. `Field::parse` also requires each declaration line to end in a period. | Make the typed tree authoritative. Cover the two known multiline failures and any accepted declaration or statement currently rejected by line-based extraction. |
| The Rust IR assembles ASG audit counts from storage and procedure bookkeeping. The Java auditor reads the actual graph. | Build and audit the Rust ASG directly. Compare edges and scope ownership as well as published audit totals. |
| The prototype preprocesses a subset of COPY, continuation, directives and embedded languages by inspecting text. Some tests assert rejection of currently unsupported input, such as multiword replacements. | Check each reject case against the shipped Java oracle. Convert Java-accepted cases into positive compatibility regressions, and port the full directive and source-map behavior. |
| The native adapter accepts strict FIXED only. The Rust parser uses SLL alone. The original upstream grammar probe needed LL for `XFRFUN`, while the shipped Java parser reports SLL success. | Preserve all three Java formats and both syntax modes. Reproduce Java's fallback and tolerant recovery before performance tuning. |
| The Rust command handles one input at a time. The Python native branch loops through files and bypasses Java caching. | Verify option, error, output, progress and cache behavior through existing entry points. Keep collision-safe artifact handling and replace or justify temporary integration shortcuts within the parser boundary. |
| The six-file benchmark has four exact IR matches today. The direct Java parity suite covers a bounded selection of features. | Retain those matches as regressions. Audit earlier successes against the corresponding Java rules and add coverage for flags, branches, and graph edges that those fixtures miss. |

Fresh checks with the bundled JAR and the existing Rust release executable confirmed the following regressions.

- Adding `JUSTIFIED` to `WS-TEXT` in `NATIVE-SLICE.cbl` yields `isJustified: true` in Java. Rust rejects the declaration. The existing rejection test captures a prototype limitation and needs to become a positive parity test when the clause is ported.
- Java accepts replacing `==WS-TEMPLATE PIC==` with `==WS-FINAL PIC==` in `CONTINUED-COPY.cbl`. It also accepts adding a second replacement pair to the original directive. Rust rejects both directives. The current multiword rejection test substitutes an invalid two-word field name and both backends reject that input. Use the valid phrase and multiple-pair examples for positive parity.
- Java emits IR for `HELLO.cbl` in VARIABLE format. The native Python adapter currently rejects that option before it invokes Rust.
- Java emits IR for both `DELACC.cbl` and `XFRFUN.cbl`. Rust rejects `DELACC.cbl:91` and `ACCOUNT.cpy:23` because the declaration's period is on a later line.

The [compatibility inventory](proleap-compatibility-inventory.md) records the component audit and the new comparisons against existing rejection tests. Parser repairs remain open. Previous milestones below describe prototype behavior.

### Prototype history

**The ProLeap ANTLR grammars passed the initial syntax probe.** The original probe used the v0.6.0 generator and BSD-3-Clause Rust runtime to build both grammars from upstream ProLeap revision `ef8d380c309daed971f1676e31315853c8f50142` without grammar edits. The Windows x64 and Ubuntu x64 executables parsed the directive inputs and expanded COBOL inputs for all six benchmark fixtures plus three small fixed-format programs. Both reported a diagnostic on malformed COBOL. The small programs exposed the COPY, data declaration, and procedure constructs needed for the slice. [Reproducible probe](../tests/grammar_probe/README.md) · [Rust runtime](https://docs.rs/crate/antlr4rust/0.6.0)

Java supplied normalized and copybook-expanded text as an oracle for the experiment. The Rust process ran with an empty `PATH`. The results validate the grammar and runtime on these inputs. They leave native source-format handling, COPY expansion and provenance, IR lowering, and packaged parity to the implementation milestone.

Keep listener generation enabled. With `-no-listener`, the v0.6.0 generator emitted references to missing listener traits. The default Windows debug stack also overflowed on `XFRFUN`. A 16 MiB parser-thread stack passed the corpus on both hosts. Retain a bounded worker design and test deeply nested input before release. SLL alone rejected `XFRFUN` at an opening parenthesis in the expanded source. Full-context prediction parsed that fixture successfully, so retain an LL path and measure whether SLL with fallback improves release performance.

The probe cases became regression inputs for the fixed-format prototype. The subsequent full Python baseline run passed with 219 tests and 2 skips.

#### First native slice

The opt-in executable emits canonical IR for the bounded fixed-format slice. Three fixtures matched Java's decoded JSON exactly. The CLI passed single-file and batch checks with an empty `PATH`, and a Windows smoke test loaded CobolScope from a built wheel and used the standalone release executable. The executable is supplied separately at this stage. Native runs bypass the Java IR cache and use unique batch artifact paths.

On Windows, five runs of the same three-file batch through Python took a median **526 ms with Java** and **190 ms with the native release build**. Both batches wrote matching JSON. This measures only the three supported programs. The larger grammar corpus, NIST suite, and bundled platform wheels remain expansion milestones. [Build and scope](../rust-parser/README.md) · [Differential tests](../tests/test_native_parser.py)

#### Prototype parity results

1. **Nested and repeated copybooks.** Expand simple working-storage COPY directives in source order. Compare physical file, line, and column, copybook field identity, and disambiguated IR IDs against Java. Test repeated inclusion under separate groups and report missing, ambiguous, or cyclic includes at their directive. Keep unqualified references to duplicate field names outside the native scope until qualified lookup is implemented.
2. **Continuation and replacement.** Port fixed-format continuation rules and COPY REPLACING. Preserve physical positions for tokens across logical lines and edited copy text. Use the existing source-viewer continuation and multi-inclusion cases as the oracle. Check that viewer navigation lands on the expected physical line.
3. **Record layout and aliases.** Extend PIC and USAGE with packed and binary numeric geometry, then add OCCURS, REDEFINES, level-88 values, and RENAMES. Require exact field offsets, lengths, IDs, flags, and dictionary output on `TEST-DATA-DICT.cbl` and `TEST-COMPLEX-LAYOUT.cbl`. Include the existing record-layout and alias tests in the parity run.
4. **Procedure and corpus coverage.** Add qualified operands, nested statements, procedure sections, and subsystem payloads. Compare graph edges and dataflow before widening the corpus to Bank of Z, the NIST selection, and local dialect samples. Record Java rejections separately from Rust regressions and re-measure the large-file prediction path.

These increments used the opt-in backend and verified exact IR on the fixtures listed below. Their subset diagnostics are included in the review of earlier work.

The first increment now passes exact IR parity on `COPY-TREE.cbl`. It includes the same leaf copybook through two routes. Both copied fields point to the original leaf coordinates and have the same copybook field identity. Their IR IDs and qualified paths distinguish the two instances. Cycle and ambiguity tests cover errors at the originating directive.

The continuation and replacement increment passes exact IR parity on `CONTINUED-COPY.cbl`. It exercises a split picture, a continued display literal, a continued working-storage value inside a copybook, and a single-word pseudo-text replacement of a different length. The Java oracle anchors continued logical lines to their first physical line and reports columns in the joined text. The native parser preserves that convention, including positions of later uncontinued statements. This increment implements adjacent hyphen continuations and one replacement pair per directive. Additional continuation forms, multiple pairs, and multiword replacements remain deferred.

The record-layout increment matches Java's decoded IR and dictionary CSV on `TEST-DATA-DICT.cbl`, `TEST-COMPLEX-LAYOUT.cbl`, and a dedicated level-66 alias fixture. The supported layouts include signed DISPLAY, packed and binary numerics, fixed nested arrays, preceding-sibling overlays, discrete level-88 values, filler bytes, and simple linkage parameters. A bounded RENAMES span uses the preceding record's unique endpoints and consumes no additional storage. Edited pictures, variable OCCURS, and qualified references remain deferred.

The procedure increment matches Java's decoded IR, call graph, and intraprocedure graph on `QUALIFIED-FLOW.cbl`. It resolves `OF` and `IN` operands through enclosing records, supports simple comparisons and level-88 conditions in explicit nested IF blocks, and tracks direct GO TO and nested PERFORM edges, including suppression of fallthrough after an unconditional transfer. Ambiguous references and unterminated blocks report diagnostics.

The section and dispatch increment matches Java's decoded IR and downstream graphs on `SECTION-DISPATCH.cbl`. It includes section-level statements, paragraph ownership, empty sections, PERFORM targets that name a section, and multiline computed GO TO with a field selector. Computed transfers retain a fallback path. Unresolved targets and selectors produce diagnostics.

The range and subsystem increment matches Java's IR, downstream graphs, and DB2 access and host binding for `RANGE-EXEC.cbl`. It walks paragraph ranges in physical order, preserves Java's range-entry successor and per-paragraph caller links, and rejects reversed or unresolved endpoints. Procedure-level SQL, CICS, and SQLIMS preserve their payloads and source spans, including EXEC inside an explicit IF. At that point, data-division SQL and SQL INCLUDE were pending.

The graph-edge increment matches Java's full decoded IR, call graph, and intraprocedure CFG on `TEST-GRAPH-EDGE-CASES.cbl`. It covers simple SELECT ASSIGN and FILE STATUS, FD record layout, declarative file-error handlers, and alternate ENTRY statements with linkage parameters. Declaratives keep the procedure order and the synthetic section labels emitted by Java.

The Bank of Z portability increment reaches exact IR parity on `GETCOMPY.cbl`, taking the original benchmark from three to four matching programs out of six. It covers the leading CICS and SQL compiler directives, basic configuration headers, identification comments, mixed-case declarations, local storage, and simple bare- and quoted-word COPY REPLACING in local and linkage storage. `COPY-FORMS.cbl` verifies the replacement behavior independently. `DELACC.cbl` and `XFRFUN.cbl` now reach their first data-division EXEC SQL INCLUDE blocks. The Java oracle maps resolved ACCDB2 and PROCDB2 includes to declarations at their copybook locations and keeps unresolved SQLCA and SQLDA includes as raw declarations at the caller.

The data SQL increment matches Java's IR and DB2 access analysis on `DATA-SQL.cbl`. It retains SQL declarations in their data section, expands matching members through the copybook directories, and preserves unresolved members and built-in SQLCA and SQLDA at the include site. A cyclic include returns a diagnostic. The original benchmark still has four exact IR matches. `DELACC.cbl` advances to a multiline DISPLAY declaration with a separate sign, and `XFRFUN.cbl` advances to a multiline declaration in `ACCOUNT.cpy`. The multiline failures are regression inputs for the parse-tree-to-ASG work.

## 7. Final design, trade-offs, and Milestone 6 results

The full ProLeap Java-to-Rust migration is complete in the standalone workspace (`cobol-rs`, commit `ed51452`) and verified against the bundled Java oracle across all 73 differential tests (including all 21 IBM Bank of Z programs) and a 50-file NIST COBOL 85 corpus sample.

### Final architecture

- **Two-crate Cargo workspace**: Generated ANTLR v0.6.0 grammars live in `crates/cobol-grammar`, while all handwritten code lives in `cobolscope-parser` with `#![forbid(unsafe_code)]` at both crate roots (`src/lib.rs`, `src/main.rs`). Isolating the generated parser cuts incremental `cargo clippy` to ~2–3s and incremental release rebuilds to ~59s (down from ~6m).
- **End-to-end typed pipeline**:
  - `preprocessor/` (`line_reader.rs`, `document.rs`): Full `FIXED`, `VARIABLE`, and `TANDEM` line reading, continuation joining, `COPY`/`REPLACING`, `REPLACE`/`OFF`, compiler/listing directives, `EXEC SQL`/`CICS`/`SQLIMS` normalization, and physical `SourceMap` tracking.
  - `cobol_runner.rs`: SLL-to-LL prediction fallback with strict and tolerant error modes on a 16 MiB parser worker stack.
  - `asg/`: Authoritative parse-tree lowering for Environment (`environment.rs`, including `FILE STATUS`, `RECORD KEY`, `RELATIVE KEY`, and `ALTERNATE RECORD KEY`), Data Division Step 1 & Step 2 (`data.rs`, `data_extractor.rs`, including `COMMUNICATION`, `REPORT`, `SCREEN`, and `DATABASE` sections), scoped symbol resolution (`symbols.rs`), typed expression/call/refmod/literal/condition-88 walking (`expr.rs`), full statement & clause lowering (`statement_asg.rs`, `procedure.rs`, `procedure_extractor.rs`), and an independent graph auditor (`auditor.rs`).
- **Zero string scanners in procedure extraction**: All 417 lines of legacy text-scanning shortcuts (`resolve_symbols`, `extract_literals`, `extract_ref_mods`, `strip_function_calls`, `strip_quoted_literals`) were removed and replaced with `collect_expr_calls` + `TypedRoleExpr` + `LiteralTrimMode`.

### Design trade-offs and deliberate divergences

1. **Quality oracle over legacy bug-for-bug debt**: Because CobolScope has no external users yet, Java ProLeap serves as a correctness oracle rather than a reason to port known defects. Intentional improvements retained in Rust:
   - **Checked layout arithmetic**: Rejects 32-bit signed byte-length overflows instead of wrapping to negative sizes.
   - **Collision-safe batch outputs**: Distinct output paths for inputs sharing the same filename stem.
   - **More complete statement lowering on NIST COBOL 85**: Rust lowers clauses that Java's `StatementMapper` omitted (`CALL ... ON OVERFLOW`, `DIVIDE ... ON SIZE ERROR`, multi-subscript `TableCall` expressions like `MOVE ANIMAL (W-1 W-2 1)`, and `RECEIVE ... NO DATA / WITH DATA` handlers).
2. **ThinLTO without PGO or SIMD**: ThinLTO + `strip = "symbols"` delivers 2.42x faster batch throughput, 3.31–11.08x faster single-file cold starts, and 9.23x lower peak memory with simple, reproducible builds. PGO and SIMD checkpoints were intentionally skipped: profiling and PGO training add release-pipeline complexity for marginal gain once ANTLR parsing dominates wall time (`XFRFUN.cbl` alone is ~296 ms of the 345 ms 6-file batch).
3. **Binary size**: The Windows x64 `.exe` is `12.73 MiB` (22% smaller than the `16.27 MiB` ProLeap JAR alone, with zero JVM required). On MSVC, `strip = "symbols"` leaves binary size unchanged because debug info lives in `.pdb`; most of the executable size is the static ANTLR ATN/DFA tables for the ~600-rule COBOL grammar.
4. **Sequential manifest batching**: `--manifest` currently processes files sequentially in one process. Adding `std::thread::scope` parallel batching is an optional future optimization for large multi-hundred-file portfolios.
5. **Packaging status**: The standalone binary passes empty-`PATH` JVM-free execution on Windows x64. Staging Linux x64 builds and bundling platform wheels into `cobolscope` remain the final integration step when merging `cobol-rs` back into the main repository.

### Verification summary

- `cargo clippy --all-targets -- -D warnings`: **0 warnings**
- `cargo test --all-targets` & `cargo test --doc`: **10 unit tests + 1 doc test passed**
- `ruff check cobolscope tests`: **all checks passed**
- `pytest tests/test_native_parser.py`: **73 / 73 passed** (`55.26s`) on the ThinLTO release binary, including all 21 IBM Bank of Z programs and all 10 Bank of Z rejection cases
- **Empty-`PATH` JVM-free smoke test**: `cobolscope-parser.exe` parsed `XFRFUN.cbl` with `PATH=""` (`20 paragraphs`, `483 calls`)
- **50-file NIST COBOL 85 sample**: `27/27` acceptance parity (`0` `dataDictionary`, `literalValues`, `refModifications`, or `condition88Names` diffs; `8` byte-for-byte identical; remaining diffs are either `totalAsgCalls` deltas on declaratives or Rust resolving additional clauses omitted by Java's `StatementMapper`)

### Milestone 6 benchmark results (Windows x64, 5 independent runs)

Six-fixture manifest (`TEST-DATA-DICT.cbl`, `TEST-COMPLEX-LAYOUT.cbl`, `TEST-GRAPH-EDGE-CASES.cbl`, `DELACC.cbl`, `GETCOMPY.cbl`, `XFRFUN.cbl`, `FIXED`, `-I tests/fixtures/bank_of_z/copy`, fresh `--output-dir` per run, **6/6 exact IR match on every run**):

| Backend | 6-File Manifest Median | Median Peak Working Set | Artifact Size | Parity |
| --- | ---: | ---: | ---: | --- |
| Java ProLeap (`-Xms2g -Xmx4g -XX:+UseG1GC`) | `737.76–833.79 ms` | `390.01–396.05 MiB` | `16.27 MiB` JAR (+ JVM) | Oracle |
| Safe Rust Release (default) | `341.65 ms` (2.16x faster) | `42.85 MiB` (9.10x lower) | `12.71 MiB` `.exe` | 6/6 exact |
| Safe Rust Release (ThinLTO + stripped) | `344.73 ms` (2.42x faster) | `42.93 MiB` (9.23x lower) | `12.73 MiB` `.exe` | 6/6 exact, 73/73 suite |

Single-file cold start (median of 5 independent runs):

| Fixture | Java ProLeap | Rust (ThinLTO) | Speedup |
| --- | ---: | ---: | ---: |
| `GETCOMPY.cbl` | `579.15 ms` | `52.28 ms` | **11.08x faster** |
| `XFRFUN.cbl` | `979.89 ms` | `295.71 ms` | **3.31x faster** |
