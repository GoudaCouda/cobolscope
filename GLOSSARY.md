# CobolScope

Enterprise COBOL and JCL documentation, static analysis, call graph generation, and portfolio cross-reference engine.

## Language

**Program**:
A single compiled COBOL source module and its parsed abstract semantic graph representation.
_Avoid_: Unit, script, cobol file

**Job**:
A mainframe JCL execution stream defining a sequence of job steps and dataset allocations.
_Avoid_: Task, batch script, workflow

**Portfolio**:
A cross-referenced collection of programs, jobs, and shared datasets with execution paths and data lineage.
_Avoid_: Workspace, repository, project

**Analysis Pipeline**:
The orchestration engine coordinating incremental parsing, cross-referencing, artifact generation, and portal compilation.
_Avoid_: Batch runner, runner script, compiler bridge

**Artifact Bundle**:
The structured collection of emitted outputs (Canonical IR, Call Graphs, Data Dictionaries, JCL Graphs, and Documentation Portal) produced by the analysis pipeline.
_Avoid_: Output directory, build artifacts, dist

**Canonical IR**:
The standard JSON representation of a program's AST and data dictionary extracted from the ProLeap parser bridge.
_Avoid_: AST dump, raw JSON, parse tree
