# CobolScope

[![Live Demo](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages-brightgreen?logo=github&style=for-the-badge)](https://goudacouda.github.io/cobolscope/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Rust Parser](https://img.shields.io/badge/parser-cobol--rs%20(native)-orange.svg)](https://github.com/GoudaCouda/cobol-rs)
[![GnuCOBOL Parity](https://img.shields.io/badge/GnuCOBOL-verified-brightgreen.svg)](https://gnucobol.sourceforge.io/)
[![NIST Conformance](https://img.shields.io/badge/NIST%20COBOL--85-audited-success.svg)](https://www.itl.nist.gov/)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

**CobolScope** is a tool that turns COBOL programs into interactive call graphs, memory layout data dictionaries, and searchable static HTML documentation.

Built on the native Rust [`cobol-rs`](https://github.com/GoudaCouda/cobol-rs) parser with a Python semantic engine, it runs completely locally with no JVM, database, or server requirements.

> **Live Demo**: [https://goudacouda.github.io/cobolscope/](https://goudacouda.github.io/cobolscope/)

---

[![CobolScope Documentation Portal](docs/gifs/portal_overview_walkthrough.gif)](https://goudacouda.github.io/cobolscope/)

---

## What Does It Do?


- **Procedure Call Graphs**: Interactive hierarchy of routines, control flow, and branch targets.
- **Memory Layout Dictionaries**: Exact byte offsets, field sizes, and `REDEFINES` overlays without doing the math by hand.
- **JCL Job Pipelines & Dataset Lineage**: Parse batch JCL streams (`.jcl`, `.job`, `.cntl`), visual job step graphs, and cross-reference dataset producer/consumer chains.
- **Portfolio Cross-Referencing**: Correlate JCL `EXEC PGM` steps to COBOL `PROGRAM-ID` routines, and `DD` statements to `SELECT ... ASSIGN` clauses.
- **Split Code View (`Alt+C`)**: Jump straight from graph nodes or data dictionary rows to the source line, with identifier occurrence highlighting.
- **Dead Code Detection**: Pushdown reachability analyzer that flags uncalled paragraphs and stranded logic.
- **Static Documentation Portal**: Point it at a directory of COBOL programs, copybooks, and JCL streams to generate a self-contained `index.html` website you can open directly in any browser.

---

## The Default Way to Use it

CobolScope is designed to be used with with **`--graph` and `--dict`** on a folder of programs or a single file to produce an interactive **HTML portal**:

```bash
# Recommended default: Generate Call Graphs, Data Dictionaries, and the Web Portal
cobolscope path/to/cobol_folder/ -I path/to/copybooks/ --graph --dict -o docs_portal/
```

### What This Generates:
1. **`docs_portal/index.html`**: A standalone documentation portal you can open in any browser (`open docs_portal/index.html` or double-click).
2. **Interactive Call Graphs** for each program with functional clustering, zoom/pan controls, and split code inspection.
3. **Binary Data Dictionaries** with live search, column sorting, type filtering, Where-Used cross-references, and sliding code drawers.
4. **JCL Pipeline Graphs** showing job steps, input/output datasets (`DISP=SHR`, `DISP=MOD`, `DISP=NEW`), and COBOL execution links.
5. **Portfolio Cross-References** mapping dataset flows across jobs and programs.
6. **Syntax-Highlighted Source Code** with highlighting for selected words.
7. **`docs_portal/manifest.json`**: Machine-readable metadata and program inventory.

> 💡 **See the output**: Test the fully generated portal deployed on GitHub Pages based on IBM-Bank-Of-Z Open Source Code: **[https://goudacouda.github.io/cobolscope/](https://goudacouda.github.io/cobolscope/)**.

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
Inspect field structures across `WORKING-STORAGE`, `LINKAGE`, and `FILE SECTION` with byte offsets, `REDEFINES` overlays, and Where-Used cross references. Click any variable row to slide open the code drawer with automatic line and variable occurrence highlighting.

![Data Dictionary Split View](docs/gifs/data_dictionary_walkthrough.gif)

---


## Quick Start

Each CobolScope wheel bundles the native `cobol-rs` binary inside `cobolscope/bin/`, so there are no separate parser binaries or `PATH` entries to manage.

### Option 1: Install from a Pre-Built Release Wheel (Recommended — No Rust Required)

Download the wheel for your OS from [GitHub Releases](https://github.com/GoudaCouda/cobolscope/releases) and install with `uv` or `pip`:

```bash
# With uv (isolated CLI install)
uv tool install <wheel-url-or-path>

# Or with pip
pip install <wheel-url-or-path>
```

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

# Build and stage cobol-rs into cobolscope/bin/ (uses ../cobol-rs if present, else GitHub)
python scripts/build_native.py

# Install in editable mode
pip install -e .
```

---

## How to Use CobolScope

### 1. Repository-Level Batch Processing (Recommended)

Process an entire directory of COBOL programs in a single run:

```bash
# Full build with interactive call graphs, data dictionaries, and web portal
cobolscope ./src/cobol -I ./src/copybooks --graph --dict -o ./dist/portal/
```

Open `./dist/portal/index.html` directly in your browser. No web server is required.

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
- **Portal & HTML Generator Module (`cobolscope/portal.py`)**: Assembles static HTML, CSS, and vanilla JS into self-contained, documentation portals with zero external runtime dependencies.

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

# 2. Generate Interactive Data Dictionary
html_dict = generate_data_dictionary(model, format="html")

# 3. Generate Interactive Call Graph
html_graph = generate_call_graph(model, format="html")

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

## License

This project is licensed under the **Apache License, Version 2.0** - see the [LICENSE](LICENSE) file for details.
