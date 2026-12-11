# CobolScope: Mainframe Analysis Suite (IBM ADDI Open-Source Client-Side Implementation)
## Strategic Architecture & Implementation Roadmap

This roadmap outlines the phased deepening of CobolScope into a 100% client-side mainframe analysis suite equivalent to IBM Application Discovery and Delivery Intelligence (ADDI). The engine runs entirely locally without server or cloud infrastructure, retaining rich relational and semantic graphs across JCL, COBOL Programs, Copybooks, DB2, Adabas, Datasets, Records, Fields, and literal values.

---

## 1. Architectural Vision & Core Analysis Objectives

### Core Analysis Objectives
1. **End-to-End Dataset & Field Lineage**:
   - Trace any physical mainframe dataset through every batch Job, Job Step, Program, internal file definition, and record hierarchy down to individual field offsets, conditional literal values (Level-88), and runtime data modifications.
2. **PIC Field Expansion Blast-Radius Analysis**:
   - Select any variable or field (e.g., expanding `PIC X(8)` to `PIC X(12)` or `PIC S9(7)V99` to `PIC S9(9)V99`) and compute the complete forward and backward blast radius across the Portfolio.
   - Detect and classify affected items across three propagation dimensions:
     - **Dataflow propagation**: Direct and indirect assignments (`MOVE`, arithmetic operations, `STRING`, `UNSTRING`).
     - **Physical memory aliasing**: Overlapping memory layouts (`REDEFINES`, group length bounds, Level-66 `RENAMES` spans).
     - **Inter-Program parameter propagation**: `CALL ... USING` argument ordinals mapped to callee `PROCEDURE DIVISION USING` parameters, and shared copybooks.
3. **Subsystem Relationship Capture**:
   - **DB2**: Parse `EXEC SQL` blocks, resolve DCLGEN `DECLARE TABLE` statements, correlate column names with `:HOST-VARIABLE` references, and classify CRUD operations (`SELECT`, `INSERT`, `UPDATE`, `DELETE`).
   - **Adabas**: Intercept `CALL 'ADABAS'` routines, decode Control Blocks (`FNR`, Command Codes `L1`/`L3`/`A1`/`N1`/`E1`), and map Format Buffer field specifications to Record Buffer byte offsets.
4. **Client-Side Zero-CORS Graph Architecture**:
   - Maintain zero external server requirements, zero WASM/CORS `file://` restrictions, and zero additional Python dependencies.
   - Compute normalized relational & graph indices in Python once inside `PortfolioModel` / `link_portfolio` and emit a compact, pre-indexed JSON / `<script>` **Portfolio** graph directly into `manifest.json` and `index.html`.
   - Query these pre-indexed adjacency tables in the user's browser with sub-millisecond BFS/DFS traversals directly from `file://`.

---

## 2. Terminology & Design Discipline

All modules, documentation, and data models strictly adhere to the following project vocabulary:

- **Domain Terms** (defined in `GLOSSARY.md`):
  - **Program**: A single compiled COBOL source module and its parsed abstract semantic graph representation.
  - **Job**: A mainframe JCL execution stream defining a sequence of job steps and dataset allocations.
  - **Portfolio**: A cross-referenced collection of programs, jobs, and shared datasets with execution paths and data lineage.
  - **Analysis Pipeline**: The orchestration engine coordinating incremental parsing, cross-referencing, artifact generation, and portal compilation.
  - **Artifact Bundle**: The structured collection of emitted outputs (Canonical IR, Call Graphs, Data Dictionaries, JCL Graphs, pre-indexed JSON Portfolio Graph, and Documentation Portal) produced by the analysis pipeline.
  - **Canonical IR**: The standard JSON representation of a program's AST and data dictionary extracted from the ProLeap parser bridge.
  - **Memory Alias**: A physical byte-interval overlap between two data fields within the same memory section or record buffer caused by `REDEFINES`, group-to-child containment, or Level-66 `RENAMES`.
  - **Blast Radius**: The transitive set of data fields, records, copybooks, programs, job steps, datasets, and subsystem columns impacted by modifying a field's definition or `PIC` layout.
- **Architectural Terms**: `module`, `interface`, `implementation`, `depth`, `deep`, `shallow`, `seam`, `adapter`, `leverage`, `locality`.
- **Forbidden Terms**: *Never* introduce or use `component`, `service`, `unit`, `API`, `signature`, `boundary`, `layer`, or `wrapper`.

---

## 3. Phased Implementation Roadmap

```mermaid
flowchart TD
    P1["Phase 1: Canonical IR & Parser Bridge Deepening<br/>(Dataflow, FD Liners, Value Constraints)"] --> P2["Phase 2: Subsystem Extraction Modules<br/>(DB2 SQL & Adabas Control Blocks)"]
    P2 --> P3["Phase 3: Inter-Program & Inter-Job Cross-Referencing<br/>(Parameter Ordinals, Copybook Lineage, Dataset Chains)"]
    P3 --> P4["Phase 4: Field Expansion Blast-Radius Engine<br/>(Memory Aliasing, Reaching Definitions, Transitive Impact)"]
    P4 --> P5["Phase 5: Zero-CORS Client-Side Portfolio Graph Store<br/>(Pre-Indexed JSON &lt;script&gt; Bundle -> In-Browser BFS/DFS)"]
    P5 --> P6["Phase 6: Interactive Documentation Portal Deepening<br/>(Lineage Explorer, Blast-Radius Inspector, Subsystem Views)"]
```

---

### Phase 1: Canonical IR & Parser Bridge Deepening

- [x] **Task 1.1: Complete Statement Dataflow Extraction in Java Parser Bridge**
  - **Files**: `java/StatementMapper.java`, `java/ProcedureDivisionExtractor.java`, `java/IrModel.java`, `cobolscope/models/statements.py`, `cobolscope/models/program.py`
  - **Problem**: Currently `StatementMapper.java` drops statement targets for `ADD`, `SUBTRACT`, `MULTIPLY`, `DIVIDE`, `SET`, `STRING`, `UNSTRING`, `INSPECT`, and `REWRITE`, populating only `sourceFieldIds` with empty `targetFieldIds`, and relies on regex token splitting rather than ProLeap's typed ASG `Call` / `ValueStmt` resolution.
  - **Implementation**:
    - Update AST visitors in `StatementMapper.java` to resolve typed ASG `Call` / `ValueStmt` trees first (with qualified `IN`/`OF` fallback) and extract both `sourceFieldIds` and `targetFieldIds` (including read-modify-write targets such as `B` in `ADD A TO B`, reference modification spans `(start:length)`, and `PROCEDURE DIVISION USING` / `GIVING` parameter ordinals in `ProcedureDivisionExtractor.java`).
    - For `ADD A TO B GIVING C`: capture sources `[A, B]` and target `[C]`.
    - For `STRING ... INTO X`: capture sources and target `[X]`.
    - For `UNSTRING X INTO Y, Z`: capture source `[X]` and targets `[Y, Z]`.
    - For `COMPUTE X = A + B`: capture sources `[A, B]` and target `[X]`.
    - Emit field references with fully qualified identifiers, copybook origins (`copybookName`, `origLine`), structured PIC numeric geometry (`integerDigits`, `scaleDigits`, `isSigned`), and byte offset ranges into the Canonical IR.

- [x] **Task 1.2: Capture Structural Dataset-to-Record Lineage, Copybook Field IDs & Level-66 RENAMES**
  - **Files**: `java/DataDivisionExtractor.java`, `java/IrModel.java`, `cobolscope/models/data.py`
  - **Problem**: `DataDivisionExtractor.java:L64` extracts `fdDto.selectName`, but `FileDescriptionEntry` in `cobolscope/models/data.py` omits this field, breaking the link between JCL `DD` names and COBOL records; Level-66 `RENAMES ... THRU` entries and invariant copybook identities are also omitted.
  - **Implementation**:
    - Extend `FileDescriptionEntry` with `select_name: Optional[str] = None` and `assign_to: Optional[str] = None`.
    - Extract Level-66 `RENAMES ... THRU` (`DataDescriptionEntryRename`) entries with computed `byteOffset` and `byteLength` spans.
    - Stamp every copybook-originated `DataField` with a canonical `copybookFieldId` (`"<COPYBOOK_STEM>:L<ORIG_LINE>"`, invariant across `COPY ... REPLACING`), and disambiguate duplicate Program-local `DataField.id`s with an occurrence suffix when a copybook is included multiple times in one Program.
    - Map `ENVIRONMENT DIVISION` `SELECT file-name ASSIGN TO dd-name` directly to `FILE SECTION` `FD file-name` and its top-level `01` record definitions.
    - Ensure every record definition retains a backlink to its declaring file handler and associated external DD name.

- [x] **Task 1.3: Condition-88 & Literal Value Domain Model**
  - **Files**: `cobolscope/models/data.py`, `cobolscope/models/statements.py`, `java/DataDivisionExtractor.java`, `java/StatementMapper.java`
  - **Implementation**:
    - Register every `Condition88` with a reference to its parent `DataField.id` and structured value intervals (discrete values and `THRU` ranges), resolving `SET <cond-88> TO TRUE` and `IF <cond-88>` back to the parent `DataField.id`.
    - Emit `literal_values` on `StatementNode` for assignments (`MOVE 'X' TO FIELD`) and comparisons (`IF FIELD = 'X'`, `EVALUATE TRUE WHEN COND-88`) so `ProgramModel` exposes each field's observed value domain.

- [x] **Task 1.4: Canonical IR Cache Schema Versioning & Parity Verification**
  - **Files**: `cobolscope/cache/manager.py`, `tests/`
  - **Implementation**:
    - Include an explicit `ir_schema_version` inside `compute_config_hash()` in `cobolscope/cache/manager.py` so stale Canonical IR cache entries automatically re-parse when the schema is enriched.
    - Keep all existing ASG parity, GnuCOBOL parity, and dictionary invariant tests green, and test the new dataflow, Memory Alias, value-domain, and `FD.select_name` behavior directly through `ProgramModel`'s deepened interface.

---

### Phase 2: Subsystem Extraction Modules (DB2 & Adabas)

- [x] **Task 2.1: DB2 Embedded SQL Semantic Extraction Module**
  - **Files**: `cobolscope/subsystems/db2.py`, `cobolscope/models/subsystems.py`, `cobolscope/models/data.py`, `java/io/proleap/cobol/preprocessor/sub/document/impl/CobolDocumentParserListenerImpl.java`, `java/DataDivisionExtractor.java`, `java/IrModel.java`
  - **Implementation**:
    - Expanded `EXEC SQL INCLUDE <MEMBER>` (DCLGEN structures) in `CobolDocumentParserListenerImpl.java` while preserving source-map line numbers, and captured `DATA DIVISION` `EXEC SQL` declarations in `DataDictionary.sql_declarations` (`IR_SCHEMA_VERSION = 3`).
    - Created `cobolscope/subsystems/db2.py` to extract `Db2TableDeclaration`, `Db2CursorDeclaration`, `Db2SqlAccess`, and uniform `DataStoreAccess` records (`SELECT`, `FETCH [FROM]`, `INSERT`, `UPDATE`, `DELETE`, `OPEN`, `CLOSE`, `DECLARE CURSOR`).
    - Bound `:HOST-VARIABLE` and null indicator tokens directly to `DataField` IDs across `SELECT INTO`, `FETCH INTO`, `INSERT VALUES`, `UPDATE SET`, and `WHERE` clauses with SQL type byte-length mismatch checks.

- [x] **Task 2.2: Adabas Control Block & Buffer Extraction Module**
  - **Files**: `cobolscope/subsystems/adabas.py`, `cobolscope/models/subsystems.py`, `cobolscope/portfolio/linker.py`
  - **Implementation**:
    - Built `extract_adabas_semantics` recognizing `CALL 'ADABAS'` (`ADABAS`/`ADAUSER`/`ADALNK`) with dynamic target and intra-paragraph `MOVE` tracking.
    - Decoded Adabas Control Block `FNR`, `CMD` (`L1`-`L9`, `S1`-`S9`, `A1`, `N1`, `E1`, control commands), and `RSP` fields.
    - Parsed Format Buffer and Search Buffer grammars (including `nX` positional skips and literal insertions) and projected running offsets onto Record Buffer and Value Buffer `DataField` layouts as uniform `DataStoreAccess` records integrated into `PortfolioModel.trace_datastore_lineage()`.

---

### Phase 3: Inter-Program Parameter & Inter-Job Lineage

- [x] **Task 3.1: Inter-Program Parameter Ordinal Mapping**
  - **Files**: `cobolscope/portfolio/linker.py`, `cobolscope/portfolio/models.py`
  - **Implementation**:
    - Correlate `CALL 'SUBPGM' USING ARG1, ARG2` statements (and static value-domain resolved dynamic `CALL`) in calling programs with `PROCEDURE DIVISION USING PARM1, PARM2` ordinals in target programs (`ProgramCallBinding`, `CallParameterBinding`).
    - Map argument transmission modes: `BY_REFERENCE`, `BY_CONTENT`, `BY_VALUE` and detect `has_return_flow` when a `BY_REFERENCE` callee mutates the parameter or its **Memory Alias**es.
    - Validate parameter ordinal compatibility: flag `length_mismatch` and `truncation_risk` across caller and callee byte lengths.

- [x] **Task 3.2: Copybook Definition Lineage**
  - **Files**: `cobolscope/portfolio/linker.py`, `cobolscope/portfolio/models.py`
  - **Implementation**:
    - Stamp every copybook-originated `DataField` with canonical `copybook_field_id` (`"<COPYBOOK_STEM>:L<ORIG_LINE>"`, invariant across `COPY ... REPLACING` and multi-inclusion).
    - Build an inverted index in `PortfolioModel` (`copybook_usages` and `copybook_field_index`) exposed via `PortfolioModel.get_copybook_usages(copybook_or_field_id)`.

- [x] **Task 3.3: Multi-Job End-to-End Lineage Resolver & JCL Deepening**
  - **Files**: `cobolscope/portfolio/linker.py`, `cobolscope/portfolio/models.py`, `cobolscope/parser/jcl_parser.py`, `cobolscope/models/jcl.py`
  - **Implementation**:
    - Deepen `JclParser` (`JCL_SCHEMA_VERSION = 2`) with GDG base normalization (`base_dsn`, `gdg_generation`), in-stream `PROC ... PEND` expansion with `PROCSTEP.DDNAME` overrides, and `SET` / `&SYMBOL` substitution.
    - Bridge standard utility steps (`SORT`, `DFSORT`, `ICEMAN`, `SYNCSORT`, `IEBGENER`, `IDCAMS`) via `UtilityDatasetBridge` edges.
    - Connect JCL dataset flows through `SELECT ... ASSIGN` $\rightarrow$ `FD` $\rightarrow$ `01` record leaves and project relative byte intervals (`EXACT_OFFSET_MATCH` and `PARTIAL_OVERLAP_SLICE`) into `DatasetFieldFlowEdge`s with upstream/downstream working-storage field IDs (`PortfolioModel.trace_dataset_lineage`).

---

### Phase 4: Field Expansion Blast-Radius Engine

- [x] **Task 4.1: Physical Memory Aliasing & Overlay Graph (Inside `ProgramModel`)**
  - **Files**: `cobolscope/models/program.py`
  - **Implementation**:
    - Absorb the intra-Program physical memory-alias index directly inside `ProgramModel._rebuild_indices` (avoiding separate shallow helper modules):
      - Explicit overlays: `REDEFINES` relationships where field B aliases field A.
      - Hierarchical parent/child containment (`PARENT_GROUP`, `CHILD_FIELD`): Group fields whose byte span envelopes child fields.
      - Level-66 `RENAMES` (`RENAMES_SPAN`): Fields that alias a range of existing variables.
      - Sibling offset shift candidates (`SIBLING_OFFSET_SHIFT`) within the same section or buffer.
    - Expose `ProgramModel.get_memory_aliases(field_id_or_name)` returning all overlapping `MemoryAliasMatch` records classified by kind across byte interval `[X.offset, X.offset + X.length)`.

- [x] **Task 4.2: Intra-Program Variable Dataflow, Group Projection & Value Domains (Inside `ProgramModel`)**
  - **Files**: `cobolscope/models/program.py`
  - **Implementation**:
    - Absorb the intra-Program directed field-to-field dataflow and value-domain indices inside `ProgramModel._rebuild_indices`:
      - Intra-procedural propagation: Track directed `sourceFieldIds -> targetFieldIds` flows (`MOVE A TO B`, `COMPUTE B = A * 1.05`, arithmetic read-modify-write verbs, `READ INTO`, `WRITE FROM`).
      - Group-to-elementary projection: Keep explicit group IDs on `StatementNode` while projecting elementary child flow edges via relative byte-offset alignment `[relative_offset, relative_offset + byte_length)` and leaf-name matching for `CORRESPONDING`.
      - Conditional usage & value domains: Track statements where field values or Condition-88 flags control branching (`IF`, `EVALUATE`) or assign literals.
    - Fix `ProgramModel.get_field_references()` (`return paras` + `"SECTION > PARAGRAPH"` resolution) and expose `ProgramModel.get_field_dataflow(field_id_or_name)` (`FieldFlowEdge` incoming/outgoing records) and `ProgramModel.get_field_value_domain(field_id_or_name)` (`FieldValueDomain`) as the single test surface.

- [x] **Task 4.3: Deep Blast-Radius Analysis Module**
  - **Files**: `cobolscope/blast_radius.py`, `cobolscope/portfolio/__init__.py`, `cobolscope/__init__.py`
  - **Interface**:
    ```python
    def analyze_blast_radius(
        portfolio_or_graph: Union[PortfolioModel, PortfolioGraph],
        target_field_id: str,
        new_pic: Optional[str] = None,
        new_usage: Optional[str] = None,
        direction: str = "both",
        max_depth: Optional[int] = None,
    ) -> BlastRadiusReport:
        """
        Calculates transitive blast radius across all 6 channels: memory aliasing,
        dataflow, CALL parameter ordinals, shared copybooks, dataset records, and DB2/Adabas stores.
        """
    ```
  - **Implementation**:
    - Compiles a unified normalized `PortfolioGraph` once in Python (`build_portfolio_graph`), covering all 6 semantic channels.
    - Executes breadth-first transitive traversal with `SIBLING_OFFSET_SHIFT` terminal isolation and `estimate_pic_byte_length()` size simulation.
    - Classifies affected fields and external stores into `TRUNCATION_RISK`, `OVERLAY_CORRUPTION`, `SHARED_LAYOUT_DRIFT`, `VALUE_DOMAIN_IMPACT`, and `DATAFLOW_PROPAGATION`, with Markdown migration checklist generation (`to_markdown_checklist()`).

---

### Phase 5: Zero-CORS Client-Side Portfolio Graph Store

- [x] **Task 5.1: Normalized Portfolio Graph JSON Emitter**
  - **Files**: `cobolscope/pipeline/engine.py`, `cobolscope/portfolio/models.py`, `cobolscope/portal.py`
  - **Implementation**:
    - Emits normalized `portfolio_graph.json` and synchronous `<script src="portfolio_graph.js">` (`window.COBOLSCOPE_PORTFOLIO_GRAPH`) during batch runs with zero-CORS `file://` compatibility and `</` script escaping.

- [x] **Task 5.2: Client-Side Zero-CORS `PortfolioStore` Adapter (`file://`-Native)**
  - **Files**: `cobolscope/templates/portal.html.j2`, `cobolscope/templates/portal/js/portfolio_store.js.j2`
  - **Implementation**:
    - Implemented `createStaticGraphAdapter(graphData, fallbackManifest)` building O(1) adjacency and copybook indexes behind the pluggable `createPortfolioStore(adapter)` seam (`window.PortfolioStore`), ready for future optional HTTP backend adapters without UI changes.

- [x] **Task 5.3: Sub-Millisecond Client-Side Transitive Graph Traversals**
  - **Files**: `cobolscope/templates/portal/js/portfolio_store.js.j2`
  - **Implementation**:
    - Implemented client-side `traceDatasetLineage`, `traceDatastoreLineage`, `getProgramCalls`, `getCopybookUsages`, `searchFields`, and `analyzeBlastRadius` with 1:1 Python ↔ JS parity verified under Node.js.

---

### Phase 6: Interactive Documentation Portal Deepening

- [x] **Task 6.1: End-to-End Lineage Explorer UI**
  - **Files**: `cobolscope/templates/portal/lineage.html.j2`, `cobolscope/templates/portal/js/lineage_viewer.js.j2`, `cobolscope/templates/portal/js/portfolio_store.js.j2`
  - **Implementation**:
    - Added a dedicated Lineage tab in the Documentation Portal (`#tab-lineage` / `#panel-lineage`).
    - Search across Dataset names, JCL Job names, and DataFields with live scope filters (`All`, `Datasets`, `Jobs`, `Fields`) backed by `PortfolioStore.searchLineageEntities` and `PortfolioStore.listDatasets`.
    - Display an interactive breadcrumb flowchart (`DSN` $\rightarrow$ `Job / Step` $\rightarrow$ `Program` $\rightarrow$ `File Definition (FD)` $\rightarrow$ `Record 01` $\rightarrow$ `Field`), plus utility bridges and cross-program field flows.
    - Provide a value mapping view showing Condition-88 flags, `THRU` intervals, and observed assigned/compared literal values associated with bound record fields.

- [x] **Task 6.2: Interactive Field Expansion Blast-Radius Inspector UI**
  - **Files**: `cobolscope/templates/portal/blast_radius.html.j2`, `cobolscope/templates/portal/js/blast_radius_viewer.js.j2`, `cobolscope/templates/data_dictionary.html.j2`, `cobolscope/templates/data_dictionary/table.js.j2`
  - **Implementation**:
    - Added inline action buttons and an accessible right-click context menu on every non-filler row in the Data Dictionary: "Analyze Expansion Blast Radius" (sending `COBOLSCOPE_OPEN_BLAST_RADIUS` to the Portal host or deep-linking standalone artifacts).
    - Target field autocomplete picker, proposed `PIC`/`USAGE` size input with live byte-delta preview, direction (`both`/`forward`/`backward`), and hop depth limit.
    - Color-coded interactive impact tree and responsive table: Red (`TRUNCATION_RISK` / `OVERLAY_CORRUPTION`), Yellow (`DATAFLOW_PROPAGATION` / `VALUE_DOMAIN_IMPACT`), Blue (`SHARED_LAYOUT_DRIFT`), plus external dataset/DB2/Adabas impact table.
    - Client-side Markdown checklist (`formatBlastRadiusMarkdown`, 1:1 parity with `BlastRadiusReport.to_markdown_checklist()`) and RFC-4180 CSV (`formatBlastRadiusCsv`) download/copy export.

- [x] **Task 6.3: Subsystem Lineage Visualizer**
  - **Files**: `cobolscope/templates/portal/subsystems.html.j2`, `cobolscope/templates/portal/js/subsystems_viewer.js.j2`
  - **Implementation**:
    - Dedicated filterable Subsystem tab (`All`, `DB2 Tables`, `Adabas Files`) inside the Documentation Portal powered by `PortfolioStore.listDatastores` and `buildSubsystemViewModel`.
    - For each DB2 table: displays DCLGEN source member, Writers $\rightarrow$ Table $\rightarrow$ Readers banner, all SQL columns, issuing programs, CRUD operations (`INSERT`, `SELECT`, `UPDATE`, `DELETE`, `FETCH`), mapped host variables/null indicators, and cross-program column flows.
    - For each Adabas file: displays File Number/store key, Adabas fields, command codes (`L1`–`L9`, `S1`–`S9`, `A1`, `N1`, `E1`), calling programs, Record/Value Buffer field mappings, and one-click Blast Radius triggers.

---

## 4. Verification & Testing Strategy

Each phase requires automated verification to guarantee correctness and preserve invariants:
- **Parser Bridge & Dataflow Tests**: Extend `tests/test_parser.py` and `tests/test_statements.py` with test programs covering all arithmetic mutating verbs and verify `targetFieldIds` are accurately extracted.
- **Structural File-to-Record Tests**: Verify `SELECT ... ASSIGN` connects to `FD` record hierarchies across NIST and enterprise fixtures.
- **Subsystem Tests**: Test embedded SQL extraction and Adabas CALL pattern recognition using synthetic and realistic fixtures.
- **Blast-Radius Invariant Proofs**: Add formal automated regression tests proving that expanding a redefined field correctly identifies all aliased byte offsets and downstream targets.
- **JSON Portfolio Graph Parity Tests**: Verify that the serialized `manifest.json` Portfolio graph (`lineage`, `call_bindings`, `utility_bridges`, `copybook_usages`) preserves full parity with `PortfolioModel` queries across direct, GDG, and utility-bridged paths.
