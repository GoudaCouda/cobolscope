"""
cobolscope.portfolio.models
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Data models representing the linked Mainframe Portfolio:
Cross-references between JCL Jobs, Steps, COBOL Programs, and Physical Datasets.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field

from cobolscope.models.jcl import DatasetIOType, JclJobModel
from cobolscope.models.program import ProgramModel


class DatasetReference(BaseModel):
    """Reference to a dataset usage site in a JCL job step."""
    model_config = ConfigDict(populate_by_name=True)

    job_name: str
    step_name: str
    program_id: Optional[str] = None
    dd_name: str
    disp: List[str] = Field(default_factory=list)
    io_type: DatasetIOType = DatasetIOType.INPUT


class DatasetLineageNode(BaseModel):
    """Dataset node in the global mainframe lineage graph."""
    model_config = ConfigDict(populate_by_name=True)

    dsn: str
    is_temporary: bool = False
    producers: List[DatasetReference] = Field(default_factory=list)
    consumers: List[DatasetReference] = Field(default_factory=list)


class ProgramFileMapping(BaseModel):
    """Binds an internal COBOL file handle to its physical JCL dataset."""
    model_config = ConfigDict(populate_by_name=True)

    select_name: str
    assign_to: str
    dd_name: str
    dsn: str
    job_name: str
    step_name: str
    io_type: DatasetIOType = DatasetIOType.INPUT


class ProgramJclBinding(BaseModel):
    """Mainframe execution context and file bindings for a single COBOL program."""
    model_config = ConfigDict(populate_by_name=True)

    program_id: str
    invoked_by: List[Dict[str, str]] = Field(default_factory=list)  # [{"job": "JOB1", "step": "STEP1"}]
    file_mappings: List[ProgramFileMapping] = Field(default_factory=list)


class PortfolioSummary(BaseModel):
    """Portfolio inventory statistics."""
    model_config = ConfigDict(populate_by_name=True)

    total_jobs: int = 0
    total_steps: int = 0
    total_programs: int = 0
    total_datasets: int = 0
    linked_programs: int = 0


class PortfolioModel(BaseModel):
    """
    Unified Mainframe Portfolio Model.
    Bridges batch execution topology (JCL) with business logic ASTs (COBOL).
    """
    model_config = ConfigDict(populate_by_name=True)

    jobs: Dict[str, JclJobModel] = Field(default_factory=dict)
    programs: Dict[str, ProgramModel] = Field(default_factory=dict)
    bindings: Dict[str, ProgramJclBinding] = Field(default_factory=dict)
    lineage: Dict[str, DatasetLineageNode] = Field(default_factory=dict)
    summary: PortfolioSummary = Field(default_factory=PortfolioSummary)

    def get_program_jobs(self, program_id: str) -> List[Dict[str, str]]:
        """Returns list of JCL jobs/steps that execute the given COBOL program."""
        binding = self.bindings.get(program_id.upper().strip())
        return binding.invoked_by if binding else []

    def get_program_datasets(self, program_id: str) -> List[ProgramFileMapping]:
        """Returns physical dataset bindings for the given COBOL program."""
        binding = self.bindings.get(program_id.upper().strip())
        return binding.file_mappings if binding else []
