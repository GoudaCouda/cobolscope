# CobolScope

[![Live Demo](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages-brightgreen?logo=github&style=for-the-badge)](https://goudacouda.github.io/cobolscope/)
[![Rust CLI](https://img.shields.io/badge/CLI-Rust%20(native)-orange.svg)](https://github.com/GoudaCouda/cobolscope)
[![Rust Parser](https://img.shields.io/badge/parser-cobol--rs-orange.svg)](https://github.com/GoudaCouda/cobol-rs)
[![GnuCOBOL Parity](https://img.shields.io/badge/GnuCOBOL-verified-brightgreen.svg)](https://gnucobol.sourceforge.io/)
[![NIST Conformance](https://img.shields.io/badge/NIST%20COBOL--85-audited-success.svg)](https://www.itl.nist.gov/)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

**CobolScope** is a static COBOL analysis and documentation tool that turns COBOL programs, copybooks, and JCL streams into interactive call graphs, Level 3 control-flow charts, exact byte-offset memory dictionaries, and zero-backend HTML documentation portals.

Powered by a standalone **native Rust CLI** (`rust/` + [`cobol-rs`](https://github.com/GoudaCouda/cobol-rs)) and a **Vite + TypeScript + CodeMirror 6** frontend, CobolScope runs **100% locally** with zero database, JVM, Python runtime, or backend server required.

> **Live Interactive Demo (Client-Side WASM)**: [https://goudacouda.github.io/cobolscope/](https://goudacouda.github.io/cobolscope/) — explore the 20-program IBM Bank of Z sample or click **Try Your Own Code** to parse your own `.cbl` / `.cpy` files privately in your browser.

---

[![CobolScope Documentation Portal](docs/gifs/portal_overview_walkthrough.gif)](https://goudacouda.github.io/cobolscope/)

---

## Features

- **Procedure Call Graphs**: Interactive hierarchy of routines, control flow, literal `CALL` bindings, and reachability analysis.
- **Level 3 Flowcharts**: Per-routine logic flowcharts and linear statement traces directly from the routine inspector.
- **Memory Layout Dictionaries**: Exact byte offsets, field sizes, `REDEFINES` overlays, `record-csv`, copybook exports (`.cpy`), and styled Excel workbooks (`.xlsx`).
- **JCL Job Pipelines & DSN Bindings**: Parse batch JCL streams (`.jcl`, `.job`, `.cntl`), render step/dataset views, and link `DSN` bindings into dictionary exports.
- **Split Code View (`Alt+C`)**: Jump straight from graph nodes or dictionary rows to source lines with syntax highlighting, folding, `Ctrl+Click` navigation, and identifier highlighting.
- **Fast Offline Portals**: Incremental caching (`--cache-dir`), bounded parallel builds (`-j`), and single-file `.zip` exports (`--portal --zip`).
- **Browser WASM Live Preview (`--enable-wasm` / `--demo`)**: Optional `cobol-rs.wasm` Web Worker lets developers drop `.cbl`/`.cpy` files or paste COBOL right in the browser.

---

## Installation

### Option 1: Pre-Built Native Binary (Recommended)

Download the standalone archive for Linux, Windows, or macOS from [GitHub Releases](https://github.com/GoudaCouda/cobolscope/releases) — no Python, Rust, or JVM required.

### Option 2: Build from Source with Cargo

```bash
cargo install --git https://github.com/GoudaCouda/cobolscope --locked
# Or from a local clone:
cargo build --release --locked
```

---

## Usage

### 1. Generate a Documentation Portal (Recommended)

```bash
cobolscope path/to/cobol_folder/ --portal --graph -I path/to/copybooks/ -o docs_portal/
```

Open `docs_portal/index.html` directly in any browser — no web server required.

**What this generates:**
1. **`index.html`**: Self-contained portal with searchable sidebar, call graphs, data dictionaries, JCL views, and source viewer.
2. **Interactive Call Graphs** with subsystem coloring, zoom/pan controls, Level 3 flowcharts, and split code inspection.
3. **Binary Data Dictionaries** with live search, filtering, Where-Used links, Sample SDSF Record Decoder, and CSV/Excel/copybook exports.
4. **Portfolio Cross-References** linking JCL steps, `DSN` bindings, copybook usage, and literal `CALL` targets.
5. **`manifest.json`**: Machine-readable program inventory and metadata.

Add `--zip` to bundle the entire portal into a single offline `.zip` archive, `--cache-dir <DIR>` for incremental rebuilds, or `-j <N>` for parallel generation.

> **Tip**: For the full CLI reference (rules files, JCL bindings, caching, Excel exports), see [USER_GUIDE.md](USER_GUIDE.md).

### 2. Single-Program Exports

```bash
# Data dictionaries (json, html, csv, markdown, record-csv, copybook, xlsx)
cobolscope program.cbl -I copy/ --dict --dict-format xlsx -o dictionary.xlsx
cobolscope program.cbl -I copy/ --dict --dict-format markdown -o dictionary.md

# Call graphs (json, dot)
cobolscope program.cbl -I copy/ --graph --graph-format dot -o routines.dot
dot -Tsvg routines.dot -o routines.svg

# JCL job model JSON
cobolscope job.jcl --graph -o job.json

# Custom YAML rules
cobolscope path/to/cobol_folder/ --portal --graph -r cobolscope-rules.yaml -o docs_portal/
```

---

## Feature Showcase

### 1. Multi-Program Documentation Portal
Browse all programs in a directory from a sidebar with routine counters, status badges, search filtering, and linkable URLs (e.g. `#program=INQCUST&tab=call_graph`).

[![CobolScope Portal Overview](docs/images/portal_overview.png)](https://goudacouda.github.io/cobolscope/)

---

### 2. Level-2 Procedure Call Graphs with Wide Split-Screen Code (`Alt+C`)
Understand routine hierarchies. Graph nodes display complexity, statement counts, and directed control transfers. Press **`Alt+C`** or click **Source Code** to open the wide-aspect source code viewer centered on the selected procedure.

![Call Graph Split Code](docs/gifs/call_graph_split_code.gif)

---

### 3. Level-3 Intra-Procedural CFG Flowcharts
Drill down into complex routines with branching logic (`IF`, `EVALUATE`, `PERFORM UNTIL`), modeling decision diamonds, execution paths, loop iterations, and terminal exits.

![Level 3 CFG Flowchart](docs/gifs/level3_cfg_flowchart.gif)

---

### 4. Binary Data Dictionaries with Sliding Code Drawer
Inspect field structures across `WORKING-STORAGE`, `LINKAGE`, and `FILE SECTION` with byte offsets, `REDEFINES` overlays, and Where-Used cross references. Click any variable row to open the code viewer focused on its definition and usage.

![Data Dictionary Split View](docs/gifs/data_dictionary_walkthrough.gif)

---

## Architecture Overview

CobolScope pairs a native Rust CLI (`rust/` + `cobol-rs`) with a compiled TypeScript + Vite viewer (`frontend/`):

```mermaid
flowchart LR
    A["COBOL Sources<br/>& Copybooks"] --> B["cobol-rs Parser<br/>(Native Rust / WASM)"]
    J["JCL Job Streams<br/>(.jcl, .job, .cntl)"] --> K["Rust JCL Parser<br/>(rust/jcl.rs)"]
    B --> C["Typed ASG & IR"]
    K --> P["Portfolio & DSN<br/>Bindings"]
    C --> P
    C --> D["Data Dictionary & Exports<br/>(rust/dictionary/)"]
    C --> F["Call Graph & Local CFG<br/>(rust/graph/)"]
    P --> H["Static Portal Builder<br/>(rust/portal/)"]
    D --> H
    F --> H
    H --> U["TypeScript + Vite Portal<br/>(frontend/ -> index.html)"]
```

- **`cobol-rs`**: Preprocesses copybooks, parses `FIXED` / `VARIABLE` / `TANDEM` COBOL, computes `REDEFINES` byte geometry, and emits typed ASG/IR (plus `wasm32` for the browser demo).
- **`rust/main.rs` & `rust/rules.rs`**: Native CLI, incremental `--cache-dir`, bounded `-j` parallelism, and YAML `--rules`.
- **`rust/jcl.rs`**: Deterministic JCL parser for steps, `DISP` allocations, and `DSN` bindings.
- **`rust/dictionary/`**: Byte layouts, `record-csv`, copybook exports, Markdown/CSV/JSON, and Excel workbooks.
- **`rust/graph/`**: Procedure call graphs, DOT exports, reachability analysis, and Level-3 flowcharts.
- **`rust/portal/` & `frontend/`**: Offline HTML portals and `.zip` archives using CodeMirror 6 + Cytoscape (with optional `cobol-rs.wasm` live preview).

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
| **Deployment Model** | Standalone Rust CLI + static HTML/JS + optional `wasm32` | N/A | Often requires DB/server |

---

## Frequently Asked Questions (FAQ)

### Do I need Python, Rust, or a compiler installed to use CobolScope?
No. Pre-built standalone binaries from [GitHub Releases](https://github.com/GoudaCouda/cobolscope/releases) have zero runtime dependencies. (Building from source requires Cargo.)

### Which COBOL source formats are supported?
CobolScope supports `FIXED` (columns 7–72), `VARIABLE` / free format, and `TANDEM` source formats (`--format`), with copybook resolution (`-I`) and tolerant syntax recovery (`--ignore-syntax-errors`).

### Does the "Try Your Own Code" browser demo upload my COBOL files?
No. When `--demo` or `--enable-wasm` is enabled, parsing runs 100% locally inside your browser via a `cobol-rs.wasm` Web Worker — no source code leaves your machine.

---

## License

This project is licensed under the **Apache License, Version 2.0** - see the [LICENSE](LICENSE) file for details.
