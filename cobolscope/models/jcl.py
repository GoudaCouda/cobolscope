"""
cobolscope.models.jcl
~~~~~~~~~~~~~~~~~~~~~

Canonical Pydantic v2 models for Mainframe Job Control Language (JCL).
Represents Jobs, Steps, DD statements, execution parameters, and dataset bindings.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .base import SourceLocation


class DatasetIOType(str, Enum):
    """Classification of dataset I/O direction."""
    INPUT = "INPUT"
    OUTPUT = "OUTPUT"
    INOUT = "INOUT"
    SCRATCH = "SCRATCH"
    DELETE = "DELETE"
    TEMPORARY = "TEMPORARY"
    INLINE = "INLINE"
    SYSOUT = "SYSOUT"
    DUMMY = "DUMMY"
    UNKNOWN = "UNKNOWN"


class JclDdStatementNode(BaseModel):
    """
    Represents a single JCL Data Definition (DD) statement.
    Binds internal program file handles to physical datasets or streams.
    """
    model_config = ConfigDict(populate_by_name=True)

    dd_name: str
    dsn: Optional[str] = None
    disp: List[str] = Field(default_factory=list)
    io_type: DatasetIOType = DatasetIOType.INPUT
    is_temporary: bool = False
    unit: Optional[str] = None
    space: Optional[str] = None
    sysout: Optional[str] = None
    sysin_data: Optional[str] = None
    is_concatenation: bool = False
    raw_text: Optional[str] = None
    location: Optional[SourceLocation] = None

    @model_validator(mode="before")
    @classmethod
    def _infer_temporary_flag(cls, data: Any) -> Any:
        if isinstance(data, dict):
            dsn = data.get("dsn")
            disp = data.get("disp") or []
            if "is_temporary" not in data or data.get("is_temporary") is None:
                is_temp = False
                if dsn and isinstance(dsn, str) and dsn.strip().startswith("&&"):
                    is_temp = True
                elif isinstance(disp, list) and any(str(d).upper().strip() == "PASS" for d in disp):
                    is_temp = True
                elif data.get("io_type") in (DatasetIOType.TEMPORARY, "TEMPORARY"):
                    is_temp = True
                data["is_temporary"] = is_temp
        return data

    @property
    def effective_direction(self) -> DatasetIOType:
        """
        Resolves true dataflow direction (INPUT, OUTPUT, INOUT) even when
        io_type is marked as TEMPORARY or DELETE.
        """
        clean_disp = [d.upper().strip() for d in self.disp]
        status = clean_disp[0] if clean_disp and clean_disp[0] else ""

        # For temporary/passed datasets, status determines read vs write:
        if self.is_temporary or self.io_type == DatasetIOType.TEMPORARY:
            if status in ("OLD", "SHR"):
                return DatasetIOType.INPUT
            if status == "MOD":
                return DatasetIOType.INOUT
            if status in ("NEW", ""):
                return DatasetIOType.OUTPUT
            return DatasetIOType.INPUT

        if self.io_type != DatasetIOType.TEMPORARY:
            return self.io_type

        if status in ("NEW", ""):
            return DatasetIOType.OUTPUT
        if status == "MOD":
            return DatasetIOType.INOUT
        if status in ("OLD", "SHR"):
            return DatasetIOType.INPUT

        return DatasetIOType.OUTPUT


class JclStepNode(BaseModel):
    """
    Represents an EXEC statement within a JCL Job.
    Executes a program (PGM=...) or a cataloged/in-stream procedure (PROC=...).
    """
    model_config = ConfigDict(populate_by_name=True)

    name: str
    step_type: str = "PGM"  # "PGM" or "PROC"
    target: str  # Program ID or Procedure name
    actual_program: Optional[str] = None  # Resolved COBOL program ID (e.g. from TSO/DB2 SYSTSIN)
    db2_plan: Optional[str] = None  # DB2 Plan name if executed via DSN RUN
    parm: Optional[str] = None
    cond: Optional[str] = None
    steplib: List[str] = Field(default_factory=list)
    comments: List[str] = Field(default_factory=list)
    dd_statements: List[JclDdStatementNode] = Field(default_factory=list)
    raw_text: Optional[str] = None
    location: Optional[SourceLocation] = None

    def get_dd(self, dd_name: str) -> Optional[JclDdStatementNode]:
        """Finds a DD statement by name (case-insensitive)."""
        target = dd_name.upper().strip()
        for dd in self.dd_statements:
            if dd.dd_name.upper().strip() == target:
                return dd
        return None


class JclJobModel(BaseModel):
    """
    Canonical representation of a complete JCL Job.
    Contains job card metadata, sequence of execution steps, and dataset bindings.
    """
    model_config = ConfigDict(populate_by_name=True)

    job_name: str
    job_card: Dict[str, Any] = Field(default_factory=dict)
    joblib: List[str] = Field(default_factory=list)
    comments: List[str] = Field(default_factory=list)
    steps: List[JclStepNode] = Field(default_factory=list)
    source_file: Optional[str] = None
    raw_source: Optional[str] = None
    location: Optional[SourceLocation] = None

    def get_step(self, step_name: str) -> Optional[JclStepNode]:
        """Finds a step by name (case-insensitive)."""
        target = step_name.upper().strip()
        for s in self.steps:
            if s.name.upper().strip() == target:
                return s
        return None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> JclJobModel:
        """Constructs a JclJobModel from a raw Python dictionary."""
        return cls.model_validate(data)

    def to_dict(self) -> Dict[str, Any]:
        """Serializes JclJobModel to a clean dictionary."""
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)

