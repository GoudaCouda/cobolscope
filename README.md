# CobolScope

[![Live Demo](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages-brightgreen?logo=github&style=for-the-badge)](https://goudacouda.github.io/cobolscope/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Rust Parser](https://img.shields.io/badge/parser-cobol--rs%20(native)-orange.svg)](https://github.com/GoudaCouda/cobol-rs)
[![GnuCOBOL Parity](https://img.shields.io/badge/GnuCOBOL-verified-brightgreen.svg)](https://gnucobol.sourceforge.io/)
[![NIST Conformance](https://img.shields.io/badge/NIST%20COBOL--85-audited-success.svg)](https://www.itl.nist.gov/)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

**CobolScope** is a static COBOL analysis and documentation tool that turns COBOL programs, copybooks, and JCL streams into interactive TypeScript call graphs, Level 3 control-flow charts, exact byte-offset memory dictionaries, and zero-backend HTML documentation portals.

Powered by the native Rust [`cobol-rs`](https://github.com/GoudaCouda/cobol-rs) parser (`x86_64`/`arm64` CLI + `wasm32` browser target), a Python semantic engine, and a Vite + TypeScript + CodeMirror 6 frontend, CobolScope runs **100% locally** with zero database, JVM, or backend server required.

> **Live Interactive Demo (Client-Side WASM)**: [https://goudacouda.github.io/cobolscope/](https://goudacouda.github.io/cobolscope/) — explore the 20-program IBM Bank of Z sample or click **Try Your Own Code** to parse your own `.cbl` / `.cpy` files privately in your browser.

---

[![CobolScope Documentation Portal](docs/gifs/portal_overview_walkthrough.gif)](https://goudacouda.github.io/cobolscope/)

---

## Features


- **Procedure Call Graphs**: Interactive hierarchy of routines, control flow, and branch targets.
- **Memory Layout Dictionaries**: Exact byte offsets, field sizes, and `REDEFINES` overlays without doing the math by hand.
- **JCL Job Pipelines & Dataset Lineage**: Parse batch JCL streams (`.jcl`, `.job`, `.cntl`), visual job step graphs, and cross-reference dataset producer/consumer chains.
- **Portfolio Cross-Referencing**: Correlate JCL `EXEC PGM` steps to COBOL `PROGRAM-ID` routines, and `DD` statements to `SELECT ... ASSIGN` clauses.
- **Split Code View (`Alt+C`)**: Jump straight from graph nodes or data dictionary rows to the source line, with syntax highlighting, folding, `Ctrl+Click` navigation, and identifier highlighting.
- **Dead Code Detection**: Pushdown reachability analyzer that flags uncalled paragraphs and stranded logic.
- **TypeScript + Vite Documentation Portal**: Unified single-shell `index.html` portal (with CodeMirror 6 source viewer, `Alt+C` split code, draggable routine inspector, and Sample SDSF Record Decoder) — zero runtime server required.
- **Browser WASM Live Preview (`--enable-wasm` / `--demo`)**: Optional `cobol-rs.wasm` Web Worker pool lets developers drop `.cbl`/`.cpy` files or paste COBOL in the browser and export a standalone `.zip` portal.

---

## Installation

Each CobolScope wheel bundles the native `cobol-rs` binary inside `cobolscope/bin/`, so there are no separate parser binaries or `PATH` entries to manage.

### Option 0: Standalone Native CLI (Zero Python Runtime)

Download the pre-built native archive for Linux (`x86_64-unknown-linux-musl`), Windows (`x86_64-pc-windows-msvc`), or macOS (`aarch64-apple-darwin`, `x86_64-apple-darwin`) from [GitHub Releases](https://github.com/GoudaCouda/cobolscope/releases), or install from source with Cargo:

```bash
cargo install --path . --locked
# Or package & verify a standalone release archive with SHA-256 + provenance receipt:
python scripts/package_native.py --strict --output-dir dist --verify-run
```

### Option 1: Install Python Package from PyPI (No Rust Required)

```bash
# With uv (isolated CLI install)
uv tool install cobolscope

# Or with pip
pip install cobolscope
```

Pre-built wheels for Linux, Windows, and macOS are also attached to [GitHub Releases](https://github.com/GoudaCouda/cobolscope/releases).

### Option 2: Install Directly from Git (Requires Rust `cargo`)

Requires **Python 3.10+** and the **Rust toolchain** (`cargo` on `PATH`). The package build automatically compiles and bundles `cobol-rs` inside the installed environment:

```bash
# With uv
uv tool install git+https://github.com/GoudaCouda/cobolscope.git

# Or with pip
pip install git+https://github.com/GoudaCouda/cobolscope.git
```

### Option 3: Local Development Setup

```bash
# Clone the repository
git clone https://github.com/GoudaCouda/cobolscope.git
cd cobolscope

# Build and stage the parser revision in scripts/cobol-rs.rev
python scripts/build_native.py

# Install in editable mode
pip install -e .
```


### Parser qualification

Use a clean checkout and a Rust toolchain on `PATH`, then run:

```bash
rustup target add wasm32-unknown-unknown
npm --prefix frontend ci
npm --prefix frontend run build
python scripts/build_native.py --strict
python scripts/build_wasm.py --strict --archive dist/cobol-rs-wasm.tar.gz
python -m pip install -e . pytest pytest-xdist build playwright
python -m playwright install chromium
python scripts/qualify_parser.py
python scripts/build_wasm.py --verify-archive dist/cobol-rs-wasm.tar.gz
```

On Linux, install Chromium's system dependencies with `python -m playwright install-deps chromium`. A successful run writes `build/provenance/qualified.json` and a JUnit report alongside the strict parser receipts. The gate checks the staged executable, JS loader and WASM module, the tracked portal assets, and the exact required case roster. Build a strict wheel with `COBOLSCOPE_STRICT_BUILD=1` in the environment, then run `python scripts/verify_package.py <wheel> --receipt build/provenance/native.json`. The macOS release also checks the executable's deployment minimum against its wheel tag.

Both builders select `cargo` and `rustc` from `PATH`, use that compiler for the build and receipt, and clear Cargo's inherited compiler wrapper overrides. In development, pass `--source PATH` to either builder to test an explicit checkout. Use `COBOLSCOPE_NATIVE_PARSER` only for development runtime overrides. For offline source resolution, put a bare mirror with the pinned commit at `build/parser/offline.git`. Cargo still needs the locked dependencies available.

Strict builds and qualification reject inherited Cargo profiles, Rust code-generation flags, target settings such as linker overrides, and Cargo configuration files in the applicable directory hierarchy or Cargo home. Strict builders discard `CARGO_INCREMENTAL=0` from the CI cache action so the pinned release profile controls incremental compilation. Use a Cargo home and workspace with no Cargo configuration files for strict builds. The private parser checkout may use regular Cargo configuration files whose bytes match the pinned Git tree, including its WASM stack size setting. Cargo registry and Git caches remain available. SDK and system linker inputs, including the release job's explicit macOS deployment target, still come from the host. Receipts record tool versions and output hashes. Reproducing identical bytes across hosts also requires matching the host build environment.

The WASM builder checks the CLI version against the parser's `Cargo.lock` on each build. Fallback installations persist under `build/wasm-bindgen/`, with separate strict and development caches. Rebuild both targets when verification reports an obsolete or non-strict receipt.

To upgrade the parser, commit a full lowercase SHA in `scripts/cobol-rs.rev`. In a clean checkout, rebuild both strict targets, rerun qualification, and verify the packages against the new receipts. Record the result and evidence in the migration ledger. A failed run leaves no `qualified.json`. Inspect `parser.xml` and the build receipts, resolve changed bytes, skipped cases or semantic differences, and repeat both builds and qualification. If the candidate revision cannot pass, select another full SHA and repeat the process. Keep performance baselines pending until qualification succeeds.

---

## Usage

### Native Rust preview

Build from the repository root with Cargo. The CLI uses the pinned cobol-rs parser and the bundled TypeScript viewer. Generate a team portal from the example programs with the following commands.

```sh
cargo build --release --locked
target/release/cobolscope tests/fixtures/bank_of_z/cobol --portal -I tests/fixtures/bank_of_z/copy -o bank-portal
```

Open `bank-portal/index.html` locally. Keep the folder together when sharing it. **The portal and standalone HTML dictionary include the COBOL source and mapped copybooks.** Share them only with people authorized to read those files. It works offline without Python, WASM or a web server.

Use a new output directory for each run. The CLI scans subdirectories for `.cbl`, `.cob` and `.cobol` files. Repeat `-I` to specify additional copybook directories. Select a copied field to open its original member in a source tab. Ctrl-click or Cmd-click a COPY or SQL INCLUDE name in source to open an embedded member. For COPY REPLACING, the field name in the dictionary may differ from the original text. A member needs a source-map entry and a unique filename in the include directories.

For repeated builds, pass the same private `--cache-dir` and a new output path each time. To force a fresh build, omit the cache directory or add `--no-cache`. Both options work with graph, workbook and ZIP output.

```sh
target/release/cobolscope tests/fixtures/bank_of_z/cobol --portal --graph -I tests/fixtures/bank_of_z/copy --cache-dir build/bank-cache -o bank-v1
target/release/cobolscope tests/fixtures/bank_of_z/cobol --portal --graph -I tests/fixtures/bank_of_z/copy --cache-dir build/bank-cache -o bank-v2
```

Each run checks the current expanded COBOL and original source text, then regenerates the roster and links. The CLI reports how many units were reused, rebuilt or failed. Keep inputs stable during generation. A cold cache adds preprocessing and disk writes. Use it for repeated builds of larger programs. For small programs or changes to widely shared members, a clean build can be faster.

**Keep the cache private and outside the published portal.** It contains source and executable viewer scripts. Only use a directory you control. Entries for deleted or renamed programs can remain on disk. The cache is disposable when no build is running.

A parse failure appears in the program list and causes a nonzero exit. Duplicate program IDs stop generation before publication of the index.

Add `--graph` to include procedure graphs and connections between programs with literal CALL targets. The graph shows possible transfers, including fallthrough. A PERFORM range records both endpoints. Select a routine to inspect modeled reachability and possible PERFORM returns. The inspector also shows an inferred routine role and counts of parsed operations.

Select a field under **Reads**, **Possible writes**, or **SQL hosts** to open its dictionary row. Ctrl-click or Cmd-click a routine reference to return to its graph. A question mark flags a repeated field name. Check the qualifier against the source because the parser can choose the first declaration for an ambiguous reference.

Role labels are hints based on names and statements. Counts include unreachable code and do not measure runtime activity. The graph retains syntactic transfers, including paths that may never execute. A partial analysis warns about uncertain transfers. An unreachable label applies only to the modeled control flow and should be reviewed against the source before removing code.

In the inspector, select **Logic Flowchart** to view a routine's local branches or a table of straight-line statements. Each chart shows possible paths. An "if returns" edge assumes the performed range can return. Compare it with the program-level return sites in the inspector. Use the Python CLI below for grouped basic blocks, complexity metrics, JCL and other features.

```sh
target/release/cobolscope tests/fixtures/bank_of_z/cobol --portal --graph -I tests/fixtures/bank_of_z/copy -o bank-graphs
target/release/cobolscope tests/fixtures/TEST-GRAPH-EDGE-CASES.cbl --graph -o graph.json
```

#### Export and share

Use `--portal --zip` with a new file path to write one offline archive. Extract the entire archive before opening `index.html`. The ZIP includes source and mapped copybooks. It does not require a server, Python or WASM. Check the exit status before sharing. A parse failure leaves a usable partial portal with failed programs listed. An interrupted write or duplicate program ID can leave incomplete output.

Add `-j, --jobs <N>` with `--portal` to enable opt-in bounded parallel generation (default: `1`, sequential). Parallel runs bound in-flight memory to `2 * workers` units and commit outputs, ZIP entries, diagnostics and duplicate-ID checks in the same sorted order as `--jobs 1`. Add `-v, --verbose` for ordered per-program progress and elapsed timing on stderr. With `--cache-dir`, use `--clear-cache` to remove existing `.unit` entries before building or `--prune-cache` to remove orphaned `.unit` entries after a clean build without touching other files.

```sh
target/release/cobolscope tests/fixtures/bank_of_z/cobol --portal --graph --zip -I tests/fixtures/bank_of_z/copy -o cobolscope-portal.zip
target/release/cobolscope tests/fixtures/TEST-DATA-DICT.cbl --dict --dict-format csv -o fields.csv
target/release/cobolscope tests/fixtures/TEST-DATA-DICT.cbl --dict --dict-format markdown -o fields.md
target/release/cobolscope tests/fixtures/TEST-RECORD-IO.cbl --dict --dict-format record-csv -o records.csv
target/release/cobolscope tests/fixtures/TEST-RECORD-IO.cbl --dict --dict-format copybook -o records.cpy
target/release/cobolscope tests/fixtures/TEST-RECORD-IO.cbl --dict --dict-format xlsx -o records.xlsx
target/release/cobolscope tests/fixtures/TEST-RECORD-IO.cbl --dict --dict-format html --include-xlsx -o records.html
target/release/cobolscope tests/fixtures/TEST-GRAPH-EDGE-CASES.cbl --graph --graph-format dot -o routines.dot
```

For one program, `--dict` defaults to JSON. Choose `html` for a standalone interactive dictionary, `markdown` or `md` for a report, or `csv` for the full field table. The viewer's CSV download includes all rows matching the current filters. Import CSV as text to preserve identifiers, leading zeros and literal values that spreadsheets may interpret as formulas.

Native JSON rows carry `parent_id`, `occurs` and `value`. A root has a null parent. The viewer computes tree guides and level-05 breaks. For declarations expanded from COPY or SQL INCLUDE, `copy_line` identifies the initiating directive in the main program, even through a wrapper. `source_file` and `start_line` identify the declaration in the member. Direct declarations have a null `copy_line`.

Check CLI warnings when reviewing SQL references and file layouts. Unknown or ambiguous SQL hosts are reported and excluded from field links. Unresolved file and buffer operands can leave the file direction or record association unknown.

Use `record-csv` (alias `record_csv`) for 1-based file layouts and associated buffers. Pass one or more `-J, --jcl <PATH>` files or directories with `--dict` (or place `.jcl`/`.job` files in a `--portal` root) to populate the `DSN` column in `record-csv` and Excel `Overview` sheets from matching JCL `EXEC PGM=` + `DD` statements; without JCL bindings, `DSN` stays empty. `copybook` reconstructs fixed-format declarations for those layouts and always retains filler storage. Both formats produce an empty file when the program has no file records. Review generated declarations before reuse, especially literal spelling, alignment and dependencies outside the selected layouts. A token too long for a fixed-format line stops the export and may leave a partial file.

Excel workbooks include an overview, full dictionary, and per-record layout sheets (with `REDEFINES` overlays inline in COBOL declaration order, shaded and filterable via the `REDEFINES` column, plus I/O comparison sheets when applicable). A comparison describes byte layout. Check the source before inferring data flow. The exporter marks inferred pairs and skips ties.

Add `--include-xlsx` to `--portal` (including `--zip`) or `--dict --dict-format html` to enable offline Excel downloads. Each program embeds its complete generated workbook, so leave this option off for smaller portals. Browser filters apply to CSV. Excel reflects the original generation options, including `--hide-fillers`.

Single-program `--graph` defaults to JSON (and supports `.jcl`/`.job` inputs for parsed `JclJob` model JSON). The DOT export for COBOL programs preserves structural transfer sites, including repeated edges and unresolved targets. To render SVG with an existing Graphviz installation, run `dot -Tsvg routines.dot -o routines.svg`.

Pass `-r, --rules <FILE>` with `--graph` or `--portal --graph` to load a declarative YAML rules file (`runtime_modules`, `paragraph_names.strict`/patterns, `statement_rules.syntax_primitives`, and per-program `programs.<ID>` overrides). Without `--rules`, native graph analysis keeps its conservative built-in termination rules. Changing `--rules` invalidates affected portal cache entries automatically.

### 1. Repository-Level Batch Processing (Recommended)

Run CobolScope with `--graph` and `--dict` on a folder of COBOL programs, copybooks, and JCL streams to generate a standalone interactive **HTML documentation portal** (with interactive Job -> Step -> Dataset JCL pipelines, `jcl_invocations` links on invoked programs, and shared `copybook_usage` entries in `manifest.json`):

```bash
# Full build with interactive call graphs, data dictionaries, and web portal
cobolscope path/to/cobol_folder/ -I path/to/copybooks/ --graph --dict -o docs_portal/
```

Open `docs_portal/index.html` directly in any browser — no web server is required.

#### What This Generates:
1. **`docs_portal/index.html`**: A standalone documentation portal you can open in any browser (`open docs_portal/index.html` or double-click).
2. **Interactive Call Graphs** for each program with functional clustering, zoom/pan controls, and split code inspection.
3. **Binary Data Dictionaries** with live search, column sorting, type filtering, Where-Used cross-references, and tabbed copybook inspection.
4. **JCL Pipeline Graphs** showing job steps, input/output datasets (`DISP=SHR`, `DISP=MOD`, `DISP=NEW`), and COBOL execution links.
5. **Portfolio Cross-References** mapping dataset flows across jobs and programs.
6. **Syntax-Highlighted Source Code** with `Ctrl+Click` navigation (`COPY`, `CALL`, `PERFORM`) and identifier highlighting.
7. **`docs_portal/manifest.json`**: Machine-readable metadata and program inventory.

> 💡 **See the output**: Test the fully generated portal deployed on GitHub Pages based on IBM-Bank-Of-Z Open Source Code: **[https://goudacouda.github.io/cobolscope/](https://goudacouda.github.io/cobolscope/)**.

---

### 2. Single-Program Analysis

Run analysis on individual programs and output specific artifacts:

#### Call Graphs
```bash
# Standalone interactive HTML Call Graph
cobolscope program.cbl -I copy/ --graph -o call_graph.html

# Scalable Vector Graphics (SVG) or Graphviz DOT format
cobolscope program.cbl --graph --graph-format svg -o call_graph.svg
```

#### Data Dictionaries
```bash
# Standalone interactive HTML Data Dictionary. Format: html, md, csv, or json
cobolscope program.cbl -I copy/ --dict --dict-format html -o dictionary.html
```

#### JCL Job Pipelines
```bash
# Standalone interactive HTML JCL Pipeline Graph
cobolscope job.jcl --graph -o jcl_pipeline.html
```

####  Reachability & Dead Code Detection
```bash
# Find dead paragraphs and uncalled execution paths
cobolscope program.cbl --reachability

# Save verified state transitions to JSON
cobolscope program.cbl --reachability --save-transitions transitions.json
```

####  AST IR Export
```bash
# Stream complete semantic AST JSON to file
cobolscope program.cbl -I copy/ -o program_ast.json
```

---

### 3. Declarative Rules Engine (`cobolscope-rules.yaml`)

Mainframe environments often use proprietary macros or runtime modules (`CEE3ABD`, `ILBOABN0`, `ABEND`) to handle fatal errors. A declarative YAML rules file can be created to model these semantics to ensure nodes are categorized correctly:

```bash
# Automatically scan a codebase and generate a starter rules file
cobolscope --init-rules ./src/cobol -o cobolscope-rules.yaml

# Apply the rules file to any analysis or portal build
cobolscope ./src/cobol --graph --dict -r cobolscope-rules.yaml -o ./dist/portal/
```

---

## Feature Showcase

### 1. Multi-Program Documentation Portal
Browse all programs in a directory from a sidebar with routine counters, status badges, search filtering, and linkable URLs (e.g. `#program=INQCUST&tab=call_graph`).

[![CobolScope Portal Overview](docs/images/portal_overview.png)](https://goudacouda.github.io/cobolscope/)

---

### 2. Level-2 Procedure Call Graphs with Wide Split-Screen Code (`Alt+C`)
Understand routine hierarchies. Graph nodes display complexity, statement counts, and directed control transfers. Press **`Alt+C`** or click **View Routine Code** to open the wide-aspect source code viewer centered on the selected procedure.

![Call Graph Split Code](docs/gifs/call_graph_split_code.gif)

---

### 3. Level-3 Intra-Procedural CFG Flowcharts
Drill down into complex routines with branching logic (`IF`, `EVALUATE`, `PERFORM UNTIL`). By default it generates fine-grained statement-level flowcharts modeling decision diamonds, execution paths, loop iterations, and terminal exits.

![Level 3 CFG Flowchart](docs/gifs/level3_cfg_flowchart.gif)

---

### 4. Binary Data Dictionaries with Sliding Code Drawer
Inspect field structures across `WORKING-STORAGE`, `LINKAGE`, and `FILE SECTION` with byte offsets, `REDEFINES` overlays, and Where-Used cross references. Click any variable row to open the code viewer focused on its definition and usage.

![Data Dictionary Split View](docs/gifs/data_dictionary_walkthrough.gif)

---

## Architecture Overview

CobolScope pairs a native Rust COBOL parser (`cobol-rs`) with a Python modeling and rendering pipeline:

```mermaid
flowchart LR
    A["COBOL Sources<br/>& Copybooks"] --> B["Native Rust Parser<br/>(cobol-rs AST & Symbol Table)"]
    J["JCL Job Streams<br/>(.jcl, .job, .cntl)"] --> K["Python JCL Parser<br/>(cobolscope/parser/jcl_parser.py)"]
    B --> C["Canonical IR<br/>(JSON)"]
    K --> L["JCL Job Model<br/>(Steps & Allocations)"]
    C --> D["Python Semantic Core<br/>(Pydantic Models)"]
    L --> P["Portfolio Linker<br/>(EXEC PGM & DD Mapping)"]
    D --> P
    D --> E["Data Dictionary Module<br/>(Byte Offsets & Overlays)"]
    D --> F["Call Graph & CFG Module<br/>(Clustering & Topologies)"]
    D --> G["Pushdown Reachability<br/>(Dead Code Detection)"]
    L --> M["JCL Pipeline Graph<br/>(Dataset Producer/Consumer)"]
    E --> H["Interactive Documentation Portal<br/>(index.html & Standalone HTMLs)"]
    F --> H
    G --> H
    M --> H
    P --> H
```

### Key Architectural Modules

- **Native Parser Runner (`cobolscope/parser/runner.py`)**: Invokes the bundled `cobol-rs` native executable to preprocess copybooks, evaluate `REDEFINES` byte calculations, and emit canonical IR JSON.
- **JCL Parser Module (`cobolscope/parser/jcl_parser.py`)**: Deterministic Python JCL parser handling multi-line cards, 3-tuple `DISP` dispositions, `&&TEMP`/`PASS` handoffs, and `IKJEFT01` `SYSTSIN` DB2 resolution.
- **Strongly-Typed Semantic IR (`cobolscope/models/`)**: Formats the raw AST into rich Pydantic models with dedicated representations for structured verbs (`MOVE`, `PERFORM`, `IF`, `EVALUATE`, `CALL`, `EXEC SQL`, `EXEC CICS`) and JCL models (`JclJobModel`, `JclStepNode`, `JclDdStatementNode`).
- **Memory Layout Module (`cobolscope/dictionary.py`)**: Calculates exact starting byte offsets, group bounds, and memory overlays.
- **Graph & CFG Module (`cobolscope/graph/`)**: Builds Level-2 procedure call graphs with functional clustering, Level-3 intra-procedural flowcharts, and JCL batch execution pipelines (`cobolscope/graph/jcl_graph.py`) using Cytoscape.js.
- **Portfolio Linker Module (`cobolscope/portfolio/linker.py`)**: Correlates JCL job steps and dataset allocations with COBOL program execution and file definitions.
- **Portal & HTML Generator Module (`cobolscope/portal.py`)**: Assembles static HTML, CSS, and compiled TypeScript portal assets into self-contained documentation portals with zero external runtime dependencies.

---

## Python Programmatic Interface

You can also use CobolScope programmatically as a Python library:

```python
from cobolscope.parser import parse
from cobolscope.models import ProgramModel
from cobolscope.dictionary import generate_data_dictionary
from cobolscope.graph import generate_call_graph
from cobolscope.reachability import PushdownReachabilityAnalyzer

# 1. Parse COBOL source with copybook resolution
raw_ir = parse("program.cbl", copybook_dirs=["./copybooks"], format="FIXED")
model = ProgramModel.from_dict(raw_ir)

print(f"Program: {model.program_id} ({len(model.paragraphs)} routines)")

# 2. Generate Markdown / CSV / Excel Data Dictionary
md_dict = generate_data_dictionary(model, format="markdown")

# 3. Generate Call Graph (DOT / SVG / Cytoscape JSON)
dot_graph = generate_call_graph(model, format="dot")

# 4. Run Dead Code / Reachability Analysis
analyzer = PushdownReachabilityAnalyzer(model)
reach_result = analyzer.analyze()
print(f"Reachable: {len(reach_result.reachable_paragraphs)}")
print(f"Dead Code: {reach_result.unreachable_paragraphs}")
```

---

## Keyboard Shortcuts

| Shortcut | Context | Action |
| :--- | :--- | :--- |
| **`Alt + C`** | Call Graph | Toggle split-screen source code viewer |
| **`Esc`** | Any Viewer | Close code drawer, routine inspector, or active modal |
| **Click Row** | Data Dictionary | Slide open split code drawer focused on variable definition |
| **Click Breadcrumb** | Data Dictionary | Jump directly to routine procedure code |
| **`Ctrl + Click` Breadcrumb** | Data Dictionary | Jump straight to routine in Call Graph |
| **Click Any Identifier** | Code Viewers | Highlight all occurrences of that variable across code |

---

## How CobolScope Compares

| Capability | CobolScope | Manual Mainframe Reading | Generic Text / Regex Docs |
| :--- | :--- | :--- | :--- |
| **Parser Engine** | Native Rust (`cobol-rs` ANTLR4 + preprocessor) | Manual ISPF / editor search | Fragile regex / line scans |
| **Memory Layout & `REDEFINES`** | Exact byte offsets, lengths, `COMP-3`/binary math | Hand-calculated copybook math | Usually omitted |
| **Call Graph & Level 3 CFG** | Interactive Cytoscape hierarchy + routine flowcharts | Mental tracing across `PERFORM`s | Flat call lists |
| **Deployment Model** | Static HTML/JS + optional client-side `wasm32` | N/A | Often requires DB/server |

---

## Frequently Asked Questions (FAQ)

### Do I need Rust or a compiler installed to use CobolScope?
No. `pip install cobolscope` or `uv tool install cobolscope` installs pre-built wheels with the native `cobol-rs` parser bundled inside.

### Which COBOL source formats are supported?
CobolScope supports `FIXED` (columns 7–72), `VARIABLE` / free format, and `TANDEM` source formats (`--format`), with copybook resolution (`-I`) and tolerant syntax recovery (`--ignore-syntax-errors`).

### Does the "Try Your Own Code" browser demo upload my COBOL files?
No. When `--demo` or `--enable-wasm` is enabled, parsing runs 100% locally inside your browser via a `cobol-rs.wasm` Web Worker — no source code leaves your machine.

---

## License

This project is licensed under the **Apache License, Version 2.0** - see the [LICENSE](LICENSE) file for details.
