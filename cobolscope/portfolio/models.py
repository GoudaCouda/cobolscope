"""
cobolscope.portfolio.models
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Data models representing the linked Mainframe Portfolio:
Cross-references between JCL Jobs, Steps, COBOL Programs, Copybooks, Calls,
Physical Datasets, and Cross-Program Record/Field Lineage.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

from cobolscope.models.jcl import DatasetIOType, JclJobModel, split_gdg_dsn
from cobolscope.models.program import ProgramModel
from cobolscope.models.subsystems import DataStoreAccess, Db2TableDeclaration

if TYPE_CHECKING:
    from cobolscope.blast_radius import PortfolioGraph


class JobStepInvocation(BaseModel):
    """Typed invocation record binding a COBOL Program to a JCL job step."""
    model_config = ConfigDict(populate_by_name=True)

    job_name: str
    step_name: str
    parm: str = ""
    cond: str = ""
    proc_name: Optional[str] = None
    db2_plan: Optional[str] = None

    @property
    def job(self) -> str:
        return self.job_name

    @property
    def step(self) -> str:
        return self.step_name

    def __getitem__(self, key: str) -> Any:
        if key == "job":
            return self.job_name
        if key == "step":
            return self.step_name
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(key)

    def to_manifest_dict(self) -> Dict[str, Any]:
        """Serializes invocation metadata including job/step keys for portal manifests."""
        return {
            "job": self.job_name,
            "step": self.step_name,
            "job_name": self.job_name,
            "step_name": self.step_name,
            "parm": self.parm,
            "cond": self.cond,
            "proc_name": self.proc_name,
            "db2_plan": self.db2_plan,
        }


class DatasetReference(BaseModel):
    """Reference to a dataset usage site in a JCL job step and its COBOL record binding."""
    model_config = ConfigDict(populate_by_name=True)

    job_name: str
    step_name: str
    program_id: Optional[str] = None
    step_target: Optional[str] = None
    dd_name: str
    dsn: str = ""
    base_dsn: str = ""
    gdg_generation: Optional[str] = None
    disp: List[str] = Field(default_factory=list)
    io_type: DatasetIOType = DatasetIOType.INPUT
    select_name: Optional[str] = None
    fd_name: Optional[str] = None
    record_field_ids: List[str] = Field(default_factory=list)


class UtilityDatasetBridge(BaseModel):
    """Dataset-to-dataset handoff performed by a standard utility step (SORT/IDCAMS/IEBGENER)."""
    model_config = ConfigDict(populate_by_name=True)

    job_name: str
    step_name: str
    utility_program: str
    input_dd: str
    input_dsn: str
    input_base_dsn: str
    output_dd: str
    output_dsn: str
    output_base_dsn: str
    control_cards: Optional[str] = None


class DatasetFieldFlowEdge(BaseModel):
    """Cross-program record field lineage edge projected across a shared dataset."""
    model_config = ConfigDict(populate_by_name=True)

    dataset_dsn: str
    consumer_dataset_dsn: str
    via_utility_steps: List[str] = Field(default_factory=list)
    producer_job: str
    producer_step: str
    producer_program: str
    producer_record_id: str
    producer_field_id: str
    producer_field_name: str
    producer_pic: Optional[str] = None
    producer_upstream_field_ids: List[str] = Field(default_factory=list)
    consumer_job: str
    consumer_step: str
    consumer_program: str
    consumer_record_id: str
    consumer_field_id: str
    consumer_field_name: str
    consumer_pic: Optional[str] = None
    consumer_downstream_field_ids: List[str] = Field(default_factory=list)
    relative_offset: int = 0
    byte_length: int = 0
    match_kind: str = "EXACT_OFFSET_MATCH"
    length_mismatch: bool = False


class DatasetLineageNode(BaseModel):
    """Dataset node in the global mainframe lineage graph (keyed by canonical base DSN)."""
    model_config = ConfigDict(populate_by_name=True)

    dsn: str
    observed_dsns: List[str] = Field(default_factory=list)
    is_temporary: bool = False
    producers: List[DatasetReference] = Field(default_factory=list)
    consumers: List[DatasetReference] = Field(default_factory=list)
    utility_bridges: List[UtilityDatasetBridge] = Field(default_factory=list)
    field_flows: List[DatasetFieldFlowEdge] = Field(default_factory=list)


class ProgramFileMapping(BaseModel):
    """Binds an internal COBOL file handle and FD 01 records to its physical JCL dataset."""
    model_config = ConfigDict(populate_by_name=True)

    select_name: str
    assign_to: str
    dd_name: str
    dsn: str
    base_dsn: str = ""
    gdg_generation: Optional[str] = None
    job_name: str
    step_name: str
    io_type: DatasetIOType = DatasetIOType.INPUT
    fd_name: Optional[str] = None
    record_field_ids: List[str] = Field(default_factory=list)
    record_names: List[str] = Field(default_factory=list)


class ProgramJclBinding(BaseModel):
    """Mainframe execution context and file bindings for a single COBOL program."""
    model_config = ConfigDict(populate_by_name=True)

    program_id: str
    invoked_by: List[JobStepInvocation] = Field(default_factory=list)
    file_mappings: List[ProgramFileMapping] = Field(default_factory=list)


class CallParameterBinding(BaseModel):
    """Ordinal binding between a CALL ... USING argument and callee PROCEDURE DIVISION USING parameter."""
    model_config = ConfigDict(populate_by_name=True)

    ordinal: int
    mode: str = "BY_REFERENCE"
    caller_field_id: Optional[str] = None
    caller_field_name: str = ""
    caller_byte_length: Optional[int] = None
    caller_pic: Optional[str] = None
    callee_field_id: Optional[str] = None
    callee_field_name: Optional[str] = None
    callee_byte_length: Optional[int] = None
    callee_pic: Optional[str] = None
    callee_modifies_parameter: bool = False
    has_return_flow: bool = False
    length_mismatch: bool = False
    truncation_risk: bool = False


class ProgramCallBinding(BaseModel):
    """Inter-Program CALL edge with resolved ordinal parameter bindings."""
    model_config = ConfigDict(populate_by_name=True)

    caller_program_id: str
    caller_paragraph: Optional[str] = None
    callee_program_id: str
    is_dynamic: bool = False
    is_resolved: bool = False
    parameter_count_mismatch: bool = False
    parameter_bindings: List[CallParameterBinding] = Field(default_factory=list)


class CopybookFieldInstance(BaseModel):
    """Program-local occurrence of a field originating from a shared copybook."""
    model_config = ConfigDict(populate_by_name=True)

    copybook_name: str
    copybook_field_id: str
    program_id: str
    field_id: str
    field_name: str
    qualified_name: Optional[str] = None
    section: Optional[str] = None
    level: int = 0
    pic: Optional[str] = None
    usage: Optional[str] = None
    byte_offset: int = 0
    relative_offset: int = 0
    byte_length: int = 0


class CopybookUsageSummary(BaseModel):
    """Cross-Portfolio usage summary for a single shared copybook."""
    model_config = ConfigDict(populate_by_name=True)

    copybook_name: str
    programs: List[str] = Field(default_factory=list)
    field_instances: List[CopybookFieldInstance] = Field(default_factory=list)


class DataStoreFieldFlowEdge(BaseModel):
    """Cross-Program column/field lineage edge across a shared DB2 table or Adabas file."""
    model_config = ConfigDict(populate_by_name=True)

    store_key: str
    store_type: Literal["DB2", "ADABAS"]
    store_name: str
    store_field: str
    writer_program: str
    writer_paragraph: Optional[str] = None
    writer_operation: str
    writer_field_id: Optional[str] = None
    writer_field_name: str = ""
    reader_program: str
    reader_paragraph: Optional[str] = None
    reader_operation: str
    reader_field_id: Optional[str] = None
    reader_field_name: str = ""
    length_mismatch: bool = False


class DataStoreLineageNode(BaseModel):
    """Unified DB2 table or Adabas file node with writers, readers, and column/field lineage."""
    model_config = ConfigDict(populate_by_name=True)

    store_key: str
    store_type: Literal["DB2", "ADABAS"]
    store_name: str
    table_declaration: Optional[Db2TableDeclaration] = None
    readers: List[DataStoreAccess] = Field(default_factory=list)
    writers: List[DataStoreAccess] = Field(default_factory=list)
    field_flows: List[DataStoreFieldFlowEdge] = Field(default_factory=list)


class PortfolioSummary(BaseModel):
    """Portfolio inventory statistics."""
    model_config = ConfigDict(populate_by_name=True)

    total_jobs: int = 0
    total_steps: int = 0
    total_programs: int = 0
    total_datasets: int = 0
    linked_programs: int = 0
    total_call_bindings: int = 0
    total_copybooks: int = 0
    total_field_lineage_edges: int = 0
    total_datastores: int = 0
    total_datastore_accesses: int = 0


class PortfolioModel(BaseModel):
    """
    Unified Mainframe Portfolio Model.
    Bridges batch execution topology (JCL), inter-Program calls, shared copybooks,
    dataset-to-record-to-field lineage, and DB2/Adabas subsystem stores.
    """
    model_config = ConfigDict(populate_by_name=True)

    jobs: Dict[str, JclJobModel] = Field(default_factory=dict)
    programs: Dict[str, ProgramModel] = Field(default_factory=dict)
    bindings: Dict[str, ProgramJclBinding] = Field(default_factory=dict)
    lineage: Dict[str, DatasetLineageNode] = Field(default_factory=dict)
    call_bindings: List[ProgramCallBinding] = Field(default_factory=list)
    utility_bridges: List[UtilityDatasetBridge] = Field(default_factory=list)
    copybook_usages: Dict[str, CopybookUsageSummary] = Field(default_factory=dict)
    copybook_field_index: Dict[str, List[CopybookFieldInstance]] = Field(default_factory=dict)
    datastore_lineage: Dict[str, DataStoreLineageNode] = Field(default_factory=dict)
    summary: PortfolioSummary = Field(default_factory=PortfolioSummary)

    def get_program_jobs(self, program_id: str) -> List[JobStepInvocation]:
        """Returns list of JCL jobs/steps that execute the given COBOL program."""
        binding = self.bindings.get(program_id.upper().strip())
        return list(binding.invoked_by) if binding else []

    def get_program_datasets(self, program_id: str) -> List[ProgramFileMapping]:
        """Returns physical dataset and FD record bindings for the given COBOL program."""
        binding = self.bindings.get(program_id.upper().strip())
        return list(binding.file_mappings) if binding else []

    def trace_dataset_lineage(self, dsn: str) -> Optional[DatasetLineageNode]:
        """Returns lineage, utility bridges, and cross-program field flows for a DSN or GDG base."""
        if not dsn:
            return None
        clean = dsn.upper().strip()
        if clean in self.lineage:
            return self.lineage[clean]
        base_dsn, _ = split_gdg_dsn(clean)
        if base_dsn and base_dsn in self.lineage:
            return self.lineage[base_dsn]
        return None

    def get_program_calls(
        self,
        program_id: str,
        direction: str = "both",
    ) -> List[ProgramCallBinding]:
        """Returns outgoing, incoming, or all inter-Program CALL bindings for program_id."""
        pid = program_id.upper().strip()
        dir_norm = direction.lower().strip()
        results: List[ProgramCallBinding] = []
        for cb in self.call_bindings:
            is_out = cb.caller_program_id.upper().strip() == pid
            is_in = cb.callee_program_id.upper().strip() == pid
            if (
                (dir_norm == "outgoing" and is_out)
                or (dir_norm == "incoming" and is_in)
                or (dir_norm == "both" and (is_out or is_in))
            ):
                results.append(cb)
        return results

    def get_copybook_usages(self, copybook_or_field_id: str) -> List[CopybookFieldInstance]:
        """Returns all Program-local field instances matching a copybook name or copybook_field_id."""
        if not copybook_or_field_id:
            return []
        key = copybook_or_field_id.upper().strip()
        if ":" in key:
            return list(self.copybook_field_index.get(key, []))
        summary = self.copybook_usages.get(key)
        if summary:
            return list(summary.field_instances)
        if "." in key:
            stem = key.rsplit(".", 1)[0]
            summary = self.copybook_usages.get(stem)
            if summary:
                return list(summary.field_instances)
        return []

    def trace_datastore_lineage(self, store_name: str) -> Optional[DataStoreLineageNode]:
        """Returns writers, readers, and cross-Program field flows for a DB2 table or Adabas FNR."""
        if not store_name:
            return None
        key = store_name.upper().strip()
        if key in self.datastore_lineage:
            return self.datastore_lineage[key]
        for prefix in ("DB2:", "ADABAS:", "ADABAS:FNR:"):
            candidate = prefix + key
            if candidate in self.datastore_lineage:
                return self.datastore_lineage[candidate]
        if "." in key and f"DB2:{key.rsplit('.', 1)[-1]}" in self.datastore_lineage:
            return self.datastore_lineage[f"DB2:{key.rsplit('.', 1)[-1]}"]
        for node in self.datastore_lineage.values():
            if node.store_name.upper() == key or node.store_name.upper().endswith("." + key):
                return node
        return None

    def to_portfolio_graph(self) -> PortfolioGraph:
        """Compiles this PortfolioModel into a normalized 6-channel PortfolioGraph."""
        from cobolscope.blast_radius import build_portfolio_graph

        return build_portfolio_graph(self)
